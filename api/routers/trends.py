"""
Per-outing/per-game trend data for the Trend Viewer page.
GET /api/players/{player_id}/trends?role=pitcher|batter&season=2026|all&pitch_type=FF
Physical metrics for pitchers use fastball-only (FF/SI/FA) via fb_ keys.
Pitch Type category uses avg_ keys computed on the pitch_type-filtered dataset.
"""
from typing import Optional

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query

from analytics.metrics import GAME_NUMBER_SQL, compute_barrel, primary_fastball
from analytics.player_page import _add_flags, _add_arm_side_hb
from analytics.splits import (
    IN_ZONE_CODES, OUT_ZONE_CODES, STRIKEOUT_EVENTS, WALK_EVENTS,
    AUTOMATIC_DESCRIPTIONS,
)
from api import past_season_snapshot
from api.cache import ttl_cache
from api.db import available_seasons, get_conn
from config.model_policy import CURRENT_SEASON

router = APIRouter(prefix="/api")

_ROLE = "^(pitcher|batter)$"
_SEASON = r"^(all|\d{4})$"


def _one_season(conn, season):
    """The requested season as a number; only seasons the site has, so a made-up one never starts a scan."""
    year = int(season)
    if year != CURRENT_SEASON and year not in available_seasons(conn):
        raise HTTPException(422, "No data for that season.")
    return year


_PITCHER_SELECT = """
    SELECT game_id, game_date, season,
           p_throws, pitch_type,
           release_speed, release_spin_rate, release_extension,
           pfx_x, pfx_z, zone,
           description, events, bb_type
    FROM pitches p
    WHERE pitcher_id = ?
"""

_BATTER_SELECT = """
    SELECT game_id, game_date, season,
           launch_speed, launch_angle,
           estimated_woba_using_speedangle,
           description, zone, events, bb_type
    FROM pitches p
    WHERE batter_id = ?
"""

PITCHER_METRICS = [
    # Physical — fastball-only (fb_ prefix)
    {"key": "fb_avg_velo", "label": "FB Velocity",    "category": "Physical",   "unit": "mph", "decimals": 1},
    {"key": "fb_max_velo", "label": "FB Max Velo",    "category": "Physical",   "unit": "mph", "decimals": 1},
    {"key": "fb_avg_spin", "label": "FB Spin",        "category": "Physical",   "unit": "rpm", "decimals": 0},
    {"key": "fb_avg_ivb",  "label": "FB IVB",         "category": "Physical",   "unit": "in",  "decimals": 1},
    {"key": "fb_avg_hb",   "label": "FB Arm-Side HB", "category": "Physical",   "unit": "in",  "decimals": 1},
    {"key": "fb_avg_ext",  "label": "FB Extension",   "category": "Physical",   "unit": "ft",  "decimals": 1},
    # Results — all pitches
    {"key": "k_pct",       "label": "K%",    "category": "Results", "unit": "%", "decimals": 1},
    {"key": "bb_pct",      "label": "BB%",   "category": "Results", "unit": "%", "decimals": 1},
    {"key": "zone_pct",    "label": "Zone%", "category": "Results", "unit": "%", "decimals": 1},
    {"key": "csw_pct",     "label": "CSW%",  "category": "Results", "unit": "%", "decimals": 1},
    {"key": "gb_pct",      "label": "GB%",   "category": "Results", "unit": "%", "decimals": 1},
    # Process — all pitches
    {"key": "whiff_pct",        "label": "Whiff%",     "category": "Process", "unit": "%", "decimals": 1},
    {"key": "chase_pct",        "label": "Chase%",     "category": "Process", "unit": "%", "decimals": 1},
    {"key": "zone_contact_pct", "label": "Z-Contact%", "category": "Process", "unit": "%", "decimals": 1},
    # Pitch Type — per selected pitch type (avg_ keys, computed on filtered dataset)
    {"key": "avg_velo",  "label": "Avg Velocity",    "category": "Pitch Type", "unit": "mph", "decimals": 1},
    {"key": "avg_spin",  "label": "Avg Spin",        "category": "Pitch Type", "unit": "rpm", "decimals": 0},
    {"key": "avg_ivb",   "label": "IVB",             "category": "Pitch Type", "unit": "in",  "decimals": 1},
    {"key": "avg_hb",    "label": "Arm-Side HB",     "category": "Pitch Type", "unit": "in",  "decimals": 1},
    {"key": "avg_ext",   "label": "Extension",       "category": "Pitch Type", "unit": "ft",  "decimals": 1},
    {"key": "pt_whiff_pct", "label": "Whiff%", "category": "Pitch Type", "unit": "%", "decimals": 1},
    {"key": "pt_zone_pct",  "label": "Zone%",  "category": "Pitch Type", "unit": "%", "decimals": 1},
    {"key": "pt_csw_pct",   "label": "CSW%",   "category": "Pitch Type", "unit": "%", "decimals": 1},
    # Misc
    {"key": "n_pitches", "label": "Pitch Count", "category": "Misc", "unit": "", "decimals": 0},
]

BATTER_METRICS = [
    # Physical
    {"key": "avg_ev",         "label": "Avg Exit Velo",    "category": "Physical", "unit": "mph", "decimals": 1},
    {"key": "max_ev",         "label": "Max Exit Velo",    "category": "Physical", "unit": "mph", "decimals": 1},
    {"key": "ev_90th",        "label": "90th Pct EV",      "category": "Physical", "unit": "mph", "decimals": 1},
    {"key": "avg_la",         "label": "Avg Launch Angle", "category": "Physical", "unit": "°",   "decimals": 1},
    {"key": "sweet_spot_pct", "label": "Sweet Spot%",      "category": "Physical", "unit": "%",   "decimals": 1},
    # Results
    {"key": "k_pct",        "label": "K%",        "category": "Results", "unit": "%", "decimals": 1},
    {"key": "bb_pct",       "label": "BB%",       "category": "Results", "unit": "%", "decimals": 1},
    {"key": "hard_hit_pct", "label": "Hard Hit%", "category": "Results", "unit": "%", "decimals": 1},
    {"key": "barrel_pct",   "label": "Barrel%",   "category": "Results", "unit": "%", "decimals": 1},
    {"key": "gb_pct",       "label": "GB%",       "category": "Results", "unit": "%", "decimals": 1},
    # Process
    {"key": "xwoba",             "label": "xwOBA",      "category": "Process", "unit": "",  "decimals": 3},
    {"key": "whiff_pct",         "label": "Whiff%",     "category": "Process", "unit": "%", "decimals": 1},
    {"key": "chase_pct",         "label": "Chase%",     "category": "Process", "unit": "%", "decimals": 1},
    {"key": "zone_contact_pct",  "label": "Z-Contact%", "category": "Process", "unit": "%", "decimals": 1},
    {"key": "swing_pct",         "label": "Swing%",     "category": "Process", "unit": "%", "decimals": 1},
    # Pitch Type — per selected pitch type (computed on pitch_type-filtered dataset)
    {"key": "pt_whiff_pct",      "label": "Whiff%",        "category": "Pitch Type", "unit": "%",   "decimals": 1},
    {"key": "pt_chase_pct",      "label": "Chase%",        "category": "Pitch Type", "unit": "%",   "decimals": 1},
    {"key": "pt_avg_ev",         "label": "Avg Exit Velo", "category": "Pitch Type", "unit": "mph", "decimals": 1},
    {"key": "pt_xwoba",          "label": "xwOBA",         "category": "Pitch Type", "unit": "",    "decimals": 3},
    {"key": "pt_hard_hit_pct",   "label": "Hard Hit%",     "category": "Pitch Type", "unit": "%",   "decimals": 1},
    {"key": "pt_sweet_spot_pct", "label": "Sweet Spot%",   "category": "Pitch Type", "unit": "%",   "decimals": 1},
    # Misc
    {"key": "n_pitches", "label": "Pitches Seen", "category": "Misc", "unit": "", "decimals": 0},
    {"key": "n_pa",      "label": "PA",            "category": "Misc", "unit": "", "decimals": 0},
]

# Which of a game's denominators ("weights" in each row) a metric is averaged over, so the page can roll
# several games together properly. Metrics not listed (maximums, percentiles, counts) only make sense per game.
_WEIGHT_OF = {
    "avg_ev": "ev", "hard_hit_pct": "bip", "barrel_pct": "bip", "sweet_spot_pct": "ev",
    "avg_la": "la", "gb_pct": "bip", "xwoba": "xwoba", "k_pct": "pa", "bb_pct": "pa",
    "whiff_pct": "swings", "chase_pct": "out_zone", "zone_pct": "zoned", "zone_contact_pct": "zone_swings",
    "swing_pct": "thrown", "csw_pct": "pitches",
    **{f"{prefix}avg_{m}": f"{prefix}{m}" for prefix in ("fb_", "") for m in ("velo", "spin", "ivb", "hb", "ext")},
}
for _m in PITCHER_METRICS + BATTER_METRICS:
    _m["weight"] = _WEIGHT_OF.get(_m["key"].removeprefix("pt_"))
_PHYSICAL_COLS = {"velo": "release_speed", "spin": "release_spin_rate", "ivb": "pfx_z", "hb": "hb", "ext": "release_extension"}


def _cf(v, decimals=3):
    if v is None:
        return None
    try:
        f = float(v)
        return None if np.isnan(f) else round(f, decimals)
    except (TypeError, ValueError):
        return None


def _pitcher_rows(conn, player_id, seasons, pitch_type=None):
    """One row per game for the Trends chart. `weights` holds each metric's denominator, so the page can combine
    games correctly (a whiff rate is weighted by swings, not by games)."""
    ph = ",".join("?" * len(seasons))
    extra = f" AND pitch_type = ?" if pitch_type else ""
    params = [player_id] + list(seasons) + ([pitch_type] if pitch_type else [])
    df = pd.read_sql(
        f"{_PITCHER_SELECT} AND season IN ({ph}){extra} ORDER BY game_date, {GAME_NUMBER_SQL}, game_id",
        conn, params=params,
    )
    if df.empty:
        return []
    df = _add_flags(df)
    df = _add_arm_side_hb(df)
    primary_fb = primary_fastball(df, "season")
    rows = []
    for (game_id, game_date, season), grp in df.groupby(
        ["game_id", "game_date", "season"], sort=False
    ):
        pa = grp[grp["events"].notna()]
        n = int((~grp["description"].isin(AUTOMATIC_DESCRIPTIONS)).sum())  # pitches thrown
        swings = int(grp["is_swing"].sum())
        whiffs = int(grp["is_whiff"].sum())
        in_zone = grp["zone"].isin(IN_ZONE_CODES)
        out_zone = grp["zone"].isin(OUT_ZONE_CODES)
        in_z = int(in_zone.sum())
        k = int(pa["events"].isin(STRIKEOUT_EVENTS).sum())
        bb = int(pa["events"].isin(WALK_EVENTS).sum())
        n_pa = len(pa)
        called_s = int((grp["description"] == "called_strike").sum())
        csw = called_s + whiffs
        out_z_count = int(out_zone.sum())
        chase_sw = int((grp["is_swing"] & out_zone).sum())
        zone_sw = int((grp["is_swing"] & in_zone).sum())
        zone_con = int((grp["is_swing"] & in_zone & ~grp["is_whiff"]).sum())
        bip = grp[grp["bb_type"].notna()]
        gb = int((bip["bb_type"] == "ground_ball").sum())

        # Fastball subset for physical metrics (or full set if pitch_type filter active)
        fb = grp if pitch_type else grp[grp["pitch_type"] == primary_fb.get(season)]
        hb_col = "hb" if "hb" in fb.columns else None

        # Pitch-type-filtered metrics (avg_ prefix, same keys used for Pitch Type category)
        pt_swings = int(grp["is_swing"].sum())
        pt_whiffs = int(grp["is_whiff"].sum())
        pt_in_z = int(in_zone.sum())
        pt_called = int((grp["description"] == "called_strike").sum())
        pt_csw = pt_called + pt_whiffs

        rows.append({
            "game_id":   int(game_id),
            "game_date": str(game_date),
            "season":    int(season),
            "n_pitches": n,
            # Counting
            "k_count":  k,
            "bb_count": bb,
            # Fastball-only physical
            "fb_avg_velo": _cf(fb["release_speed"].mean(), 1) if not fb.empty else None,
            "fb_max_velo": _cf(fb["release_speed"].max(), 1) if not fb.empty else None,
            "fb_avg_spin": _cf(fb["release_spin_rate"].mean(), 0) if not fb.empty else None,
            "fb_avg_ivb":  _cf(fb["pfx_z"].mean() * 12, 1) if not fb.empty else None,
            "fb_avg_hb":   _cf(fb[hb_col].mean(), 1) if hb_col and not fb.empty else None,
            "fb_avg_ext":  _cf(fb["release_extension"].mean(), 1) if not fb.empty else None,
            # All-pitches / pitch-type-filtered physical (Pitch Type category)
            "avg_velo": _cf(grp["release_speed"].mean(), 1),
            "avg_spin": _cf(grp["release_spin_rate"].mean(), 0),
            "avg_ivb":  _cf(grp["pfx_z"].mean() * 12, 1),
            "avg_hb":   _cf(grp["hb"].mean(), 1) if "hb" in grp.columns else None,
            "avg_ext":  _cf(grp["release_extension"].mean(), 1),
            # Results
            "k_pct":    _cf(k / n_pa * 100, 1) if n_pa else None,
            "bb_pct":   _cf(bb / n_pa * 100, 1) if n_pa else None,
            "zone_pct": _cf(in_z / (in_z + out_z_count) * 100, 1) if in_z + out_z_count else None,
            "csw_pct":  _cf(csw / n * 100, 1) if n else None,
            "gb_pct":   _cf(gb / len(bip) * 100, 1) if len(bip) else None,
            # Process
            "whiff_pct":        _cf(whiffs / swings * 100, 1) if swings else None,
            "chase_pct":        _cf(chase_sw / out_z_count * 100, 1) if out_z_count else None,
            "zone_contact_pct": _cf(zone_con / zone_sw * 100, 1) if zone_sw else None,
            # Pitch Type category results (same values, separate keys for lookup disambiguation)
            "pt_whiff_pct": _cf(pt_whiffs / pt_swings * 100, 1) if pt_swings else None,
            "pt_zone_pct":  _cf(pt_in_z / (pt_in_z + out_z_count) * 100, 1) if pt_in_z + out_z_count else None,
            "pt_csw_pct":   _cf(pt_csw / n * 100, 1) if n else None,
            "weights": {
                "pa": n_pa, "bip": len(bip), "swings": swings, "out_zone": out_z_count,
                "zoned": in_z + out_z_count, "zone_swings": zone_sw, "pitches": n,
                **{m: int(grp[col].notna().sum()) for m, col in _PHYSICAL_COLS.items() if col in grp},
                **{f"fb_{m}": int(fb[col].notna().sum()) for m, col in _PHYSICAL_COLS.items() if col in fb},
            },
        })
    return rows


def _batter_rows(conn, player_id, seasons, pitch_type=None):
    """One row per game for the Trends chart; `weights` works as in _pitcher_rows."""
    ph = ",".join("?" * len(seasons))
    extra = f" AND pitch_type = ?" if pitch_type else ""
    params = [player_id] + list(seasons) + ([pitch_type] if pitch_type else [])
    df = pd.read_sql(
        f"{_BATTER_SELECT} AND season IN ({ph}){extra} ORDER BY game_date, {GAME_NUMBER_SQL}, game_id",
        conn, params=params,
    )
    if df.empty:
        return []
    df = _add_flags(df)
    rows = []
    for (game_id, game_date, season), grp in df.groupby(
        ["game_id", "game_date", "season"], sort=False
    ):
        pa = grp[grp["events"].notna()]
        bip = grp[grp["bb_type"].notna()]  # balls in play: fouls have an exit velocity too
        ev = bip["launch_speed"].dropna()
        la = bip["launch_angle"].dropna()
        thrown = len(grp) - int(grp["description"].isin(AUTOMATIC_DESCRIPTIONS).sum())
        swings = int(grp["is_swing"].sum())
        whiffs = int(grp["is_whiff"].sum())
        in_zone = grp["zone"].isin(IN_ZONE_CODES)
        out_zone = grp["zone"].isin(OUT_ZONE_CODES)
        k = int(pa["events"].isin(STRIKEOUT_EVENTS).sum())
        bb = int(pa["events"].isin(WALK_EVENTS).sum())
        n_pa = len(pa)
        n_ev = len(ev)
        hard = int((ev >= 95).sum())
        ev_aligned = bip[bip["launch_speed"].notna() & bip["launch_angle"].notna()]
        barrel = int(compute_barrel(ev_aligned["launch_speed"], ev_aligned["launch_angle"]).sum())
        xwoba_vals = grp["estimated_woba_using_speedangle"].dropna()
        sweet_spot = int(la.between(8, 32).sum()) if len(la) else 0
        out_z_count = int(out_zone.sum())
        chase_sw = int((grp["is_swing"] & out_zone).sum())
        zone_sw = int((grp["is_swing"] & in_zone).sum())
        zone_con = int((grp["is_swing"] & in_zone & ~grp["is_whiff"]).sum())
        gb = int((bip["bb_type"] == "ground_ball").sum())
        rows.append({
            "game_id":        int(game_id),
            "game_date":      str(game_date),
            "season":         int(season),
            "n_pitches":      thrown,
            # Counting
            "k_count":  k,
            "bb_count": bb,
            "n_pa":     n_pa,
            "avg_ev":         _cf(ev.mean(), 1) if n_ev else None,
            "max_ev":         _cf(ev.max(), 1) if n_ev else None,
            "ev_90th":        _cf(ev.quantile(0.9), 1) if n_ev >= 5 else None,
            "avg_la":         _cf(la.mean(), 1) if len(la) else None,
            "sweet_spot_pct": _cf(sweet_spot / n_ev * 100, 1) if n_ev else None,
            "hard_hit_pct":   _cf(hard / len(bip) * 100, 1) if n_ev else None,  # of all batted balls, as on Savant
            "barrel_pct":     _cf(barrel / len(bip) * 100, 1) if n_ev else None,
            "xwoba":          _cf(xwoba_vals.mean(), 3) if len(xwoba_vals) else None,
            "whiff_pct":      _cf(whiffs / swings * 100, 1) if swings else None,
            "k_pct":          _cf(k / n_pa * 100, 1) if n_pa else None,
            "bb_pct":         _cf(bb / n_pa * 100, 1) if n_pa else None,
            "chase_pct":      _cf(chase_sw / out_z_count * 100, 1) if out_z_count else None,
            "zone_contact_pct": _cf(zone_con / zone_sw * 100, 1) if zone_sw else None,
            "swing_pct":      _cf(swings / thrown * 100, 1) if thrown else None,
            "gb_pct":         _cf(gb / len(bip) * 100, 1) if len(bip) else None,
            # Pitch Type category (same computation, separate keys; meaningful when pitch_type filter is active)
            "pt_whiff_pct":      _cf(whiffs / swings * 100, 1) if swings else None,
            "pt_chase_pct":      _cf(chase_sw / out_z_count * 100, 1) if out_z_count else None,
            "pt_avg_ev":         _cf(ev.mean(), 1) if n_ev else None,
            "pt_xwoba":          _cf(xwoba_vals.mean(), 3) if len(xwoba_vals) else None,
            "pt_hard_hit_pct":   _cf(hard / len(bip) * 100, 1) if n_ev else None,
            "pt_sweet_spot_pct": _cf(sweet_spot / n_ev * 100, 1) if n_ev else None,
            "weights": {
                "ev": n_ev, "la": len(la), "bip": len(bip), "xwoba": len(xwoba_vals), "pa": n_pa,
                "swings": swings, "out_zone": out_z_count, "zone_swings": zone_sw, "thrown": thrown,
            },
        })
    return rows


@router.get("/players/{player_id}/trends")
def get_player_trends(
    player_id: int,
    role: str = Query("pitcher", pattern=_ROLE),
    season: str = Query(str(CURRENT_SEASON), pattern=_SEASON),
    pitch_type: Optional[str] = Query(None),
    conn=Depends(get_conn),
):
    id_col = "pitcher_id" if role == "pitcher" else "batter_id"
    if season == "all":
        seasons = [
            r[0] for r in conn.execute(
                f"SELECT DISTINCT season FROM pitches WHERE {id_col} = ? ORDER BY season",
                (player_id,),
            ).fetchall()
        ]
    else:
        seasons = [_one_season(conn, season)]

    metrics = PITCHER_METRICS if role == "pitcher" else BATTER_METRICS
    if not seasons:
        return {"games": [], "metrics": metrics, "seasons": [], "pitch_types": []}

    # Distinct pitch types for this player/season(s)
    ph = ",".join("?" * len(seasons))
    pt_rows = conn.execute(
        f"SELECT DISTINCT pitch_type FROM pitches WHERE {id_col} = ? AND season IN ({ph})"
        " AND pitch_type IS NOT NULL ORDER BY pitch_type",
        [player_id] + seasons,
    ).fetchall()
    pitch_types = [r[0] for r in pt_rows if r[0]]

    if role == "pitcher":
        games = _pitcher_rows(conn, player_id, seasons, pitch_type=pitch_type)
    else:
        games = _batter_rows(conn, player_id, seasons, pitch_type=pitch_type)

    return {"games": games, "metrics": metrics, "seasons": seasons, "pitch_types": pitch_types}


_CHUNK_ROWS = 100_000


def _season_chunks(conn, sql, season):
    """A season's pitches in chunks, so a league-wide aggregate never holds the
    whole season (about 700k rows with text columns) in memory at once."""
    return pd.read_sql(sql, conn, params=[season], chunksize=_CHUNK_ROWS)


def _tally(totals, df):
    """Add one chunk's counts into totals. Every count is additive, so the sum
    over chunks equals the count over the whole season."""
    df = _add_flags(df)
    in_z = df["zone"].isin(IN_ZONE_CODES)
    out_z = df["zone"].isin(OUT_ZONE_CODES)
    pa = df[df["events"].notna()]
    bip = df[df["bb_type"].notna()]
    counts = {
        "n": len(df), "thrown": (~df["description"].isin(AUTOMATIC_DESCRIPTIONS)).sum(), "swings": df["is_swing"].sum(), "whiffs": df["is_whiff"].sum(),
        "n_pa": len(pa), "k": pa["events"].isin(STRIKEOUT_EVENTS).sum(), "bb": pa["events"].isin(WALK_EVENTS).sum(),
        "in_z": in_z.sum(), "out_z": out_z.sum(),
        "called_s": (df["description"] == "called_strike").sum(),
        "n_bip": len(bip), "gb": (bip["bb_type"] == "ground_ball").sum(),
        "chase_sw": (df["is_swing"] & out_z).sum(), "zone_sw": (df["is_swing"] & in_z).sum(),
        "zone_con": (df["is_swing"] & in_z & ~df["is_whiff"]).sum(),
    }
    for key, value in counts.items():
        totals[key] = totals.get(key, 0) + int(value)


@ttl_cache()
def _league_averages_cached(conn, role: str, season: int):
    snap = past_season_snapshot.get("league_avgs", season)
    if snap is not None and role in snap:
        return snap[role]
    return compute_league_averages(conn, role, season)


def compute_league_averages(conn, role: str, season: int):
    """The live full-season scan (also what the precompute tool writes out)."""
    t = {}
    if role == "pitcher":
        row = conn.execute("""
            SELECT AVG(release_speed), MAX(release_speed), AVG(release_spin_rate)
            FROM pitches WHERE season = ? AND release_speed IS NOT NULL
        """, (season,)).fetchone()
        fb_row = conn.execute("""
            SELECT AVG(release_speed), AVG(release_spin_rate)
            FROM pitches WHERE season = ? AND pitch_type IN ('FF','SI','FA')
            AND release_speed IS NOT NULL
        """, (season,)).fetchone()
        for chunk in _season_chunks(conn, "SELECT description, zone, events, bb_type FROM pitches WHERE season = ?", season):
            _tally(t, chunk)
        n, n_pa, swings, whiffs = t.get("n", 0), t.get("n_pa", 0), t.get("swings", 0), t.get("whiffs", 0)
        csw = t.get("called_s", 0) + whiffs
        return {
            "fb_avg_velo": _cf(fb_row[0], 1) if fb_row else None,
            "fb_avg_spin": _cf(fb_row[1], 0) if fb_row else None,
            "avg_velo":    _cf(row[0], 1) if row else None,
            "k_pct":       _cf(t.get("k", 0) / n_pa * 100, 1) if n_pa else None,
            "bb_pct":      _cf(t.get("bb", 0) / n_pa * 100, 1) if n_pa else None,
            "zone_pct":    _cf(t["in_z"] / (t["in_z"] + t["out_z"]) * 100, 1) if n else None,
            "csw_pct":     _cf(csw / t["thrown"] * 100, 1) if n else None,
            "whiff_pct":   _cf(whiffs / swings * 100, 1) if swings else None,
            "chase_pct":   _cf(t.get("chase_sw", 0) / t["out_z"] * 100, 1) if t.get("out_z") else None,
            "zone_contact_pct": _cf(t.get("zone_con", 0) / t["zone_sw"] * 100, 1) if t.get("zone_sw") else None,
            "gb_pct":      _cf(t.get("gb", 0) / t["n_bip"] * 100, 1) if t.get("n_bip") else None,
        }
    else:
        # EV / launch angle / xwOBA keep their float values (small) so the mean
        # and 90th percentile come out exactly as over the whole season.
        evs, las, xwobas = [], [], []
        for chunk in _season_chunks(
            conn,
            "SELECT launch_speed, launch_angle, description, zone, events, bb_type,"
            " estimated_woba_using_speedangle FROM pitches WHERE season = ?",
            season,
        ):
            _tally(t, chunk)
            in_play = chunk[chunk["bb_type"].notna()]
            evs.append(in_play["launch_speed"].dropna())
            las.append(in_play["launch_angle"].dropna())
            xwobas.append(chunk["estimated_woba_using_speedangle"].dropna())
        ev = pd.concat(evs, ignore_index=True)
        la = pd.concat(las, ignore_index=True)
        xwoba_vals = pd.concat(xwobas, ignore_index=True)
        hard = int((ev >= 95).sum())
        n, n_pa, swings, whiffs = t.get("n", 0), t.get("n_pa", 0), t.get("swings", 0), t.get("whiffs", 0)
        sweet_spot = int(la.between(8, 32).sum()) if len(la) else 0
        n_ev = len(ev)
        return {
            "avg_ev":         _cf(ev.mean(), 1) if n_ev else None,
            "ev_90th":        _cf(ev.quantile(0.9), 1) if n_ev >= 5 else None,
            "avg_la":         _cf(la.mean(), 1) if len(la) else None,
            "sweet_spot_pct": _cf(sweet_spot / n_ev * 100, 1) if n_ev else None,
            "hard_hit_pct":   _cf(hard / t["n_bip"] * 100, 1) if n_ev else None,
            "xwoba":          _cf(xwoba_vals.mean(), 3) if len(xwoba_vals) else None,
            "whiff_pct":      _cf(whiffs / swings * 100, 1) if swings else None,
            "k_pct":          _cf(t.get("k", 0) / n_pa * 100, 1) if n_pa else None,
            "bb_pct":         _cf(t.get("bb", 0) / n_pa * 100, 1) if n_pa else None,
            "chase_pct":      _cf(t.get("chase_sw", 0) / t["out_z"] * 100, 1) if t.get("out_z") else None,
            "zone_contact_pct": _cf(t.get("zone_con", 0) / t["zone_sw"] * 100, 1) if t.get("zone_sw") else None,
            "swing_pct":      _cf(swings / t["thrown"] * 100, 1) if n else None,
            "gb_pct":         _cf(t.get("gb", 0) / t["n_bip"] * 100, 1) if t.get("n_bip") else None,
        }


@router.get("/trends/league-averages")
def get_league_averages(
    role: str = Query("pitcher", pattern=_ROLE),
    season: str = Query(str(CURRENT_SEASON), pattern=_SEASON),
    conn=Depends(get_conn),
):
    s = CURRENT_SEASON if season == "all" else _one_season(conn, season)
    return _league_averages_cached(conn, role, s)
