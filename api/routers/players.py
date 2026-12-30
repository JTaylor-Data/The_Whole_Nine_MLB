"""
/api/players and /api/player/{id} - the player page (index.html). Collects the numbers from the analytics
modules and packages them as JSON; the calculations live in analytics/, not here.
"""
import json
import random
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from analytics.ages import ages_for
from analytics.player_body import all_bodies, body_for
from analytics.archetypes import ARCHETYPE_DESCRIPTIONS, classify_batter_archetype
from analytics.boxscore import fetch_boxscore, pitcher_daily_stats
from analytics.metrics import classify_pitcher_roles
from analytics.splits import AUTOMATIC_DESCRIPTIONS, IN_ZONE_CODES, STRIKE_DESCRIPTIONS, SWING_DESCRIPTIONS, WHIFF_DESCRIPTIONS
from analytics.percentiles import (
    BATTER_POLARITY, PITCHER_POLARITY, batter_percentile_metrics,
    pitcher_percentile_metrics, player_percentiles, player_percentiles_allow_unqualified,
)
from api import past_season_snapshot
from analytics.player_page import (
    all_pitcher_arm_angles, approach_angle_pool, peer_movement_table, batter_counting_stats, batter_pitch_type_table, batter_rolling_xwoba,
    field_zone_pcts, format_innings, league_avg_xwoba, league_average_batter_row, league_average_swing_profile,
    movement_plot_data, pitch_usage_by_stand, pitcher_arm_angle,
    pitcher_approach_angle_percentile, pitcher_counting_stats, pitcher_league_avg_row, pitcher_pitch_table, pitcher_rubber_position,
    PITCH_TYPE_MERGE, outs_on_field, player_last_n_games, similar_arm_angle_movement, swing_profile, team_in_game,
)
from analytics.score_parquet_cache import score_path
from analytics.stuff_model import compute_stuff_plus, compute_stuff_plus_by_stand, overall_stuff_plus
from analytics.wpa import find_walkoff_batter

from api.cache import ttl_cache
from api.db import get_conn
from config.model_policy import CURRENT_SEASON
from config.qualifiers import is_qualified_batter_season, is_qualified_pitcher_season
from api.presentation import (
    BATTER_FMT, BATTER_GROUPS, BATTER_LABELS, BATTER_TABLE_COLUMNS,
    PITCHER_FMT, PITCHER_GROUPS, PITCHER_LABELS, PITCHER_TABLE_COLUMNS,
    PITCHER_TABLE_FMT, format_row, format_value,
)
from api.routers.career import _per_season_teams_bulk, _teams_info
from api.routers.deception_report import _bracket as _deception_bracket
from api.routers.location_report import _raw_predictions_table as _location_raw_predictions_table
from analytics.location_v3_model import pitcher_score as location_v3_pitcher_score
from api.routers.top_performers import _leaderboard
from analytics.tunneling_pair_composite import (
    _qualifying_total_pitches, season_all_pairs, pitcher_pairs_from_season, pitcher_composite_scores,
)

router = APIRouter(prefix="/api")


def _real_sabermetric(conn, season, player_id, col):
    """Real season-total value from player_advanced_stats (see
    pulls/daily/pull_season_stats.py), or None if this player isn't covered.
    Season-total only - no opposing-hand split exists for wRC+/xFIP, so
    callers only use this on the unsplit ALL view."""
    row = conn.execute(
        f"SELECT {col} FROM player_advanced_stats WHERE player_id = ? AND season = ?",
        (player_id, season),
    ).fetchone()
    return row[0] if row is not None else None


def _clean(v):
    """NaN/NaT -> None (and numpy scalars -> native python) so FastAPI's
    JSON encoder doesn't choke."""
    if v is None:
        return None
    if isinstance(v, (list, dict, str)):
        return v
    if pd.isna(v):
        return None
    return v.item() if hasattr(v, "item") else v


@ttl_cache()
def _pitcher_pool(conn, season, stand_filter):
    # Serves from disk-persisted pool (build + persist on first miss) for
    # every season, including the current one - the pool's version hash
    # already includes the season's pitches row count (see
    # analytics/percentile_cache.py), so a day's new pull naturally
    # invalidates the prior file instead of serving stale data.
    from analytics.percentile_cache import get_or_build_pool
    return get_or_build_pool(conn, season, "pitcher", stand_filter)


@ttl_cache()
def _batter_pool(conn, season, throws_filter):
    from analytics.percentile_cache import get_or_build_pool
    return get_or_build_pool(conn, season, "batter", throws_filter)


# Threshold-free (min_bf=0) version of the pitcher pool above - only used
# when the currently-viewed pitcher isn't in the real qualified pool (see
# player_percentiles_allow_unqualified's own docstring for why: to look up an
# unqualified player's own raw value without ever letting their row into the
# population the percentile is RANKED against). Batters don't need one: their
# metrics are all per-batter, so just the viewed player's row is computed.
# Building this is a full-season scan, so the warm-up builds the current
# season's, and a complete season's is built once and persisted next to the
# qualified pools (under its own "_unq" name, which the qualified pools'
# stale-file cleanup never matches).
@ttl_cache()
def _pitcher_pool_unqualified(conn, season, stand_filter):
    if season >= CURRENT_SEASON:
        return pitcher_percentile_metrics(conn, season, min_bf=0, stand_filter=stand_filter)
    from analytics.percentile_cache import load_pool, save_pool
    df = load_pool(conn, season, "pitcher_unq", stand_filter)
    if df is None:
        df = pitcher_percentile_metrics(conn, season, min_bf=0, stand_filter=stand_filter)
        save_pool(conn, season, "pitcher_unq", stand_filter, df)
    return df


@ttl_cache()
def _stuff_plus_table(conn, season):
    return compute_stuff_plus(conn, season)


@ttl_cache()
def _stuff_plus_by_stand_table(conn, season):
    return compute_stuff_plus_by_stand(conn, season)


def _stuff_breakdown(stuff_all, stuff_by_stand, overall_stuff, pitcher_id, pitch_types_ordered):
    """Grid data for the Stuff+ breakdown: columns = ALL + each pitch type
    (usage order), rows = ALL / vs RHH / vs LHH. Mirrors the layout of the
    per-pitch-type/handedness Stuff+ card the user referenced."""
    if pitcher_id not in stuff_all.index.get_level_values("pitcher_id"):
        return None

    all_rows = stuff_all.xs(pitcher_id, level="pitcher_id")
    stand_rows = None
    if pitcher_id in stuff_by_stand.index.get_level_values("pitcher_id"):
        stand_rows = stuff_by_stand.xs(pitcher_id, level="pitcher_id")

    columns = ["ALL"] + [pt for pt in pitch_types_ordered if pt in all_rows.index]

    def cell(col, row_stand):
        if col == "ALL":
            if row_stand == "ALL":
                return overall_stuff
            if stand_rows is None:
                return None
            sub = stand_rows[stand_rows.index.get_level_values("stand") == row_stand]
            if sub.empty:
                return None
            return float(np.average(sub["stuff_plus"], weights=sub["n_pitches"]))
        if row_stand == "ALL":
            return float(all_rows.loc[col, "stuff_plus"]) if col in all_rows.index else None
        if stand_rows is None or (col, row_stand) not in stand_rows.index:
            return None
        return float(stand_rows.loc[(col, row_stand), "stuff_plus"])

    rows = []
    for row_stand, row_label in [("ALL", "ALL"), ("R", "vs RHH"), ("L", "vs LHH")]:
        values = {}
        for col in columns:
            v = cell(col, row_stand)
            values[col] = round(v, 0) if _clean(v) is not None else None
        rows.append({"label": row_label, "values": values})

    return {"columns": columns, "rows": rows}


@ttl_cache()
def _pitcher_roles(conn, season):
    snap = past_season_snapshot.get("pitcher_roles", season)
    if snap is not None:
        df = pd.DataFrame.from_dict(snap, orient="index", columns=["games_pitched", "games_started", "role"])
        df.index = df.index.astype(int)
        df.index.name = "pitcher_id"
        df[["games_pitched", "games_started"]] = df[["games_pitched", "games_started"]].astype(int)
        df["start_pct"] = df["games_started"] / df["games_pitched"]
        return df[["games_pitched", "games_started", "start_pct", "role"]]
    return classify_pitcher_roles(conn, season)


def _split_key(split_filter):
    return split_filter if split_filter in ("L", "R") else "ALL"


@ttl_cache()
def _league_avg_batter_row(conn, season, throws_filter):
    snap = past_season_snapshot.get("league_batter_row", season)
    if snap is not None and _split_key(throws_filter) in snap:
        return dict(snap[_split_key(throws_filter)])
    return league_average_batter_row(conn, season, throws_filter)


@ttl_cache()
def _league_avg_xwoba(conn, season):
    snap = past_season_snapshot.get("league_xwoba", season)
    return snap if snap is not None else league_avg_xwoba(conn, season)


# Mirrors _league_avg_batter_row above - pitcher_league_avg_row does a full
# SELECT * FROM pitches WHERE season=? (every column, the whole season) to
# build the pitch-table summary row, but was missing the same @ttl_cache()
# wrapper its batter equivalent already had - a real asymmetry bug, not a
# deliberate choice (nothing about this one is more per-player than the
# batter version). Every pitcher page load was re-scanning the full season
# table live; now it's a cache hit after the first pitcher/split combo.
@ttl_cache()
def _pitcher_league_avg_row(conn, season, stand_filter):
    snap = past_season_snapshot.get("league_pitcher_row", season)
    if snap is not None and _split_key(stand_filter) in snap:
        return dict(snap[_split_key(stand_filter)])
    return pitcher_league_avg_row(conn, season, stand_filter)


@ttl_cache()
def _league_swing_profile(conn, season):
    snap = past_season_snapshot.get("league_swing_profile", season)
    if snap is not None:
        return dict(snap)
    return league_average_swing_profile(conn, season)


# Split-INDEPENDENT per-player data (movement, arm angle, pitch usage,
# rubber position, unsplit swing profile) - each individually ~0.2-0.25s
# (measured directly), and every one of these gets called on EVERY request
# regardless of which split is selected (movement/arm-angle/usage/rubber
# deliberately ignore split_filter entirely; swing_profile is always called
# with split=None). Without caching, toggling ALL/L/R on the same player
# re-runs all ~5 of these unchanged queries every time - a real, measured
# ~1s of pure waste per toggle. Keyed by (player_id, season), same TTL-cache
# pattern already used for the league-wide pools above; safe to cache since
# none of these DataFrames/dicts are mutated by their callers (all read-only
# downstream in get_player()).
@ttl_cache()
def _movement_plot_data(conn, season, player_id):
    return movement_plot_data(conn, season, player_id, None)


# Real cost here: scans EVERY pitcher's season arm-angle average, then every
# pitch from whichever peer group falls out of that - genuinely comparable
# to a league-wide pool build, not a cheap per-player lookup, so this one
# gets cached same as the pools above (the other per-player functions in
# this section are cheap single-pitcher-filtered queries and intentionally
# NOT cached, per api/cache.py's own docstring).
@ttl_cache()
def _all_pitcher_arm_angles(conn, season):
    # Season-wide, not per-pitcher - see all_pitcher_arm_angles' docstring
    # for why this was split out and cached separately from the per-pitcher
    # function below (was a real, confirmed ~20s cost paid again for every
    # NEW pitcher a user looked at).
    snap = past_season_snapshot.get("arm_angles", season)
    if snap is not None:
        return pd.DataFrame({"pitcher_id": pd.array([int(p) for p in snap], dtype="int64"),
                             "arm_angle": pd.array(list(snap.values()), dtype="float64")})
    return all_pitcher_arm_angles(conn, season)


@ttl_cache()
def _peer_movement_table(conn, season):
    # Season-wide like _all_pitcher_arm_angles: one grouped scan shared by every pitcher.
    snap = past_season_snapshot.get("peer_movement", season)
    if snap is not None:
        return pd.DataFrame(snap, columns=["pitcher_id", "pt", "hb_sum", "ivb_sum", "n"])
    return peer_movement_table(conn, season)


@ttl_cache()
def _similar_arm_angle_movement(conn, season, player_id):
    return similar_arm_angle_movement(
        conn, season, player_id, arm_angles=_all_pitcher_arm_angles(conn, season),
        peer_table=_peer_movement_table(conn, season),
    )


@ttl_cache()
def _pitcher_arm_angle(conn, season, player_id):
    return pitcher_arm_angle(conn, season, player_id)


@ttl_cache()
def _pitch_usage_by_stand(conn, season, player_id):
    return pitch_usage_by_stand(conn, season, player_id)


@ttl_cache()
def _pitcher_rubber_position(conn, season, player_id):
    return pitcher_rubber_position(conn, season, player_id)


@ttl_cache()
def _team_for_season(conn, player_id, season, role):
    """The team this player appeared for most in `season` (what the logo should
    show), not players.team_id, which is wherever they are now. Same derivation
    as /players/{id}/seasons: a pitcher pitches for the home team in the Top
    half, a batter bats for the away team in the Top half. None if no data."""
    id_col, home_when_top = ("pitcher_id", True) if role == "pitcher" else ("batter_id", False)
    top_team, bot_team = ("g.home_team", "g.away_team") if home_when_top else ("g.away_team", "g.home_team")
    row = conn.execute(
        f"""
        SELECT CASE p.inning_topbot WHEN 'Top' THEN {top_team} ELSE {bot_team} END AS team_id, COUNT(*) AS n
        FROM pitches p JOIN games g ON p.game_id = g.game_id
        WHERE p.season = ? AND p.{id_col} = ?
        GROUP BY team_id ORDER BY n DESC LIMIT 1
        """,
        (season, player_id),
    ).fetchone()
    return int(row[0]) if row and row[0] else None


@ttl_cache()
def _teams_by_season(conn, player_id, role):
    """{season: [{"abbr", "team_id"}, ...]}: every team he played for, in order, as the Career page shows it."""
    return {season: _teams_info(conn, ids)
            for season, ids in _per_season_teams_bulk(conn, player_id, role == "pitcher").items()}


@ttl_cache()
def _approach_angle_pool(conn, season, throws):
    # Same-hand league pool: identical for every pitcher, so scanned once per season.
    snap = past_season_snapshot.get("approach_pool", season)
    if snap is not None and throws in snap:
        return pd.Series(snap[throws], name="rpx", dtype="float64")
    return approach_angle_pool(conn, season, throws)


@ttl_cache()
def _pitcher_approach_angle_percentile(conn, season, player_id, throws):
    pool = _approach_angle_pool(conn, season, throws) if throws else None
    return pitcher_approach_angle_percentile(conn, season, player_id, throws, pool=pool)


@ttl_cache()
def _swing_profile_unsplit(conn, season, player_id):
    return swing_profile(conn, season, player_id, None)


# field_zone_pcts IS split-aware (varies with split_filter, unlike the
# five above) but still worth caching per (player_id, season, split) - a
# user re-toggling back to a split they already viewed this session
# (ALL -> L -> ALL) shouldn't re-pay the query.
@ttl_cache()
def _field_zone_pcts(conn, season, player_id, split_filter):
    return field_zone_pcts(conn, season, player_id, split_filter)


def _season_era(conn, player_id, season):
    """Official season ERA (all his teams together) from the nightly refresh, as shown on the card."""
    row = conn.execute("SELECT era FROM player_advanced_stats WHERE player_id = ? AND season = ?",
                       (player_id, season)).fetchone()
    return f"{row[0]:.2f}" if row and row[0] is not None else None


def _leaderboard_for_date(day_str):
    """Runs on a worker thread (see _last_5_games below) - opens its OWN
    sqlite3 connection rather than sharing the caller's, since sqlite3
    connections aren't safe to use across threads. _leaderboard itself
    already parallelizes its own internal boxscore fetches; this just
    stops _last_5_games from ALSO paying for up to 5 of those (one per
    game, one real date each) strictly one after another."""
    import sqlite3
    from api.db import DB_PATH
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    try:
        return _leaderboard(conn, day_str)
    finally:
        conn.close()


@ttl_cache()
def _last_5_basic(conn, season, player_id, role):
    """The last five games with their walk-off flag but WITHOUT the
    top-performer check, which needs up to five full-day leaderboards (box
    scores for every game of each day - several seconds when those days
    haven't been seen since the last restart, and past seasons' never have).
    The page renders from this and fills the top-performer highlight in from
    _last_5_games below, via /player/{id}/last-5.

    Raises when the games can't be read, so the failure isn't cached and the next request tries again."""
    games = player_last_n_games(conn, season, player_id, role, 5,
                                roles=_pitcher_roles(conn, season) if role == "pitcher" else None)
    # A box score that fails to load is left out of the list, so a player with pitches and no games means MLB failed.
    id_col = "pitcher_id" if role == "pitcher" else "batter_id"
    if not games and conn.execute(f"SELECT 1 FROM pitches WHERE season = ? AND {id_col} = ? LIMIT 1",
                                  (season, player_id)).fetchone():
        raise LookupError(f"no box scores for {player_id} in {season}")
    for g in games:
        game_id = g.get("game_id")
        g["walkoff"] = role == "batter" and game_id is not None and find_walkoff_batter(conn, game_id) == player_id
        g["top_performer"] = False
    return games


@ttl_cache()
def _last_5_highlighted(conn, season, player_id, role):
    games = [dict(g) for g in _last_5_basic(conn, season, player_id, role)]
    if not games:
        return games

    # Each game's "was this player a top performer that day" check needs
    # that DAY's full leaderboard - up to 5 of these, one per game, each
    # independently ~1-1.5s (confirmed directly). Was a plain sequential
    # loop (~5-7s for a player whose last 5 games span 5 different, never-
    # before-viewed dates); running them concurrently cuts that to roughly
    # the slowest single date instead of the sum of all five.
    dates = [g["date"] for g in games]
    with ThreadPoolExecutor(max_workers=min(len(dates), 5)) as pool:
        boards = dict(zip(dates, pool.map(_leaderboard_for_date, dates)))

    for g in games:
        g["top_performer"] = any(e["player_id"] == player_id for e in boards[g["date"]]["entries"])
    return games


def _last_5_games(conn, season, player_id, role):
    """The last five games: without the highlight if a day's leaderboard fails, None if the games themselves do."""
    try:
        games = _last_5_basic(conn, season, player_id, role)
    except Exception:
        return None
    try:
        return _last_5_highlighted(conn, season, player_id, role)
    except Exception:
        return games


def _deception_plus_badge(season, player_id):
    """This season's Deception+, read from the stored scores. None before 2021 (no arm angle data) and
    under 300 pitches, which the page shows as N/A."""
    try:
        result = _deception_bracket(player_id, str(season))
        return result["deception_plus"] if result else None
    except Exception:
        return None


@ttl_cache()
def _tunneling_plus_season(conn, season):
    """{pitcher_id: Tunneling+} for the season: the pair composite (analytics/tunneling_pair_composite.py) behind
    the pair table lower on the player page, averaged over each pitcher's pairs. A pitcher needs one pair: two
    pitch types thrown 100+ times each. Not rounded, so every page rounds the same number."""
    pairs = _tunneling_pair_season(conn, season)
    if pairs is None or pairs.empty:
        return {}
    scores = pitcher_composite_scores(conn, season, all_pairs_df=pairs, total_pitches=_tunneling_totals_season(conn, season))
    return {int(pid): float(v) for pid, v in zip(scores["pitcher_id"], scores["tunneling_plus"])}


def _tunneling_plus_badge(conn, season, player_id):
    """One pitcher's Tunneling+ for a season, as shown on the player page, Career and Probable Pitchers."""
    try:
        return _tunneling_plus_season(conn, season).get(player_id)
    except Exception:
        return None


@ttl_cache()
def _location_plus_score(conn, season, player_id):
    """Location+ v3 score from analytics.location_v3_model, with the same
    min-300-pitches qualifying threshold as the v3 leaderboard."""
    league = _location_raw_predictions_table(conn, season)
    if league.empty:
        return None
    return location_v3_pitcher_score(conn, season, player_id, league)


def _location_plus_badge(conn, season, player_id):
    try:
        return _location_plus_score(conn, season, player_id)
    except Exception:
        return None


def _read_precomputed(name, season):
    """parquets/<name>_<season>.parquet, or None when the file is absent
    (the caller then computes live)."""
    path = score_path(f"{name}_{season}.parquet")
    if not path.exists():
        return None
    try:
        return pd.read_parquet(path)
    except Exception:
        return None


@ttl_cache()
def _tunneling_pair_season(conn, season):
    """Precomputes all qualifying pitcher-season pairs with composite scores
    for one season. Read from parquets/ when the precomputed file exists;
    otherwise computed live (expensive, cached at the season grain)."""
    pre = _read_precomputed("tunneling_pairs", season)
    if pre is not None:
        return pre
    from api.warmup import _trim_memory
    try:
        pairs = season_all_pairs(conn, season)
    except Exception:
        return None
    _trim_memory()
    return pairs


@ttl_cache()
def _tunneling_totals_season(conn, season):
    pre = _read_precomputed("tunneling_totals", season)
    if pre is not None:
        return pre.set_index("pitcher_id")["total_pitches"]
    return _qualifying_total_pitches(conn, season)


def _il_status(conn, player_id):
    """Current IL entry for this player, if any - see pulls/daily/pull_injuries.py
    for how start_date/injury are real (parsed from the transactions feed)
    and min_return_date is a real computed lower bound, not a guess.

    Returns None when the entry gets no badge (config.season_calendar.il_shows): never in the
    postseason, and in winter and spring only for an injury that outlasts the next Opening Day.
    """
    from config.season_calendar import il_shows
    row = conn.execute(
        "SELECT il_type, il_label, start_date, injury, min_return_date FROM il_status WHERE player_id = ?",
        (player_id,),
    ).fetchone()
    if row is None or not il_shows(row[4]):
        return None
    il_type, il_label, start_date, injury, min_return_date = row
    return {
        "il_type": il_type, "il_label": il_label, "start_date": start_date,
        "injury": injury, "min_return_date": min_return_date,
    }


def _norm_split(split):
    return None if split in (None, "ALL", "") else split


def _percentile_groups(pct_dict, labels, fmt_map, groups, qualified=True):
    """`qualified`: whether the player these percentiles were computed for
    cleared the real qualifying threshold (see
    player_percentiles_allow_unqualified) - carried through onto every
    row so the frontend can shade/mute an unqualified player's bars,
    matching Baseball Savant's own convention, rather than either hiding
    them entirely or showing them identically to a qualified player's."""
    out = []
    for title, metrics in groups:
        present = [m for m in metrics if m in pct_dict]
        if not present:
            continue
        rows = []
        for m in present:
            raw, p = pct_dict[m]
            rows.append({
                "key": m,
                "label": labels.get(m, m),
                "raw": _clean(raw),
                "pct": round(float(p), 1) if _clean(p) is not None else None,
                "value_str": format_value(raw, fmt_map.get(m, "{:.1f}")),
                "qualified": qualified,
            })
        out.append({"title": title, "metrics": rows})
    return out


def _table_to_rows(df, columns, fmt_map, league_avg_dict=None):
    """A table as the {label, value} cells the page draws, plus the league-average row when one is given."""
    # Use index-to-dict iteration — df is indexed by pitch_type (set_index called upstream)
    rows = [
        {
            "pitch_type": pitch_type,
            "cells": [{"key": k, "label": label, "value": format_row(row, fmt_map).get(k, "-")} for k, label in columns],
        }
        for pitch_type, row in df.to_dict("index").items()
    ]
    league_row = None
    if league_avg_dict is not None:
        formatted = format_row(league_avg_dict, fmt_map)
        league_row = [{"key": k, "label": label, "value": formatted.get(k, "-")} for k, label in columns]
    return rows, league_row


@ttl_cache()
def _all_players(conn, season):
    """Every player the search box can find, with role, latest season and what a result shows."""
    # One row per (player, role) across ALL seasons so inactive players still
    # appear in search. `latest_season` lets the frontend auto-select the
    # player's most recent active season instead of defaulting to the current
    # one (where they may have no data). The pitcher_role classification uses
    # the requested season for active players; inactive ones fall back to
    # their own latest season.
    #
    # The player/role/latest_season data itself comes from the precomputed
    # `qualified_players` table (analytics/qualified_players.py), not a live
    # scan here - the live version of this query (a GROUP BY over the full
    # `pitches` table, 8M+ rows) was confirmed via Docker memory testing to
    # stall 300+ seconds under a memory-constrained boot, with no page-cache
    # progress at all. Lazy-build it here if it's ever empty (fresh DB) so
    # there's no hard dependency on running tools/rebuild_qualified_players.py
    # first; the daily refresh keeps the current season up to date.
    from analytics.qualified_players import rebuild_qualified_players
    count = conn.execute("SELECT COUNT(*) FROM qualified_players").fetchone()[0]
    if count == 0:
        rebuild_qualified_players(conn)
    df = pd.read_sql("""
        SELECT pl.player_id, pl.name, pl.team_id, pl.position, pl.bats, pl.throws,
               qp.role, qp.latest_season
        FROM qualified_players qp
        JOIN players pl ON pl.player_id = qp.player_id
        ORDER BY pl.name
    """, conn)
    pitcher_roles = _pitcher_roles(conn, season)
    df = df.merge(
        pitcher_roles[["role"]].rename(columns={"role": "pitcher_role"}),
        left_on="player_id", right_index=True, how="left",
    )
    df.loc[df["role"] != "pitcher", "pitcher_role"] = None
    df = df.merge(all_bodies(conn), on="player_id", how="left")
    return df.astype(object).where(df.notna(), None)


@router.get("/players/all")
def list_all_players(
    season: int = Query(CURRENT_SEASON, ge=2015, le=2030),
    q: str = Query(default=""),
    conn=Depends(get_conn),
):
    records = _all_players(conn, season).to_dict(orient="records")
    if q:
        q_lower = q.lower()
        records = [r for r in records if q_lower in str(r.get("name", "")).lower()]
    return records


OFFSEASON_PICK_MIN_WAR = 3.0  # in the player's own role (pitching WAR for a pitcher, batting WAR for a batter)


@ttl_cache()
def _offseason_picks(conn):
    """Players the player page may open on in the offseason: last season's 3+ WAR players who also
    qualify for the site's own leaderboards that season (pitch or plate-appearance minimum), so the
    page never opens on a thin card. Empty in season, which here runs from the first regular-season
    game to the last scheduled one."""
    season = conn.execute("SELECT MAX(season) FROM games").fetchone()[0]
    last_game = conn.execute("SELECT MAX(game_date) FROM schedule_games WHERE game_date LIKE ?", (f"{season}-%",)).fetchone()[0]
    if last_game is None or date.today().isoformat() <= last_game:
        return []
    strong = conn.execute(
        "SELECT a.player_id, q.role FROM player_advanced_stats a JOIN qualified_players q ON q.player_id = a.player_id "
        "WHERE a.season = ? AND CASE q.role WHEN 'pitcher' THEN a.war_pitching ELSE a.war_batting END >= ?",
        (season, OFFSEASON_PICK_MIN_WAR)).fetchall()
    pitches = dict(conn.execute("SELECT pitcher_id, COUNT(*) FROM pitches WHERE season = ? GROUP BY pitcher_id", (season,)))
    plate_appearances = dict(conn.execute(
        "SELECT batter_id, COUNT(DISTINCT game_id || '-' || at_bat_number) FROM pitches WHERE season = ? GROUP BY batter_id", (season,)))
    return [pid for pid, role in strong
            if (is_qualified_pitcher_season(pitches.get(pid, 0), season) if role == "pitcher"
                else is_qualified_batter_season(plate_appearances.get(pid, 0)))]


@router.get("/players/offseason-pick")
def offseason_pick(conn=Depends(get_conn)):
    """A different strong player on every visit; null in season, when the page opens on the top performer."""
    picks = _offseason_picks(conn)
    return {"player_id": random.choice(picks) if picks else None}


# Player-page checkpoint labels, in the exact order _build_player_steps
# below yields them - the frontend's loading bar reads step INDEX against
# this same count (both roles yield exactly PLAYER_LOAD_STEPS steps, see
# the "step" yields below), not the label text, so this list only needs to
# stay in sync for humans reading the two side by side.
PLAYER_LOAD_STEPS = 6


def _build_player_steps(conn, player_id, role, split, season):
    """Same computation get_player() used to do inline, restructured as a
    generator that yields ("step", label) after each major phase completes,
    then a final ("done", payload) - lets the plain JSON endpoint and the
    checkpoint-streaming endpoint below share one code path (so they can't
    drift out of sync) while giving the streaming one real progress points
    tied to actual work finishing, not a fake timer. Every phase boundary
    here is a genuine one already implicit in the original function's own
    blank-line groupings - no new work was reordered or split up to make
    this happen."""
    player_row = conn.execute(
        "SELECT name, team_id, bats, throws, position FROM players WHERE player_id = ?", (player_id,)
    ).fetchone()
    if player_row is None:
        raise HTTPException(status_code=404, detail="Player not found")
    name, team_id, bats, throws, position = player_row
    split_filter = _norm_split(split)

    team_id = _team_for_season(conn, player_id, season, role) or team_id
    base = {"player_id": player_id, "name": name, "team_id": team_id, "position": position, "role": role, "split": split, "season": season}
    # team_id is the team he played for most that season; teams is all of them, in order.
    base["teams"] = _teams_by_season(conn, player_id, role).get(season, [])
    # The last five games come from live box scores (five MLB API calls for a player nobody has opened
    # yet), so the page no longer waits for them: it renders at once and fills the card from
    # /player/{id}/last-5 (the top-performer highlight was already loaded that way).
    base["age"] = ages_for(conn, [player_id]).get(player_id)
    base.update(body_for(conn, player_id))
    base["last_5_games"] = []
    base["last_5_pending"] = True
    base["il_status"] = _il_status(conn, player_id)
    if role == "pitcher":
        # SP/RP, not L/RHP - handedness is dropped here per direction (it's
        # already unambiguous from the movement plot's own throws-based HB
        # sign convention), reusing the same classify_pitcher_roles() pool
        # the games-started lookup below already needs.
        pitcher_roles = _pitcher_roles(conn, season)
        base["handedness"] = pitcher_roles.loc[player_id, "role"] if player_id in pitcher_roles.index else None
        base["throws"] = throws
    else:
        base["handedness"] = f"Bats {bats}" if bats else None
        base["bats"], base["throws"] = bats, throws
    yield ("step", "Loading player info")

    if role == "pitcher":
        pool = _pitcher_pool(conn, season, split_filter)
        stuff = _stuff_plus_table(conn, season)
        roles = pitcher_roles
        gs = int(roles.loc[player_id, "games_started"]) if player_id in roles.index else None
        yield ("step", "Loading league pools")

        stats = pitcher_counting_stats(conn, season, player_id, split_filter, games_started=gs)
        overall_stuff = overall_stuff_plus(stuff, player_id)
        era = _season_era(conn, player_id, season)

        # Real xFIP (MLB Stats API sabermetrics, see pulls/daily/pull_season_stats.py)
        # has no opposing-batter-hand split, same reasoning as ERA above - use
        # it on the unsplit ALL view. L/R shows an estimate, filled in below from
        # the same pool as its percentile bar.
        is_all_split = not split_filter or split_filter == "ALL"
        real_xfip = _real_sabermetric(conn, season, player_id, "xfip") if is_all_split else None
        xfip_label = "xFIP" if real_xfip is not None else "xFIP (approx)"
        real_war = _real_sabermetric(conn, season, player_id, "war_pitching")

        base["card"] = [
            {"label": "IP", "value": stats["ip"]},
            {"label": "K", "value": stats["k"]},
            {"label": "GS", "value": stats["gs"] if stats["gs"] is not None else "-"},
            {"label": "OPS against", "value": format_value(stats["OPS"], "{:.3f}")},
            {"label": "ERA (season)", "value": era if era is not None else "-"},
            {"label": xfip_label, "value": format_value(real_xfip, "{:.2f}")},
            {"label": "fWAR", "value": format_value(real_war, "{:.1f}")},
        ]
        base["badge"] = {
            "kind": "stuff_plus",
            "value": _clean(overall_stuff),
            "value_str": format_value(overall_stuff, "{:.0f}") if _clean(overall_stuff) is not None else "N/A",
        }
        yield ("step", "Computing stats")

        deception_plus = _deception_plus_badge(season, player_id)
        tunneling_plus = _tunneling_plus_badge(conn, season, player_id)
        location_plus = _location_plus_badge(conn, season, player_id)
        base["deception_badge"] = {
            "value": _clean(deception_plus),
            "value_str": format_value(deception_plus, "{:.0f}") if deception_plus is not None else "N/A",
            "season": season,
        }
        base["tunneling_badge"] = {
            "value": _clean(tunneling_plus),
            "value_str": format_value(tunneling_plus, "{:.0f}") if tunneling_plus is not None else "N/A",
            "season": season,
        }
        base["location_badge"] = {
            "value": _clean(location_plus),
            "value_str": format_value(location_plus, "{:.0f}") if location_plus is not None else "N/A",
            "season": season,
        }

        # Unqualified players still get real percentile bars (Baseball
        # Savant's own convention), ranked against the QUALIFIED population
        # only, shaded on the frontend via the qualified flag - see
        # player_percentiles_allow_unqualified's docstring for exactly how
        # the ranking population is kept clean of the unqualified player's
        # own row. The threshold-free pool is only ever built (a real,
        # second league-wide query) when actually needed.
        unqualified_pool = None if player_id in pool.index else _pitcher_pool_unqualified(conn, season, split_filter)
        pct, pct_qualified = player_percentiles_allow_unqualified(pool, player_id, PITCHER_POLARITY, unqualified_pool)
        if real_xfip is None and "xfip" in pct:
            next(c for c in base["card"] if c["label"] == xfip_label)["value"] = format_value(pct["xfip"][0], "{:.2f}")
        base["percentiles"] = _percentile_groups(pct, PITCHER_LABELS, PITCHER_FMT, PITCHER_GROUPS, qualified=pct_qualified)
        # FB VAA's percentile itself is never flipped for a sinkerballer -
        # it stays a plain, consistent "how flat is this fastball vs. the
        # league" rank for every pitcher - but a low percentile means
        # something different (good, not bad) for a pitcher whose PRIMARY
        # fastball is a sinker, so attach an explanatory note rather than
        # silently inverting the number.
        if player_id in pool.index and pool.loc[player_id].get("fb_vaa_primary_type") == "SI":
            for group in base["percentiles"]:
                for m in group["metrics"]:
                    if m["key"] == "fb_vaa":
                        m["note"] = "Sinkerballers want a steep angle, so a low percentile is good here."
        yield ("step", "Computing percentiles")

        # Movement is a property of the pitch itself, not who's in the box -
        # deliberately NOT filtered by split_filter (unlike everything else
        # on this page) so the plot stays static across the L/R toggle;
        # season is still a real axis (a real arsenal can differ year to
        # year) and is not held fixed here.
        mv = _movement_plot_data(conn, season, player_id)
        arm_angle = _pitcher_arm_angle(conn, season, player_id)
        base["pitch_usage_by_stand"] = _pitch_usage_by_stand(conn, season, player_id)
        aa_pct = _pitcher_approach_angle_percentile(conn, season, player_id, throws)
        base["rubber_position"] = {
            "release_pos_x": _clean(_pitcher_rubber_position(conn, season, player_id)),
            "throws": throws,
            "angle_deg": _clean(aa_pct["angle_deg"]) if aa_pct else None,
            "percentile": _clean(aa_pct["percentile"]) if aa_pct else None,
        }
        base["babip_against"] = {
            "value": _clean(stats["babip"]),
            "value_str": format_value(stats["babip"], "{:.3f}"),
        }


        summary_rows = []
        filtered = mv
        if not mv.empty:
            closest_frames = []
            for pt, group in mv.groupby("pitch_type"):
                avg_hb, avg_ivb = group["HB"].mean(), group["IVB"].mean()
                summary_rows.append({
                    "pitch_type": pt, "hb": _clean(avg_hb), "ivb": _clean(avg_ivb), "n_pitches": len(group),
                })
                # Only plot the half of points closest to this pitch type's
                # own average shape - decluttering, the summary stats above
                # are still computed from every pitch, not just the kept half.
                dist = ((group["HB"] - avg_hb) ** 2 + (group["IVB"] - avg_ivb) ** 2) ** 0.5
                keep_n = max(1, len(group) // 2)
                closest_frames.append(group.loc[dist.sort_values().index[:keep_n]])
            filtered = pd.concat(closest_frames)
            summary_rows.sort(key=lambda r: -r["n_pitches"])

        peer_movement = _similar_arm_angle_movement(conn, season, player_id)
        base["movement_plot"] = {
            "arm_angle": _clean(arm_angle),
            "points": [
                {"pitch_type": r["pitch_type"], "hb": _clean(r["HB"]), "ivb": _clean(r["IVB"])}
                for r in filtered.to_dict("records")
            ] if not mv.empty else [],
            "summary": summary_rows,
            # Real league-wide average movement per pitch type, among OTHER
            # pitchers whose own season-average arm angle is within +/-3deg
            # of this pitcher's - powers the movement plot's "average
            # movement" reference circles (a delivery-comparable peer
            # group's average, not this pitcher's own self-referential mean).
            "peer_avg_movement": {
                pt: {"hb": _clean(v["hb"]), "ivb": _clean(v["ivb"]),
                     "n_pitchers": int(v["n_pitchers"]), "n_pitches": int(v["n_pitches"])}
                for pt, v in peer_movement.items()
            },
        }
        yield ("step", "Computing movement profile")

        table = pitcher_pitch_table(conn, season, player_id, split_filter, stuff)

        stuff_by_stand = _stuff_plus_by_stand_table(conn, season)
        pitch_types_ordered = list(table.index) if not table.empty else []
        base["stuff_breakdown"] = _stuff_breakdown(stuff, stuff_by_stand, overall_stuff, player_id, pitch_types_ordered)

        if not table.empty:
            table = table.sort_values("usage_pct", ascending=False)
            total_row = _pitcher_league_avg_row(conn, season, split_filter)
            rows, total_row_cells = _table_to_rows(table, PITCHER_TABLE_COLUMNS, PITCHER_TABLE_FMT, total_row)
        else:
            rows, total_row_cells = [], None
        base["pitch_table"] = {"columns": [{"key": k, "label": v} for k, v in PITCHER_TABLE_COLUMNS],
                                "rows": rows, "summary_row": total_row_cells, "summary_label": "League Avg"}
        yield ("step", "Building pitch table")

    else:
        pool = _batter_pool(conn, season, split_filter)
        yield ("step", "Loading league pools")

        stats = batter_counting_stats(conn, season, player_id, split_filter)

        base["card"] = [
            {"label": "PA", "value": stats["n_pa"]},
            {"label": "HR", "value": stats["hr"]},
            {"label": "AVG", "value": format_value(stats["AVG"], "{:.3f}").lstrip("0")},
            {"label": "OBP", "value": format_value(stats["OBP"], "{:.3f}").lstrip("0")},
            {"label": "OPS", "value": format_value(stats["OPS"], "{:.3f}").lstrip("0")},
        ]
        if not split_filter:  # season totals: no source splits them by the pitcher's throwing hand
            base["card"] += [
                {"label": "wRC+", "value": format_value(_real_sabermetric(conn, season, player_id, "wrc_plus"), "{:.0f}")},
                {"label": "fWAR", "value": format_value(_real_sabermetric(conn, season, player_id, "war_batting"), "{:.1f}")},
            ]

        all_pool = _batter_pool(conn, season, None)
        archetype_pct = player_percentiles(all_pool, player_id, BATTER_POLARITY)
        archetype = classify_batter_archetype(archetype_pct) if archetype_pct else None
        base["badge"] = {
            "kind": "archetype",
            "value": archetype,
            "description": ARCHETYPE_DESCRIPTIONS.get(archetype, "") if archetype else "",
        } if archetype else None
        yield ("step", "Computing stats")

        # Same unqualified-but-shaded treatment as the pitcher side above.
        # Only this batter's row: building the whole league's took the 1 GB machine out of memory.
        unqualified_pool = None if player_id in pool.index else batter_percentile_metrics(
            conn, season, throws_filter=split_filter, player_id=player_id)
        pct, pct_qualified = player_percentiles_allow_unqualified(pool, player_id, BATTER_POLARITY, unqualified_pool)
        base["percentiles"] = _percentile_groups(pct, BATTER_LABELS, BATTER_FMT, BATTER_GROUPS, qualified=pct_qualified)
        yield ("step", "Computing percentiles")

        zones = _field_zone_pcts(conn, season, player_id, split_filter)
        base["swing_field"] = {
            "lf": _clean(zones["lf"]), "cf": _clean(zones["cf"]), "rf": _clean(zones["rf"]),
            "locations": zones["locations"],
            "highlight_side": zones["highlight_side"],
            "highlight_opacity": _clean(zones["highlight_opacity"]),
        }

        # Swing description cards (Attack Angle/Direction/Length/Tilt) are
        # deliberately NOT split-aware, per direction - a swing doesn't
        # change based on who's selected as the opposing hand toggle, same
        # reasoning the pitcher side's movement plot already uses. profile
        # is loaded unsplit (None), and percentiles/archetypes come from
        # `archetype_pct` (the ALL-split pool computed above for the
        # archetype badge) instead of the split-aware `pct`, so nothing
        # here moves when the page's L/R toggle changes.
        profile = _swing_profile_unsplit(conn, season, player_id)
        league_swing = _league_swing_profile(conn, season)
        bat_speed_pct = archetype_pct.get("bat_speed", (None, None))[1]
        swing_length_pct = archetype_pct.get("swing_length", (None, None))[1]
        attack_angle_pct = archetype_pct.get("attack_angle", (None, None))[1]
        attack_direction_pct = archetype_pct.get("attack_direction", (None, None))[1]
        swing_tilt_value, swing_tilt_pct = archetype_pct.get("swing_path_tilt", (None, None))
        # The league average for this one comes from the same unsplit all_pool
        # (a plain column mean across every qualifying batter).
        league_swing_tilt = all_pool["swing_path_tilt"].mean() if "swing_path_tilt" in all_pool else None
        base["swing_3d"] = {
            "bats": bats,
            "bat_speed": _clean(profile.get("bat_speed")),
            "bat_speed_pct": _clean(bat_speed_pct),
            "attack_angle": _clean(profile.get("attack_angle")),
            "attack_angle_pct": _clean(attack_angle_pct),
            "attack_direction": _clean(profile.get("attack_direction")),
            "attack_direction_pct": _clean(attack_direction_pct),
            "swing_length": _clean(profile.get("swing_length")),
            "swing_length_pct": _clean(swing_length_pct),
            "swing_path_tilt": _clean(swing_tilt_value),
            "swing_path_tilt_pct": _clean(swing_tilt_pct),
            "league_avg": {
                "bat_speed": _clean(league_swing.get("bat_speed")),
                "attack_angle": _clean(league_swing.get("attack_angle")),
                "attack_direction": _clean(league_swing.get("attack_direction")),
                "swing_length": _clean(league_swing.get("swing_length")),
                "swing_path_tilt": _clean(league_swing_tilt),
            },
        }
        yield ("step", "Computing swing profile")

        table = batter_pitch_type_table(conn, season, player_id, split_filter)
        if not table.empty:
            lg_row = _league_avg_batter_row(conn, season, split_filter)
            rows, league_row = _table_to_rows(table, BATTER_TABLE_COLUMNS, PITCHER_TABLE_FMT | {
                "OPS": "{:.3f}", "wOBA": "{:.3f}", "xwOBA": "{:.3f}", "K_pct": "{:.1%}",
                "whiff_pct": "{:.1%}", "barrel_pct": "{:.1%}", "pct_faced": "{:.1%}",
            }, lg_row)
        else:
            rows, league_row = [], None
        base["pitch_type_table"] = {"columns": [{"key": k, "label": v} for k, v in BATTER_TABLE_COLUMNS],
                                     "rows": rows, "summary_row": league_row, "summary_label": "League Avg"}
        yield ("step", "Building pitch table")

    yield ("done", base)


@router.get("/player/{player_id}")
def get_player(
    player_id: int,
    role: str = Query("pitcher", pattern="^(pitcher|batter)$"),
    split: str = Query("ALL", pattern="^(ALL|L|R)$"),
    season: int = Query(CURRENT_SEASON, ge=2015, le=2030),
    conn=Depends(get_conn),
):
    for kind, payload in _build_player_steps(conn, player_id, role, split, season):
        if kind == "done":
            return payload
    raise HTTPException(status_code=500, detail="Player payload generator produced no result")


@router.get("/player/{player_id}/last-5")
def get_player_last_5(
    player_id: int,
    role: str = Query("pitcher", pattern="^(pitcher|batter)$"),
    season: int = Query(CURRENT_SEASON, ge=2015, le=2030),
    conn=Depends(get_conn),
):
    """Last five games with the top-performer highlight filled in - the part of
    the player payload that needs full-day leaderboards, split out so the page
    doesn't wait on it."""
    games = _last_5_games(conn, season, player_id, role)
    if games is None:
        raise HTTPException(status_code=502, detail="Recent games couldn't be loaded")
    return {"last_5_games": games}


@router.get("/player/{player_id}/progress")
def get_player_progress(
    player_id: int,
    role: str = Query("pitcher", pattern="^(pitcher|batter)$"),
    split: str = Query("ALL", pattern="^(ALL|L|R)$"),
    season: int = Query(CURRENT_SEASON, ge=2015, le=2030),
):
    """Newline-delimited-JSON version of GET /player/{id} for the Player
    page's own loading bar: one line per real checkpoint as
    _build_player_steps finishes it (`{"type":"progress","step":...,
    "index":N,"total":PLAYER_LOAD_STEPS}`), then one final line with the
    complete payload (`{"type":"done","data":{...}}`) - same computation,
    same result, just observable mid-flight instead of arriving as a single
    opaque wait. Opens its OWN sqlite connection (rather than the usual
    Depends(get_conn)) since that dependency's cleanup timing relative to a
    StreamingResponse's body being fully sent isn't guaranteed the way a
    plain return value's is - this sidesteps the question entirely."""
    import sqlite3
    from api.db import DB_PATH

    # Checked BEFORE the StreamingResponse is constructed - a StreamingResponse
    # commits to its 200 status as soon as it starts sending, before it pulls
    # even the first item from the body generator, so a 404 raised from
    # inside gen() below would arrive as a broken 200 response instead of a
    # clean 404. This mirrors _build_player_steps' own not-found check so a
    # bad player_id fails the same way on both endpoints.
    precheck_conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    try:
        exists = precheck_conn.execute(
            "SELECT 1 FROM players WHERE player_id = ?", (player_id,)
        ).fetchone()
    finally:
        precheck_conn.close()
    if exists is None:
        raise HTTPException(status_code=404, detail="Player not found")

    def gen():
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA cache_size = -32000")
        conn.execute("PRAGMA temp_store = MEMORY")
        conn.execute("PRAGMA mmap_size = 268435456")
        try:
            index = 0
            for kind, payload in _build_player_steps(conn, player_id, role, split, season):
                if kind == "step":
                    index += 1
                    yield json.dumps({"type": "progress", "step": payload, "index": index, "total": PLAYER_LOAD_STEPS}) + "\n"
                else:
                    yield json.dumps({"type": "done", "data": payload}) + "\n"
        finally:
            conn.close()

    return StreamingResponse(gen(), media_type="application/x-ndjson")


# ---------------------------------------------------------------------------
# Part C2: Tunneling pair composite (separate endpoint — slow first call)
# ---------------------------------------------------------------------------

@router.get("/player/{player_id}/tunneling-pairs")
def get_tunneling_pairs(
    player_id: int,
    season: int = Query(CURRENT_SEASON, ge=2015, le=2030),
    conn=Depends(get_conn),
):
    """Per-pitch-type-pair tunneling composite scores for one pitcher-season.
    Returned as a separate endpoint (not baked into /player/{id}) because
    the first season call builds all ~2700 pairs (~minutes); subsequent calls
    are cached. The frontend fetches this after the main player payload lands."""
    all_season_pairs = _tunneling_pair_season(conn, season)
    if all_season_pairs is None or all_season_pairs.empty:
        return []
    total_row = conn.execute(
        "SELECT COUNT(*) FROM pitches WHERE pitcher_id = ? AND season = ?",
        (player_id, season),
    ).fetchone()
    total_pitches = total_row[0] if total_row else None
    return pitcher_pairs_from_season(all_season_pairs, player_id, total_pitches)


# ---------------------------------------------------------------------------
# Part C2: Player season list (seasons with pitch data + team per season)
# ---------------------------------------------------------------------------

@router.get("/players/{player_id}/seasons")
def get_player_seasons(player_id: int, conn=Depends(get_conn)):
    """Seasons this player has pitch data in, most recent first.
    Each entry includes the team_id they were on that season (most-used team).
    Team derivation differs by role:
      - pitcher in Top inning  → pitching for home team
      - pitcher in Bot inning  → pitching for away team
      - batter  in Top inning  → batting for away team
      - batter  in Bot inning  → batting for home team
    We run separate subqueries for each role and aggregate before picking the
    plurality team per season so two-way players also work correctly."""
    rows = conn.execute(
        """
        SELECT season, team_id, SUM(n) AS total FROM (
            SELECT p.season,
                   CASE p.inning_topbot WHEN 'Top' THEN g.home_team ELSE g.away_team END AS team_id,
                   COUNT(*) AS n
            FROM pitches p JOIN games g ON p.game_id = g.game_id
            WHERE p.pitcher_id = ?
            GROUP BY p.season, team_id
            UNION ALL
            SELECT p.season,
                   CASE p.inning_topbot WHEN 'Top' THEN g.away_team ELSE g.home_team END AS team_id,
                   COUNT(*) AS n
            FROM pitches p JOIN games g ON p.game_id = g.game_id
            WHERE p.batter_id = ?
            GROUP BY p.season, team_id
        )
        GROUP BY season, team_id
        ORDER BY season DESC, total DESC
        """,
        (player_id, player_id),
    ).fetchall()

    seen = {}
    for season, team_id, _ in rows:
        if season not in seen:
            seen[season] = int(team_id) if team_id else None

    return [{"season": s, "team_id": t} for s, t in seen.items()]


@router.get("/players/{player_id}/career-seasons")
def get_career_seasons(player_id: int, role: str = Query("pitcher", pattern="^(pitcher|batter)$"),
                       conn=Depends(get_conn)):
    """Seasons this player has pitch data in as a pitcher or as a batter, newest first. Feeds the
    player page's year buttons, so they only offer years inside the player's career. Asks the
    (season, player) indexes about each season instead of reading the player's pitches."""
    column = "pitcher_id" if role == "pitcher" else "batter_id"
    seasons = [r[0] for r in conn.execute("SELECT DISTINCT season FROM games ORDER BY season DESC")]
    return [s for s in seasons
            if conn.execute(f"SELECT 1 FROM pitches WHERE season = ? AND {column} = ? LIMIT 1", (s, player_id)).fetchone()]


# ---------------------------------------------------------------------------
# Part D: Outing breakdown endpoints (pitchers only)
# ---------------------------------------------------------------------------

@router.get("/players/{player_id}/outings")
def get_pitcher_outings(
    player_id: int,
    season: int = Query(CURRENT_SEASON, ge=2015, le=2030),
    conn=Depends(get_conn),
):
    """
    List of games (outings) a pitcher appeared in during the given season,
    ordered most recent first. Pitchers only — batters should use the
    per-game stats on their own profile.
    """
    rows = conn.execute(
        """
        SELECT g.game_id, g.game_date,
               COALESCE(ht.abbreviation, CAST(g.home_team AS TEXT)) AS home_abbr,
               COALESCE(at.abbreviation, CAST(g.away_team AS TEXT)) AS away_abbr,
               SUM(p.description NOT IN ('automatic_ball', 'automatic_strike')) AS n_pitches
        FROM pitches p
        JOIN games g ON p.game_id = g.game_id
        LEFT JOIN teams ht ON CAST(g.home_team AS INTEGER) = ht.team_id
        LEFT JOIN teams at ON CAST(g.away_team AS INTEGER) = at.team_id
        WHERE p.pitcher_id = ? AND p.season = ?
        GROUP BY g.game_id
        ORDER BY g.game_date DESC, g.game_number DESC, g.game_id DESC
        """,
        (player_id, season),
    ).fetchall()

    if not rows:
        return []

    return [
        {
            "game_id": r[0],
            "game_date": r[1],
            "home_team": r[2],
            "away_team": r[3],
            "n_pitches": r[4],
            "label": f"{r[1]} — {r[3]} @ {r[2]} ({r[4]}p)",
        }
        for r in rows
    ]


def _zone_pct(df):
    located = df["zone"].dropna()
    return round(float(located.isin(IN_ZONE_CODES).mean()) * 100, 1) if len(located) else None


@router.get("/players/{player_id}/outing")
def get_pitcher_outing(
    player_id: int,
    game_id: int = Query(...),
    season: int = Query(CURRENT_SEASON, ge=2015, le=2030),
    conn=Depends(get_conn),
):
    """
    Full pitch-by-pitch breakdown for one outing plus per-pitch-type
    aggregate stats. Includes Stuff+/Deception+ mean per pitch type where
    available from the live model scoring.
    """
    # ---- raw pitches for this outing ----
    pitches_df = pd.read_sql(
        """
        SELECT pitch_type, release_speed, release_spin_rate,
               pfx_x * CASE p_throws WHEN 'R' THEN -12 ELSE 12 END AS hb,  -- inches, positive = arm side
               pfx_z * 12 AS ivb, release_extension,
               description, events, zone,
               balls, strikes, stand, launch_speed, bb_type,
               game_id, at_bat_number, pitch_number, inning, inning_topbot,
               outs_when_up, post_home_score, post_away_score
        FROM pitches
        WHERE pitcher_id = ? AND game_id = ? AND season = ?
        ORDER BY at_bat_number, pitch_number
        """,
        conn,
        params=(player_id, game_id, season),
    )

    if pitches_df.empty:
        return {"game_id": game_id, "pitch_types": [], "pitches": []}
    # Knuckle-curves count as curveballs, as on the player page (and in Stuff+, which has no KC grade).
    pitches_df["pitch_type"] = pitches_df["pitch_type"].replace(PITCH_TYPE_MERGE)

    # ---- per-pitch-type stats ----
    d = pitches_df["description"]
    pitches_df["_swing"] = d.isin(SWING_DESCRIPTIONS)
    pitches_df["_whiff"] = d.isin(WHIFF_DESCRIPTIONS)
    pitches_df["_called_strike"] = d == "called_strike"
    pitches_df["_first_pitch"] = (pitches_df["balls"] == 0) & (pitches_df["strikes"] == 0)
    pitches_df["_fp_strike"] = pitches_df["_first_pitch"] & d.isin(STRIKE_DESCRIPTIONS)

    # Season averages + counts in one query (for delta arrows and yr_usage_pct)
    season_agg_df = pd.read_sql(
        """SELECT CASE pitch_type WHEN 'KC' THEN 'CU' ELSE pitch_type END AS type, COUNT(*) as n_pitches,
                  AVG(release_speed) as avg_velo,
                  AVG(pfx_x * CASE p_throws WHEN 'R' THEN -12 ELSE 12 END) as avg_hb,
                  AVG(pfx_z * 12) as avg_ivb, AVG(release_spin_rate) as avg_spin
           FROM pitches WHERE pitcher_id = ? AND season = ? AND pitch_type IS NOT NULL
             AND description NOT IN ('automatic_ball', 'automatic_strike') GROUP BY type""",
        conn, params=(player_id, season),
    )
    season_total_all = int(season_agg_df["n_pitches"].sum())
    season_type_counts = dict(zip(season_agg_df["type"], season_agg_df["n_pitches"].astype(int)))
    season_avg = {row.type: row for _, row in season_agg_df.iterrows()}

    # Outing-level aggregates
    _ev_col = pitches_df.loc[pitches_df["bb_type"].notna(), "launch_speed"].dropna()  # balls in play, not fouls
    max_ev = round(float(_ev_col.max()), 1) if not _ev_col.empty else None
    avg_ev = round(float(_ev_col.mean()), 1) if not _ev_col.empty else None
    _velo_col = pitches_df["release_speed"].dropna()
    max_velo = round(float(_velo_col.max()), 1) if not _velo_col.empty else None
    avg_velo = round(float(_velo_col.mean()), 1) if not _velo_col.empty else None

    _p_row = conn.execute(
        "SELECT name FROM players WHERE player_id = ?", (player_id,)
    ).fetchone()
    _player_name_cached = _p_row[0] if _p_row else None
    # The team he pitched for in this game, not the one he is on now.
    _sides = team_in_game(conn, game_id, "pitcher", pitches_df["inning_topbot"].iloc[0])
    player_team_id = _sides[0] if _sides else None

    # Stat line for the outing. The official box score wins where it has a number: when a pitcher is replaced
    # during an at-bat, the walk or strikeout can count for either one.
    _bx_stats = None
    _bx_ip, _bx_r, _bx_er, _bx_era = None, None, None, None
    try:
        _bx = fetch_boxscore(game_id)
        _bx_stats = pitcher_daily_stats(_bx, player_id)
        if _bx_stats:
            _bx_ip = _bx_stats.get("ip")
            _bx_r = _bx_stats.get("r")
            _bx_er = _bx_stats.get("er")
            _raw_era = _bx_stats.get("season_era")
            if _raw_era not in (None, "-", "-.--"):
                try:
                    _bx_era = round(float(_raw_era), 2)
                except (ValueError, TypeError):
                    pass
    except Exception:
        pass

    events = pitches_df["events"]
    # Balls and strikes given by rule (pitch clock, intentional walk) were never thrown.
    n_thrown = int((~d.isin(AUTOMATIC_DESCRIPTIONS)).sum())
    stat_line = {
        "ip": _bx_ip or format_innings(outs_on_field(conn, pitches_df).sum()),
        "k": _bx_stats["k"] if _bx_stats else int(events.isin(["strikeout", "strikeout_double_play"]).sum()),
        "bb": _bx_stats["bb"] if _bx_stats else int(events.isin(["walk", "intent_walk"]).sum()),
        "h": int(pitches_df["events"].isin(["single","double","triple","home_run"]).sum()),
        "hr": int(pitches_df["events"].isin(["home_run"]).sum()),
        "r": _bx_r,
        "er": _bx_er,
        "era": _bx_era,
        "total_pitches": n_thrown,
        "total_whiffs": int(pitches_df["_whiff"].sum()),
        "zone_pct": _zone_pct(pitches_df),
        "first_pitch_strike_pct": round(
            pitches_df.loc[pitches_df["_first_pitch"], "_fp_strike"].mean() * 100, 1
        ) if pitches_df["_first_pitch"].any() else None,
    }

    stuff_season = None
    try:
        stuff_season = _stuff_plus_table(conn, season)
    except Exception:
        pass

    summaries = []
    total_pitches = int(pitches_df["pitch_type"].notna().sum())  # shares add to 100% of the typed pitches
    for pt, grp in pitches_df.groupby("pitch_type"):
        n = len(grp)
        swings = int(grp["_swing"].sum())
        whiffs = int(grp["_whiff"].sum())
        whiff_rate = whiffs / swings if swings > 0 else None

        sa = season_avg.get(pt)

        def mean_col(col):
            s = grp[col].dropna()
            return float(s.mean()) if not s.empty else None

        def rounded(value, digits):
            return None if value is None else round(value, digits)

        # Differences are taken before any rounding.
        def delta(val, col):
            if val is None or sa is None or pd.isna(sa[col]):
                return None
            return round(val - float(sa[col]), 1)

        velo = mean_col("release_speed")
        hb = mean_col("hb")
        ivb = mean_col("ivb")
        spin = mean_col("release_spin_rate")

        fp_pitches = grp[grp["_first_pitch"]]
        fp_strike_pct = round(fp_pitches["_fp_strike"].mean() * 100, 1) if not fp_pitches.empty else None
        zone_pct = _zone_pct(grp)

        pt_stuff = None
        if stuff_season is not None:
            try:
                idx = (player_id, pt)
                if idx in stuff_season.index:
                    pt_stuff = round(float(stuff_season.loc[idx, "stuff_plus"]), 0)
            except Exception:
                pass

        # New fields for the detailed outing breakdown table
        called_strikes_n = int(grp["_called_strike"].sum())
        k_count = int(grp["events"].isin(["strikeout", "strikeout_double_play"]).sum())
        rhh_n = int((grp["stand"] == "R").sum())
        lhh_n = int((grp["stand"] == "L").sum())
        yr_count = season_type_counts.get(pt, 0)
        yr_usage_pct = round(yr_count / season_total_all * 100, 1) if season_total_all > 0 else None

        summaries.append({
            "pitch_type": pt,
            "count": n,
            "usage_pct": round(n / total_pitches * 100, 1),
            "yr_usage_pct": yr_usage_pct,
            "rhh_count": rhh_n,
            "rhh_pct": round(rhh_n / total_pitches * 100, 1),
            "lhh_count": lhh_n,
            "lhh_pct": round(lhh_n / total_pitches * 100, 1),
            "avg_velo": rounded(velo, 2),
            "velo_delta": delta(velo, "avg_velo"),
            "avg_spin": rounded(spin, 0),
            "spin_delta": delta(spin, "avg_spin"),
            "avg_hb": rounded(hb, 1),
            "hb_delta": delta(hb, "avg_hb"),
            "avg_ivb": rounded(ivb, 1),
            "ivb_delta": delta(ivb, "avg_ivb"),
            "swings": swings,
            "called_strikes": called_strikes_n,
            "k_count": k_count,
            "whiffs": whiffs,
            "whiff_rate": round(whiff_rate * 100, 1) if whiff_rate is not None else None,
            "zone_pct": zone_pct,
            "first_pitch_strike_pct": fp_strike_pct,
            "stuff_plus": pt_stuff,
        })

    summaries.sort(key=lambda x: -x["count"])

    game_row = conn.execute(
        """SELECT g.game_date,
                  COALESCE(ht.abbreviation, CAST(g.home_team AS TEXT)) AS home_abbr,
                  COALESCE(at.abbreviation, CAST(g.away_team AS TEXT)) AS away_abbr
           FROM games g
           LEFT JOIN teams ht ON CAST(g.home_team AS INTEGER) = ht.team_id
           LEFT JOIN teams at ON CAST(g.away_team AS INTEGER) = at.team_id
           WHERE g.game_id = ?""",
        (game_id,),
    ).fetchone()

    home_abbr = game_row[1] if game_row else None
    away_abbr = game_row[2] if game_row else None

    # Find the opposing pitcher (the other pitcher who started that game)
    opp_row = conn.execute(
        """SELECT p.pitcher_id, pl.name
           FROM pitches p
           LEFT JOIN players pl ON pl.player_id = p.pitcher_id
           WHERE p.game_id = ? AND p.season = ? AND p.pitcher_id != ?
             AND p.inning_topbot != ?
           ORDER BY p.at_bat_number
           LIMIT 1""",
        (game_id, season, player_id, pitches_df["inning_topbot"].iloc[0]),
    ).fetchone()
    opp_pitcher = {"player_id": int(opp_row[0]), "name": opp_row[1] or "Opponent"} if opp_row else None

    player_name_row = (_player_name_cached,)

    # ---- at-bat sequences for pitch sequence chart ----
    RESULT_LABELS = {
        "strikeout": "K", "strikeout_double_play": "KDP",
        "walk": "BB", "intent_walk": "IBB",
        "single": "1B", "double": "2B", "triple": "3B", "home_run": "HR",
        "field_out": "OUT", "force_out": "FC", "grounded_into_double_play": "DP",
        "double_play": "DP", "sac_fly": "SF", "sac_bunt": "SH",
        "fielders_choice_out": "FC", "fielders_choice": "FC",
        "hit_by_pitch": "HBP", "catcher_interf": "CI",
        "other_out": "OUT", "triple_play": "TP",
    }
    sequences = []
    if "at_bat_number" in pitches_df.columns:
        for ab_num, ab_grp in pitches_df.sort_values("pitch_number").groupby("at_bat_number"):
            ab_pitches = [
                {
                    "pt": row["pitch_type"] if pd.notna(row["pitch_type"]) else "??",
                    "v": round(float(row["release_speed"]), 1) if pd.notna(row["release_speed"]) else None,
                    "d": row["description"] if pd.notna(row["description"]) else "",
                    "b": int(row["balls"]) if pd.notna(row["balls"]) else 0,
                    "s": int(row["strikes"]) if pd.notna(row["strikes"]) else 0,
                }
                for row in ab_grp.to_dict("records")
            ]
            ev_series = ab_grp["events"].dropna()
            raw_result = ev_series.iloc[-1] if not ev_series.empty else None
            result_label = RESULT_LABELS.get(raw_result, raw_result.upper()[:3] if raw_result else "?")
            sequences.append({
                "ab": int(ab_num),
                "inn": int(ab_grp["inning"].iloc[0]),
                "stand": ab_grp["stand"].iloc[0] if pd.notna(ab_grp["stand"].iloc[0]) else "R",
                "pitches": ab_pitches,
                "result": result_label,
                "raw_result": raw_result,
            })

    return {
        "game_id": game_id,
        "game_date": game_row[0] if game_row else None,
        "home_team": home_abbr,
        "away_team": away_abbr,
        "player_id": player_id,
        "player_name": player_name_row[0] if player_name_row else None,
        "player_team_id": player_team_id,
        "opp_pitcher": opp_pitcher,
        "max_ev": max_ev,
        "avg_ev": avg_ev,
        "max_velo": max_velo,
        "avg_velo": avg_velo,
        "stat_line": stat_line,
        "pitch_types": summaries,
        "sequences": sequences,
    }



@router.get("/players/{player_id}/rolling-xwoba")
def get_rolling_xwoba(
    player_id: int,
    season: int = Query(CURRENT_SEASON, ge=2015, le=2030),
    conn=Depends(get_conn),
):
    """Raw per-qualifying-PA xwOBA for a batter; client computes horizons and smoothing."""
    points = batter_rolling_xwoba(conn, season, player_id)
    lg_avg = _league_avg_xwoba(conn, season)
    return {"points": points, "league_avg": lg_avg}
