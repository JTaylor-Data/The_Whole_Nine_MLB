"""
/api/stuff-model/* - the model's version details, the top/bottom Stuff+ leaderboards, and per-pitcher
breakdowns by pitch type, for the Stuff+ page (`stuff-model.html`). v4 is live since 2026-10-02; how it was
built and checked is in `docs/methodology/04_stuff_plus_v4_methodology.html`.
Rollback: set analytics.stuff_model.STUFF_ACTIVE_VERSION = "v3".
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query


from analytics.stuff_model import (
    STUFF_ACTIVE_VERSION, _MODEL_FILES,
    _raw_predictions, compute_stuff_plus, compute_stuff_plus_if_cached,
)
from analytics.player_page import add_season_teams, pitcher_pitch_table

from api.cache import ttl_cache
from config.model_policy import CURRENT_SEASON
from api.db import get_conn
from config.qualifiers import STUFF_MIN_PITCHES_LEADERBOARD

router = APIRouter(prefix="/api/stuff-model")

_MODELS_DIR = Path(__file__).resolve().parent.parent.parent / "models"

# Use canonical threshold from config/qualifiers.py (STUFF_MIN_PITCHES_LEADERBOARD = 200)
LEADERBOARD_MIN_PITCHES = STUFF_MIN_PITCHES_LEADERBOARD
LEADERBOARD_MIN_PITCHES_PER_TYPE = 100  # spec_lock_addendum: leaderboard_min_pitches_per_type


@router.get("/meta")
def get_model_meta():
    """Model version, hash, training seasons, scored seasons, features, status.
    Shows 'Stuff+ v4 (hash <first 8>)' for the current live model."""
    _, meta_file = _MODEL_FILES[STUFF_ACTIVE_VERSION]
    meta = json.loads((_MODELS_DIR / meta_file).read_text())
    model_hash = meta.get("model_hash_sha256", "unknown")
    return {
        "active_version": STUFF_ACTIVE_VERSION,
        "model_hash_sha256": model_hash,
        "model_hash_short": model_hash[:8],
        "display_name": f"Stuff+ {STUFF_ACTIVE_VERSION} (hash {model_hash[:8]})",
        "trained_at": meta.get("trained_at"),
        "seasons_trained_on": meta.get("seasons_trained_on", []),
        "scored_seasons": list(range(2016, CURRENT_SEASON + 1)),
        "features": meta.get("all_features", []),
        "n_training_rows": meta.get("n_training_rows"),
        "candidate_changes_applied": meta.get("candidate_changes_applied"),
        "status": "provisional",
        "status_label": "v4 — validation in progress",
        "rollback_instruction": "Set analytics.stuff_model.STUFF_ACTIVE_VERSION = 'v3' and restart.",
    }


@ttl_cache()
def _pitcher_breakdown_cached(conn, season, pitcher_id):
    """Per-pitch-type Stuff+ breakdown for one pitcher/season (usage, velo,
    IVB, HB, grade) - cached so repeated player-page loads don't recompute
    it each time. Reuses the same pitcher_pitch_table the player page's own
    pitch table is built from (see analytics/player_page.py), joined to
    this season's Stuff+ table, so these numbers always agree with what the
    player page shows."""
    stuff = compute_stuff_plus(conn, season)
    if stuff.empty:
        return None
    table = pitcher_pitch_table(conn, season, pitcher_id, None, stuff)
    if table.empty:
        return {}
    table = table[table["stuff_plus"].notna()]
    return {
        pt: {
            "n_pitches": int(row["n_pitches"]),
            "stuff_plus": float(row["stuff_plus"]),
            "velo": float(row["velo"]) if pd.notna(row["velo"]) else None,
            "ivb": float(row["ivb"]) if pd.notna(row["ivb"]) else None,
            "hb": float(row["hb"]) if pd.notna(row["hb"]) else None,
        }
        for pt, row in table.iterrows()
    }


@ttl_cache()
def _stuff_leaderboard_overall(conn, season, n=15):
    """Top/bottom N pitchers by usage-weighted overall Stuff+ for a season."""
    table = compute_stuff_plus(conn, season)
    if table.empty:
        return {"top": [], "bottom": [], "season": season, "pitch_type": None}

    g = table.reset_index()
    overall = g.groupby("pitcher_id").apply(
        lambda d: pd.Series({
            "stuff_plus": float(np.average(d["stuff_plus"], weights=d["n_pitches"])),
            "n_pitches": int(d["n_pitches"].sum()),
        }),
        include_groups=False,
    ).reset_index()
    overall = overall[overall["n_pitches"] >= LEADERBOARD_MIN_PITCHES]
    if overall.empty:
        return {"top": [], "bottom": [], "season": season, "pitch_type": None}

    ids = overall["pitcher_id"].astype(int).tolist()
    placeholders = ",".join("?" * len(ids))
    names = pd.read_sql(f"""
        SELECT player_id, name FROM players WHERE player_id IN ({placeholders})
    """, conn, params=ids)
    overall = overall.merge(names, left_on="pitcher_id", right_on="player_id", how="left")

    season_2020_asterisk = int(season) == 2020

    def _rows(df, rank_ascending):
        df = df.sort_values("stuff_plus", ascending=rank_ascending).head(n).reset_index(drop=True)
        rows = []
        for i, r in enumerate(df.itertuples()):
            row = dict(
                rank=i + 1,
                pitcher_id=int(r.pitcher_id),
                name=getattr(r, "name", None),
                stuff_plus=round(float(r.stuff_plus), 1),
                n_pitches=int(r.n_pitches),
            )
            if season_2020_asterisk:
                row["season_asterisk"] = True
                row["season_note"] = "2020 was a 60-game season and was not part of the model's training data; treat with caution."
            rows.append(row)
        return rows

    top, bottom = _rows(overall, rank_ascending=False), _rows(overall, rank_ascending=True)
    add_season_teams(conn, season, top + bottom)
    return {
        "top": top,
        "bottom": bottom,
        "season": season,
        "pitch_type": None,
        "min_pitches": LEADERBOARD_MIN_PITCHES,
    }


@ttl_cache()
def _stuff_leaderboard_by_type(conn, season, pitch_type, n=15):
    """Top/bottom N pitchers by per-type Stuff+ for a specific pitch type."""
    table = compute_stuff_plus(conn, season)
    if table.empty:
        return {"top": [], "bottom": [], "season": season, "pitch_type": pitch_type}

    g = table.reset_index()
    g = g[g["pitch_type"] == pitch_type]
    g = g[g["n_pitches"] >= LEADERBOARD_MIN_PITCHES_PER_TYPE]
    if g.empty:
        return {"top": [], "bottom": [], "season": season, "pitch_type": pitch_type}

    ids = g["pitcher_id"].astype(int).tolist()
    placeholders = ",".join("?" * len(ids))
    names = pd.read_sql(f"""
        SELECT player_id, name FROM players WHERE player_id IN ({placeholders})
    """, conn, params=ids)
    g = g.merge(names, left_on="pitcher_id", right_on="player_id", how="left")

    season_2020_asterisk = int(season) == 2020

    def _rows(df, rank_ascending):
        df = df.sort_values("stuff_plus", ascending=rank_ascending).head(n).reset_index(drop=True)
        rows = []
        for i, r in enumerate(df.itertuples()):
            row = dict(
                rank=i + 1,
                pitcher_id=int(r.pitcher_id),
                name=getattr(r, "name", None),
                pitch_type=pitch_type,
                stuff_plus=round(float(r.stuff_plus), 1),
                n_pitches=int(r.n_pitches),
            )
            if season_2020_asterisk:
                row["season_asterisk"] = True
                row["season_note"] = "2020 was a 60-game season and was not part of the model's training data; treat with caution."
            rows.append(row)
        return rows

    top, bottom = _rows(g, rank_ascending=False), _rows(g, rank_ascending=True)
    add_season_teams(conn, season, top + bottom)
    return {
        "top": top,
        "bottom": bottom,
        "season": season,
        "pitch_type": pitch_type,
        "min_pitches": LEADERBOARD_MIN_PITCHES_PER_TYPE,
    }


@router.get("/leaderboard")
def get_stuff_leaderboard(
    season: int = Query(default=CURRENT_SEASON, ge=2016, le=CURRENT_SEASON, description="Season (2016 through the current season)"),
    pitch_type: str = Query(default=None, description="Pitch type filter (e.g. FF, SL, CU); omit for overall"),
    n: int = Query(default=15, ge=1, le=50, description="Number of entries per side"),
    direction: str = Query(default="both", description="top, bottom, or both"),
    conn=Depends(get_conn),
):
    """Top/bottom Stuff+ leaderboard. Overall (usage-weighted) or per pitch type.
    Seasons from 2016 on. 2020 entries carry asterisk note.
    Overall: >= 200 pitches. Per-type: >= 100 pitches of that type."""
    if pitch_type:
        result = _stuff_leaderboard_by_type(conn, season, pitch_type.upper(), n)
    else:
        result = _stuff_leaderboard_overall(conn, season, n)
    if direction == "top":
        result = {k: v for k, v in result.items() if k != "bottom"}
    elif direction == "bottom":
        result = {k: v for k, v in result.items() if k != "top"}
    return result


@ttl_cache()
def _stuff_pitch_types_cached(conn, season):
    """Qualifying pitch types for a season (>= leaderboard_min_pitches_per_type)."""
    table = compute_stuff_plus(conn, season)
    if table.empty:
        return []
    g = table.reset_index()
    counts = g.groupby("pitch_type")["n_pitches"].sum().reset_index()
    counts = counts[counts["n_pitches"] >= LEADERBOARD_MIN_PITCHES_PER_TYPE]
    counts = counts.sort_values("n_pitches", ascending=False)
    return [
        {"pitch_type": str(r.pitch_type), "n_qualifying_pitchers": int(
            len(g[(g["pitch_type"] == r.pitch_type) & (g["n_pitches"] >= LEADERBOARD_MIN_PITCHES_PER_TYPE)])
        ), "total_pitches": int(r.n_pitches)}
        for r in counts.itertuples()
    ]


@router.get("/pitch-types")
def get_pitch_types(
    season: int = Query(default=CURRENT_SEASON, ge=2016, le=CURRENT_SEASON),
    conn=Depends(get_conn),
):
    """Pitch types that have qualifying pitchers (>= 100 pitches of that type) in the season."""
    return {"season": season, "pitch_types": _stuff_pitch_types_cached(conn, season)}


@ttl_cache()
def _stuff_pitcher_career_cached(conn, pitcher_id):
    """Career seasons for one pitcher: all years with >= 1 pitch, with qualified flag."""
    rows = []
    for season in range(2016, CURRENT_SEASON + 1):
        try:
            # Use cached-only path first; fall back to full compute only for
            # seasons already cached from leaderboard/other calls. Computing
            # every season cold is expensive; new seasons load on demand.
            table = compute_stuff_plus_if_cached(season)
            if table is None:
                table = compute_stuff_plus(conn, season)
            if table.empty:
                continue
            g = table.reset_index()
            sub = g[g["pitcher_id"] == pitcher_id]
            if sub.empty:
                continue
            n_total = int(sub["n_pitches"].sum())
            stuff_overall = float(np.average(sub["stuff_plus"], weights=sub["n_pitches"]))
            qualified = n_total >= LEADERBOARD_MIN_PITCHES
            row = {
                "season": season,
                "stuff_plus": round(stuff_overall, 1),
                "n_pitches": n_total,
                "qualified": qualified,
            }
            if season == 2020:
                row["season_asterisk"] = True
                row["season_note"] = "2020 was a 60-game season; not part of training data."
            rows.append(row)
        except Exception:
            continue
    return rows


@router.get("/pitcher/{pitcher_id}/career")
def get_pitcher_career(pitcher_id: int, conn=Depends(get_conn)):
    """All scored seasons for one pitcher: overall Stuff+, pitches, qualified flag.
    Used for the career history table and season selector in the pitcher lookup panel."""
    career = _stuff_pitcher_career_cached(conn, pitcher_id)
    if not career:
        raise HTTPException(404, f"No scored seasons found for pitcher {pitcher_id}")
    return {"pitcher_id": pitcher_id, "seasons": career}


@router.get("/pitcher/{pitcher_id}/summary")
def get_pitcher_summary(pitcher_id: int, season: int, conn=Depends(get_conn)):
    """Overall Stuff+ summary for one pitcher/season: score, percentile, qualified status."""
    table = compute_stuff_plus(conn, season)
    if table.empty:
        raise HTTPException(404, f"No data for season {season}")
    g = table.reset_index()
    sub = g[g["pitcher_id"] == pitcher_id]
    if sub.empty:
        raise HTTPException(404, f"No pitches for pitcher {pitcher_id} in {season}")
    n_total = int(sub["n_pitches"].sum())
    stuff_overall = float(np.average(sub["stuff_plus"], weights=sub["n_pitches"]))
    qualified = n_total >= LEADERBOARD_MIN_PITCHES

    # Percentile among qualified pitchers that season
    all_pitchers = (
        g.groupby("pitcher_id")
         .apply(lambda d: pd.Series({
             "stuff_plus": float(np.average(d["stuff_plus"], weights=d["n_pitches"])),
             "n_pitches": int(d["n_pitches"].sum()),
         }), include_groups=False)
         .reset_index()
    )
    qualified_pool = all_pitchers[all_pitchers["n_pitches"] >= LEADERBOARD_MIN_PITCHES]
    if len(qualified_pool) > 0 and qualified:
        pct_rank = float((qualified_pool["stuff_plus"] < stuff_overall).sum()) / len(qualified_pool) * 100
    else:
        pct_rank = None

    result = {
        "pitcher_id": pitcher_id,
        "season": season,
        "stuff_plus": round(stuff_overall, 1),
        "n_pitches": n_total,
        "qualified": qualified,
        "min_pitches": LEADERBOARD_MIN_PITCHES,
        "percentile": round(pct_rank, 1) if pct_rank is not None else None,
        "n_qualified_in_pool": int(len(qualified_pool)),
    }
    if not qualified:
        result["qualification_note"] = (
            f"Below minimum ({LEADERBOARD_MIN_PITCHES} pitches required; "
            f"this pitcher threw {n_total} in {season})."
        )
    if season == 2020:
        result["season_asterisk"] = True
        result["season_note"] = "2020 was a 60-game season; not part of training data."
    return result


@router.get("/pitcher/{pitcher_id}")
def get_pitcher_breakdown(pitcher_id: int, season: int, conn=Depends(get_conn)):
    """Per-pitch-type breakdown for one pitcher/season: usage, velo, IVB,
    HB, and Stuff+ grade for each pitch type they threw."""
    breakdown = _pitcher_breakdown_cached(conn, season, pitcher_id)
    if breakdown is None:
        raise HTTPException(404, f"No scored pitches for season {season}")
    if not breakdown:
        raise HTTPException(404, f"No pitches found for pitcher {pitcher_id} in {season}")
    return breakdown
