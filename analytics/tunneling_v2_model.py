"""
Tunneling+ v2 - runtime scoring. Five-classifier decomposed-event architecture
applied to lag-context features (28 total: 6 lag slots × 4 features + 4 current
pitch categoricals):
  xSwing%, xCS%, xWhiff%, xFoul%, BIP×EV → fixed run-value table → per-pitch xRV
  → pitcher-season aggregation → plus-scale.

Replaces tunneling_v3_model.py as the live scorer for /api/tunneling/v3/* routes.
The v3 sign-flip (ERA r = −0.218, xFIP r = −0.348) is resolved in v2.

See docs/methodology/archive/13_of_42_tunneling_v2_methodology_final.html.
"""
import json
import time
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from analytics.location_features import to_plus_scale as _to_plus_scale
from analytics.score_parquet_cache import pitcher_batches, try_load_parquet
from analytics.tunneling_features import (
    build_commit_point_table, lag_feature_columns, load_pitches, sequential_lag_features, MAX_LAG,
)

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
META_PATH = MODELS_DIR / "tunneling_plus_v2_meta.json"
RV_PATH = MODELS_DIR / "tunneling_plus_v2_run_values.json"
COMMIT_TIME_S = 0.200  # the model was trained with the hitter deciding 200 ms before the plate
MIN_SEASON_PITCHES = 100
GAMES_PER_BATCH = 300
_TTL = 7 * 24 * 3600  # cleared explicitly by the weekly rescore; was 600
_cache = {}

LAG_COLS = lag_feature_columns()
NUMERIC_LAG_COLS = [c for c in LAG_COLS if not c.endswith("_pitch_type")]
CATEGORICAL_LAG_COLS = [c for c in LAG_COLS if c.endswith("_pitch_type")]
CURRENT_CATEGORICAL = ["pitch_type", "p_throws", "stand", "season"]
ALL_CATEGORICAL = CATEGORICAL_LAG_COLS + CURRENT_CATEGORICAL
ALL_FEATURES = NUMERIC_LAG_COLS + ALL_CATEGORICAL


def _meta():
    if "meta" not in _cache:
        _cache["meta"] = json.loads(META_PATH.read_text())
    return _cache["meta"]


def _rv():
    if "rv" not in _cache:
        d = json.loads(RV_PATH.read_text())
        _cache["rv"] = d["rv_table"]
        _cache["bip_classes"] = d["bip_classes"]
    return _cache["rv"], _cache["bip_classes"]


def _models():
    if "m" not in _cache:
        _cache["m"] = {
            n: lgb.Booster(model_file=str(MODELS_DIR / f"tunneling_plus_v2_{n}.txt"))
            for n in ("xswing", "xcs", "xwhiff", "xfoul", "bip")
        }
    return _cache["m"]


def _prepare_features(df, commit_table):
    feat = sequential_lag_features(df, commit_table, max_lag=MAX_LAG)
    for col in ALL_CATEGORICAL:
        # LightGBM matches categories to the ones it was trained on by name.
        feat[col] = feat[col].astype(str).where(feat[col].notna()).astype("category")
    return feat


def _season_reference(conn, season):
    """(commit point table, ids of the pitchers with enough pitches), read a batch of pitchers at a time."""
    tables, qualifying = [], set()
    for ids in pitcher_batches(conn, season):
        df = load_pitches(conn, season, pitcher_ids=ids)
        counts = df.groupby("pitcher_id").size()
        qualifying |= set(counts[counts >= MIN_SEASON_PITCHES].index)
        tables.append(build_commit_point_table(df, COMMIT_TIME_S))
    return (pd.concat(tables, ignore_index=True) if tables else None), qualifying


def _combine_xrv(df, models, rv, bip_classes, hbp_rate):
    meta = _meta()
    X = df[meta["feat_cols"]]
    m = models
    p_sw = m["xswing"].predict(X)
    p_cs = m["xcs"].predict(X)
    p_wh = m["xwhiff"].predict(X)
    p_fo = m["xfoul"].predict(X)
    p_bip = m["bip"].predict(X)  # [n, n_classes]

    bip_rvs = np.array([rv.get(c, 0.0) for c in bip_classes])
    xrv_bip = p_bip @ bip_rvs
    xrv_contact = p_fo * rv["foul"] + (1.0 - p_fo) * xrv_bip
    xrv_swing = p_wh * rv["whiff"] + (1.0 - p_wh) * xrv_contact

    p_ball = np.clip(1.0 - p_cs - hbp_rate, 0.0, 1.0)
    xrv_no_swing = (p_cs * rv["called_strike"]
                    + hbp_rate * rv["hbp"]
                    + p_ball * rv["ball"])

    return p_sw * xrv_swing + (1.0 - p_sw) * xrv_no_swing


def _raw_predictions(conn, season):
    key = f"raw_{season}"
    entry = _cache.get(key)
    if entry is not None and (time.monotonic() - entry[1]) < _TTL:
        return entry[0]

    # Try the pre-scored parquet before falling back to live scoring below
    # - see analytics/score_parquet_cache.py's docstring.
    parquet_df = try_load_parquet(f"tunneling_plus_v3_{season}.parquet")
    if parquet_df is not None:
        _cache[key] = (parquet_df, time.monotonic())
        return parquet_df

    commit_table, qualifying = _season_reference(conn, season)
    rv, bip_classes = _rv()
    hbp_rate = _meta().get("hbp_rate_no_swing", 0.0051)
    parts = []
    # Whole games, not pitchers: a reliever can finish an at-bat, and each pitch is compared with the ones
    # before it in the same at-bat.
    games = [r[0] for r in conn.execute("SELECT DISTINCT game_id FROM pitches WHERE season = ? ORDER BY game_id", (season,))]
    for i in range(0, len(games), GAMES_PER_BATCH):
        df = load_pitches(conn, season, game_ids=games[i:i + GAMES_PER_BATCH])
        df = df[df["pitcher_id"].isin(qualifying)]
        if df.empty:
            continue
        feat = _prepare_features(df, commit_table)
        if feat.empty:
            continue
        parts.append(feat[["pitcher_id"]].assign(xrv=_combine_xrv(feat, _models(), rv, bip_classes, hbp_rate)))
    out = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["pitcher_id", "xrv"])
    _cache[key] = (out, time.monotonic())
    return out


def raw_predictions_if_cached(season):
    """Return cached raw predictions if available and fresh, else None. Non-blocking.
    Mirrors the same helper in tunneling_v3_model.py used by career.py."""
    key = f"raw_{season}"
    entry = _cache.get(key)
    if entry is not None and (time.monotonic() - entry[1]) < _TTL:
        return entry[0]
    return None


def clear_cache():
    _cache.clear()


def pitcher_score(conn, season, pitcher_id, league_raw=None):
    if league_raw is None:
        league_raw = _raw_predictions(conn, season)
    if league_raw.empty or league_raw["xrv"].std() == 0:
        return None
    row = league_raw[league_raw["pitcher_id"] == pitcher_id]
    if row.empty:
        return None
    mean, std = league_raw["xrv"].mean(), league_raw["xrv"].std()
    return float(_to_plus_scale(row["xrv"].mean(), mean, std))


def pitcher_breakdown(conn, season, pitcher_id, league_raw):
    """Per-pitcher Tunneling+ v2 score (decomposed-classifier architecture;
    no per-feature breakdown is computed here)."""
    if league_raw.empty or league_raw["xrv"].std() == 0:
        return None
    g = league_raw.groupby("pitcher_id").agg(
        mean_xrv=("xrv", "mean"), n_pitches=("xrv", "size")
    ).reset_index()
    row = g[g["pitcher_id"] == pitcher_id]
    if row.empty:
        return None
    mean, std = g["mean_xrv"].mean(), g["mean_xrv"].std()
    if std == 0:
        return None
    score = float(_to_plus_scale(row["mean_xrv"].iloc[0], mean, std))
    return dict(
        n_pitches=int(row["n_pitches"].iloc[0]),
        score=score,
        lag_slot_contributions=[],
        model_version="v2",
    )
