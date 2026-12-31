"""
Season-by-season career stats for the Career page.
GET /api/players/{player_id}/career  (role auto-detected from players table)

Changes from v1:
- Per-season team lookup via game joins (inning_topbot logic)
- ERA computed as RA/9 (runs allowed / IP * 9) from score data
- WAR from player_advanced_stats
- Top-10 league flags for key counting stats
- wOBA/xwOBA adjacent in columns
- Column group metadata for vertical dividers
- Awards placeholder column
"""
import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends

from analytics.player_page import (
    _add_flags, format_innings,
)
from analytics.splits import STRIKEOUT_EVENTS, WALK_EVENTS, IN_ZONE_CODES, OUT_ZONE_CODES
from api.cache import ttl_cache
from api.db import get_conn
from config.model_policy import CURRENT_SEASON, EARLIEST_SEASON
from analytics.stuff_model import pitcher_overall
from analytics.location_v3_model import qualified_scores
from api.routers.deception_report import _bracket as _deception_bracket

router = APIRouter(prefix="/api")
log = logging.getLogger("career")


# League-wide per-season aggregates for COMPLETE seasons, written by
# tools/precompute_career_aggregates.py. Each one otherwise costs a full-season
# scan of the pitches table on the first Career page load, and a player's
# career touches every season they played. The current season is never read
# from the snapshot, and any missing entry falls back to the live query.
_SNAPSHOT_PATH = Path(__file__).resolve().parent.parent.parent / "parquets" / "career_season_aggregates.json"
_snapshot = None


def _past_season_snapshot(kind, season):
    """Saved league totals of a finished season (parquets/career_season_aggregates.json); None means compute it live."""
    global _snapshot
    if season >= CURRENT_SEASON:
        return None
    if _snapshot is None:
        try:
            _snapshot = json.loads(_SNAPSHOT_PATH.read_text())
        except Exception as e:
            log.warning("career snapshot %s unavailable (%s: %s) - Career page will scan the "
                        "pitches table for each season", _SNAPSHOT_PATH.name, type(e).__name__, e)
            _snapshot = {}
    return _snapshot.get(kind, {}).get(str(season))


def _cf(v, decimals=2):
    if v is None:
        return None
    try:
        f = float(v)
        return None if np.isnan(f) else round(f, decimals)
    except (TypeError, ValueError):
        return None


def _query_season_teams(conn, is_pitcher, where, params):
    """(player_id, season, team_id) for every team a player played for, in the order he joined them."""
    player_col, top, bottom = ("pitcher_id", "home", "away") if is_pitcher else ("batter_id", "away", "home")
    return conn.execute(f"""
        SELECT p.{player_col}, p.season,
               CAST(CASE WHEN p.inning_topbot = 'Top' THEN g.{top}_team ELSE g.{bottom}_team END AS INTEGER) AS team_id
        FROM pitches p JOIN games g ON p.game_id = g.game_id
        WHERE {where}
        GROUP BY 1, 2, 3
        ORDER BY p.season, MIN(g.game_date)
    """, params).fetchall()


def compute_season_teams(conn, season, is_pitcher):
    """{player_id: [team_id, ...]} for one whole season, for the saved file."""
    teams = {}
    for player_id, _, team_id in _query_season_teams(conn, is_pitcher, "p.season = ?", (season,)):
        if team_id:
            teams.setdefault(int(player_id), []).append(int(team_id))
    return teams


def _per_season_teams_bulk(conn, player_id, is_pitcher):
    """{season: [team_id, ...]} for all of a player's seasons: every team he played for that season, in the order he
    joined them (a traded player has more than one). Finished seasons come from the saved file: reading a whole
    career from the pitches table was the slowest part of opening a player page."""
    kind = "pitcher_teams" if is_pitcher else "batter_teams"
    by_season, unsaved = {}, []
    for season in range(EARLIEST_SEASON, CURRENT_SEASON + 1):
        saved = _past_season_snapshot(kind, season)
        if saved is None:
            unsaved.append(season)
        elif str(player_id) in saved:
            by_season[season] = list(saved[str(player_id)])
    column = "p.pitcher_id" if is_pitcher else "p.batter_id"
    # The seasons are named one by one because that makes SQLite use the (season, player) index.
    where = f"{column} = ? AND p.season IN ({','.join('?' * len(unsaved))})"
    for _, season, team_id in _query_season_teams(conn, is_pitcher, where, (player_id, *unsaved)):
        if team_id:
            by_season.setdefault(int(season), []).append(int(team_id))
    return dict(sorted(by_season.items()))


def _teams_info(conn, team_ids):
    out = []
    for team_id in team_ids:
        r = conn.execute("SELECT abbreviation FROM teams WHERE team_id = ?", (team_id,)).fetchone()
        out.append({"abbr": r[0] if r else str(team_id), "team_id": team_id})
    return out


def _player_awards(conn, player_id):
    """Returns {season: 'AS, CY'} from player_awards table."""
    try:
        rows = conn.execute(
            "SELECT season, award FROM player_awards WHERE player_id = ? ORDER BY season, award",
            (player_id,),
        ).fetchall()
    except Exception:
        return {}
    by_season = {}
    for season, award in rows:
        s = int(season)
        by_season.setdefault(s, []).append(award)
    # Deduplicate awards within a season (e.g. two All-Star entries → one "AS")
    # Prioritize in display order: AS last so it appends nicely after major awards
    ORDER = ["MVP", "CY", "ROY", "SS", "GG", "AS"]
    def _sort_key(a):
        return ORDER.index(a) if a in ORDER else len(ORDER)
    return {s: ", ".join(sorted(set(awds), key=_sort_key)) for s, awds in by_season.items()}


def _compute_season_pitcher_scores(season):
    """{pitcher_id: {stuff_plus, location_plus}} from the season's saved scores: the numbers the player page
    shows, rounded. A season with no saved scores gives an empty answer, never a scoring run."""
    out = {}
    for key, table, column in (("stuff_plus", pitcher_overall(None, season), "stuff_plus"),
                               ("location_plus", qualified_scores(None, season), "score")):
        if table is None:
            continue
        if "pitcher_id" in table:
            table = table.set_index("pitcher_id")
        for pid, value in table[column].items():
            out.setdefault(int(pid), {"stuff_plus": None, "location_plus": None})[key] = round(float(value), 1)
    return out


def _pitcher_scores(pitcher_id, season):
    """Complete seasons read the saved snapshot (see tools/precompute_career_aggregates.py)."""
    snap = _past_season_snapshot("pitcher_scores", season)
    if snap is not None:
        scores = snap.get(str(pitcher_id))
    else:
        scores = _compute_season_pitcher_scores(season).get(pitcher_id)
    return scores or {"stuff_plus": None, "location_plus": None}


def _compute_season_pitcher_k_counts(conn, season):
    rows = conn.execute(
        "SELECT pitcher_id, COUNT(*) AS v FROM pitches WHERE season = ? "
        "AND events IN ('strikeout','strikeout_double_play') GROUP BY pitcher_id",
        (season,),
    ).fetchall()
    return sorted((r[1] for r in rows), reverse=True)


def _compute_season_batter_hr_counts(conn, season):
    rows = conn.execute(
        "SELECT batter_id, COUNT(*) AS v FROM pitches WHERE season = ? "
        "AND events = 'home_run' GROUP BY batter_id",
        (season,),
    ).fetchall()
    return sorted((r[1] for r in rows), reverse=True)


@ttl_cache()
def _season_pitcher_k_counts(conn, season):
    """Sorted list of per-pitcher K counts for a season — cached to avoid
    per-season full-scan N+1 inside the career loop."""
    snap = _past_season_snapshot("pitcher_k", season)
    if snap is not None:
        return snap
    return _compute_season_pitcher_k_counts(conn, season)


@ttl_cache()
def _season_batter_hr_counts(conn, season):
    """Sorted list of per-batter HR counts for a season — cached."""
    snap = _past_season_snapshot("batter_hr", season)
    if snap is not None:
        return snap
    return _compute_season_batter_hr_counts(conn, season)


def _top10_rank_pitcher(conn, season, metric_val, metric):
    """Return rank (1-based) of pitcher for a counting stat in the league that season."""
    if metric_val is None:
        return None
    try:
        if metric == "k":
            counts = _season_pitcher_k_counts(conn, season)
            return sum(1 for c in counts if c > int(metric_val)) + 1
    except Exception:
        pass
    return None


def _top10_rank_batter(conn, season, metric_val, metric):
    if metric_val is None:
        return None
    try:
        if metric == "hr":
            counts = _season_batter_hr_counts(conn, season)
            return sum(1 for c in counts if c > int(metric_val)) + 1
    except Exception:
        pass
    return None


@router.get("/players/{player_id}/career")
def get_player_career(
    player_id: int,
    conn=Depends(get_conn),
):
    # Auto-detect role from players table
    p_row = conn.execute(
        "SELECT position FROM players WHERE player_id = ?", (player_id,)
    ).fetchone()
    position = p_row[0] if p_row else None
    PITCHER_POSITIONS = {"P", "SP", "RP", "CL"}
    role = "pitcher" if position in PITCHER_POSITIONS else "batter"
    if role == "pitcher":
        return _pitcher_career(conn, player_id)
    else:
        return _batter_career(conn, player_id)


@ttl_cache()
def _pitcher_career(conn, player_id):
    """Career table of a pitcher: one row per season, plus the column list the page draws it from."""
    from api.player_data import _tunneling_plus_badge  # player_data.py imports this module
    df = pd.read_sql("""
        SELECT season, game_id, inning_topbot,
               p_throws, pitch_type, pfx_z,
               release_speed, release_spin_rate,
               description, zone, events, bb_type
        FROM pitches
        WHERE pitcher_id = ?
        ORDER BY season, game_id
    """, conn, params=[player_id])

    if df.empty:
        return {"rows": [], "columns": [], "column_groups": [], "role": "pitcher"}

    df = _add_flags(df)

    season_teams = _per_season_teams_bulk(conn, player_id, True)
    awards_by_season = _player_awards(conn, player_id)

    rows = []
    for season, grp in df.groupby("season", sort=True):
        teams = _teams_info(conn, season_teams.get(int(season), []))

        pa = grp[grp["events"].notna()]
        k   = int(pa["events"].isin(STRIKEOUT_EVENTS).sum())
        bb  = int(pa["events"].isin(WALK_EVENTS).sum())
        hr  = int((pa["events"] == "home_run").sum())
        n_pa = len(pa)
        swings = int(grp["is_swing"].sum())
        whiffs = int(grp["is_whiff"].sum())
        in_z  = int(grp["zone"].isin(IN_ZONE_CODES).sum())
        out_z = int(grp["zone"].isin(OUT_ZONE_CODES).sum())

        # Official season totals
        adv = conn.execute(
            "SELECT COALESCE(fwar_pitching, war_pitching, war), era, xfip, outs_pitched "
            "FROM player_advanced_stats WHERE player_id = ? AND season = ?",
            (player_id, int(season)),
        ).fetchone() or (None,) * 4
        war = _cf(adv[0], 1)
        outs = int(adv[3] or 0)
        era = _cf(adv[1], 2)
        xfip = _cf(adv[2], 2)

        # Top-10 rank flags
        k_rank  = _top10_rank_pitcher(conn, int(season), k, "k")

        scores = _pitcher_scores(player_id, int(season))

        dec = _deception_bracket(player_id, str(season))  # None before 2021 and under 300 pitches
        dec_plus = _cf(dec["deception_plus"], 1) if dec else None

        # Pitchers are always "P"
        primary_pos = "P"

        row = {
            "season":           int(season),
            "teams":            teams,
            "gs":               grp["game_id"].nunique(),
            "ip":               format_innings(outs),
            "outs":             outs,
            "pa":               n_pa,
            "k":                k,
            "bb":               bb,
            "hr":               hr,
            "era":              era,
            "xfip":             xfip,
            "k_pct":            _cf(k / n_pa * 100, 1) if n_pa else None,
            "bb_pct":           _cf(bb / n_pa * 100, 1) if n_pa else None,
            "whiff_pct":        _cf(whiffs / swings * 100, 1) if swings else None,
            "zone_pct":         _cf(in_z / (in_z + out_z) * 100, 1) if in_z + out_z else None,
            "war":              war,
            "tunneling_plus":   _tunneling_plus_badge(conn, int(season), player_id),
            "deception_plus":   dec_plus,
            "primary_position": primary_pos,
            "awards":           awards_by_season.get(int(season)),
            "top10":            {"k": k_rank is not None and k_rank <= 10},
        }
        row.update(scores)
        rows.append(row)

    columns = [
        {"key": "season",         "label": "Season",  "group": "id"},
        {"key": "team",           "label": "Team",    "group": "team"},
        {"key": "gs",             "label": "G",       "group": "trad"},
        {"key": "ip",             "label": "IP",      "group": "trad"},
        {"key": "k",              "label": "K",       "group": "trad"},
        {"key": "bb",             "label": "BB",      "group": "trad"},
        {"key": "hr",             "label": "HR",      "group": "trad"},
        {"key": "era",            "label": "ERA",    "group": "trad"},
        {"key": "k_pct",          "label": "K%",      "group": "rate"},
        {"key": "bb_pct",         "label": "BB%",     "group": "rate"},
        {"key": "whiff_pct",      "label": "Whiff%",  "group": "rate"},
        {"key": "zone_pct",       "label": "Zone%",   "group": "rate"},
        {"key": "xfip",           "label": "xFIP",    "group": "adv"},
        {"key": "stuff_plus",     "label": "Stuff+",  "group": "model"},
        {"key": "tunneling_plus", "label": "Tun+",    "group": "model"},
        {"key": "location_plus",  "label": "Loc+",    "group": "model"},
        {"key": "deception_plus", "label": "Dec+",    "group": "model"},
        {"key": "war",              "label": "WAR",   "group": "war"},
        {"key": "primary_position", "label": "Pos",   "group": "pos"},
        {"key": "awards",           "label": "Awards","group": "awards"},
    ]

    column_groups = [
        {"label": None,          "group": "id"},
        {"label": None,          "group": "team"},
        {"label": "Traditional", "group": "trad"},
        {"label": "Rate",        "group": "rate"},
        {"label": "Advanced",    "group": "adv"},
        {"label": "Models",      "group": "model"},
        {"label": None,          "group": "war"},
        {"label": None,          "group": "pos"},
        {"label": None,          "group": "awards"},
    ]

    return {"rows": rows, "columns": columns, "column_groups": column_groups, "role": "pitcher"}


@ttl_cache()
def _batter_career(conn, player_id):
    """Career table of a hitter: one row per season, plus the column list the page draws it from."""
    from analytics.splits import _pa_outcome_metrics
    df = pd.read_sql("""
        SELECT season, game_id,
               estimated_woba_using_speedangle, woba_denom,
               description, zone, events, inning_topbot
        FROM pitches
        WHERE batter_id = ?
        ORDER BY season, game_id
    """, conn, params=[player_id])

    if df.empty:
        return {"rows": [], "columns": [], "column_groups": [], "role": "batter"}

    df = _add_flags(df)

    season_teams = _per_season_teams_bulk(conn, player_id, False)
    awards_by_season = _player_awards(conn, player_id)
    rows = []
    for season, grp in df.groupby("season", sort=True):
        teams = _teams_info(conn, season_teams.get(int(season), []))

        pa = grp[grp["events"].notna()]
        k  = int(pa["events"].isin(STRIKEOUT_EVENTS).sum())
        bb = int(pa["events"].isin(WALK_EVENTS).sum())
        hr = int((pa["events"] == "home_run").sum())
        n_pa = len(pa)
        xwoba_vals = grp["estimated_woba_using_speedangle"].dropna()
        swings = int(grp["is_swing"].sum())
        whiffs = int(grp["is_whiff"].sum())
        outcomes = _pa_outcome_metrics(pa, int(season))

        adv = conn.execute(
            "SELECT wrc_plus, fwar_batting, war_batting, war, primary_position, avg_ev_batting, hard_hit_pct_batting, games_batting FROM player_advanced_stats WHERE player_id = ? AND season = ?",
            (player_id, int(season)),
        ).fetchone()
        wrc_plus = None
        war = None
        primary_pos = None
        avg_ev = hard_hit = None
        if adv:
            wrc_plus = round(float(adv[0])) if adv[0] is not None else None
            war = _cf(adv[1] or adv[2] or adv[3], 1)
            primary_pos = adv[4]
            avg_ev, hard_hit = adv[5], adv[6]

        hr_rank = _top10_rank_batter(conn, int(season), hr, "hr")

        row = {
            "season":       int(season),
            "teams":        teams,
            # Official games played; without it, the games he saw a pitch in (misses pinch runners and fielders)
            "gp":           int(adv[7]) if adv and adv[7] else grp["game_id"].nunique(),
            "pa":           n_pa,
            "hr":           hr,
            "k":            k,
            "bb":           bb,
            "ops":          _cf(outcomes["OPS"], 3),
            "woba":         _cf(outcomes["wOBA"], 3),
            "xwoba":        _cf(xwoba_vals.mean(), 3) if len(xwoba_vals) else None,
            "wrc_plus":     wrc_plus,
            "avg_ev":       _cf(avg_ev, 1),
            "hard_hit_pct": _cf(hard_hit, 1),
            "k_pct":        _cf(k / n_pa * 100, 1) if n_pa else None,
            "bb_pct":       _cf(bb / n_pa * 100, 1) if n_pa else None,
            "whiff_pct":    _cf(whiffs / swings * 100, 1) if swings else None,
            "war":              war,
            "primary_position": primary_pos,
            "awards":           awards_by_season.get(int(season)),
            "top10":            {"hr": hr_rank is not None and hr_rank <= 10},
        }
        rows.append(row)

    columns = [
        {"key": "season",       "label": "Season",    "group": "id"},
        {"key": "team",         "label": "Team",      "group": "team"},
        {"key": "gp",           "label": "G",         "group": "trad"},
        {"key": "pa",           "label": "PA",        "group": "trad"},
        {"key": "hr",           "label": "HR",        "group": "trad"},
        {"key": "k",            "label": "K",         "group": "trad"},
        {"key": "bb",           "label": "BB",        "group": "trad"},
        {"key": "ops",          "label": "OPS",       "group": "quality"},
        {"key": "woba",         "label": "wOBA",      "group": "quality"},
        {"key": "xwoba",        "label": "xwOBA",     "group": "quality"},
        {"key": "wrc_plus",     "label": "wRC+",      "group": "quality"},
        {"key": "avg_ev",       "label": "Avg EV",    "group": "contact"},
        {"key": "hard_hit_pct", "label": "Hard-Hit%", "group": "contact"},
        {"key": "k_pct",        "label": "K%",        "group": "disc"},
        {"key": "bb_pct",       "label": "BB%",       "group": "disc"},
        {"key": "whiff_pct",    "label": "Whiff%",    "group": "disc"},
        {"key": "war",              "label": "WAR",     "group": "war"},
        {"key": "primary_position", "label": "Pos",     "group": "pos"},
        {"key": "awards",           "label": "Awards",  "group": "awards"},
    ]

    column_groups = [
        {"label": None,        "group": "id"},
        {"label": None,        "group": "team"},
        {"label": "Counting",  "group": "trad"},
        {"label": "Quality",   "group": "quality"},
        {"label": "Contact",   "group": "contact"},
        {"label": "Plate Disc","group": "disc"},
        {"label": None,        "group": "war"},
        {"label": None,        "group": "pos"},
        {"label": None,        "group": "awards"},
    ]

    return {"rows": rows, "columns": columns, "column_groups": column_groups, "role": "batter"}
