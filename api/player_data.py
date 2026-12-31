"""
The saved lookups behind the player page: league pools and averages, the four scores, the last five games, teams and
injury status. The player page, Outings, Compare, Career and the warm-up all read them from here.
"""
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from analytics.location_v3_model import pitcher_score as location_v3_pitcher_score
from analytics.metrics import classify_pitcher_roles
from analytics.percentiles import pitcher_percentile_metrics
from analytics.player_page import (
    all_pitcher_arm_angles, approach_angle_pool, field_zone_pcts, league_average_batter_row,
    league_average_swing_profile, league_avg_xwoba, movement_plot_data, peer_movement_table, pitch_usage_by_stand,
    pitcher_approach_angle_percentile, pitcher_arm_angle, pitcher_league_avg_row, pitcher_rubber_position,
    player_last_n_games, similar_arm_angle_movement, swing_profile,
)
from analytics.score_parquet_cache import score_path
from analytics.stuff_model import compute_stuff_plus, compute_stuff_plus_by_stand
from analytics.tunneling_pair_composite import _qualifying_total_pitches, pitcher_composite_scores, season_all_pairs
from analytics.wpa import find_walkoff_batter
from api import past_season_snapshot
from api.cache import ttl_cache
from api.presentation import format_row, format_value
from api.routers.career import _per_season_teams_bulk, _teams_info
from api.routers.deception_report import _bracket as _deception_bracket
from api.routers.top_performers import _leaderboard
from config.model_policy import CURRENT_SEASON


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
    if pairs.empty:
        return {}
    scores = pitcher_composite_scores(conn, season, all_pairs_df=pairs, total_pitches=_tunneling_totals_season(conn, season))
    return {int(pid): float(v) for pid, v in zip(scores["pitcher_id"], scores["tunneling_plus"])}


def _tunneling_plus_badge(conn, season, player_id):
    """One pitcher's Tunneling+ for a season, as shown on the player page, Career and Probable Pitchers."""
    try:
        return _tunneling_plus_season(conn, season).get(player_id)
    except Exception:
        return None


def _location_plus_badge(conn, season, player_id):
    """Location+ v3, with the same pitch minimum as its leaderboard."""
    try:
        return location_v3_pitcher_score(conn, season, player_id)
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
    otherwise computed live (expensive, cached at the season grain). Raises when that fails, so the failure
    isn't cached."""
    pre = _read_precomputed("tunneling_pairs_v2", season)
    if pre is not None:
        return pre
    from api.warmup import _trim_memory
    pairs = season_all_pairs(conn, season)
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
