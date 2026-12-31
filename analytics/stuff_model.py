"""
Stuff+ - runtime scoring. Loads the model trained offline (v5 is live: v4, written up in
`docs/methodology/04_stuff_plus_v4_methodology.html`, with the horizontal angle corrected) and scores pitch data through it. This file has NO
fitting logic of its own. `stuff_features.py` is the feature pipeline training and scoring share, which
guarantees scoring computes features identically to how they were computed at training time.

The website itself rarely scores: it reads a small table of each pitcher's scores made from the saved
per-pitch predictions (see `score_parquet_cache.py`; `tools/maintenance/rescore_models.py` writes both) and only
falls back to the model when a season has no saved file.

## Public API (unchanged since v1 - the rest of the codebase doesn't need
to change at all when the underlying model is promoted)
- `compute_stuff_plus(conn, season)` - DataFrame indexed by
  (pitcher_id, pitch_type): n_pitches, stuff_plus.
- `compute_stuff_plus_by_stand(conn, season)` - same, plus split by `stand`.
- `overall_stuff_plus(stuff_plus_table, pitcher_id)` - usage-weighted
  average across a pitcher's arsenal. Pure aggregation, doesn't touch the
  model at all.
- `pitcher_overall(conn, season)` - that average and the pitch count, for every pitcher.

## What changed in v3, and why
v3 removes 4 features that overlapped with Deception+ (`release_extension`,
`release_pos_x_as`, `release_pos_z`, `arm_angle`) and adds fastball
velo/movement SEPARATION features (a pitch vs. that pitcher-season's own
primary reference fastball) plus `axis_differential` (an empirically-
calibrated seam-shifted-wake proxy). v4 kept all of that and added
`haa_residual`; v5 is v4 trained again after the horizontal angle was corrected.

Standardization is still done WITHIN each requested season (mean/std of
that season's own predictions), matching the original "100 = average
pitcher, that season" convention - a model trained on pooled seasons
doesn't change what "100" means on the page.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from analytics.location_features import to_plus_scale
from analytics.score_parquet_cache import pitcher_batches, season_table
from analytics.stuff_features import (
    RAW_QUERY_COLUMNS, add_movement_columns, build_fb_reference_table,
    engineer_features, merge_pitch_type,
)
from config.qualifiers import regular_season_filter

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"

# ---------------------------------------------------------------------------
# Version switch — change this one constant to roll back to v3.
# Rollback: set STUFF_ACTIVE_VERSION = "v3"
# ---------------------------------------------------------------------------
STUFF_ACTIVE_VERSION = "v5"  # rollback: set to "v3" (v4 needs the old angle, so go back to it with git)

_MODEL_FILES = {
    "v3": ("stuff_plus_v3_lgbm.txt", "stuff_plus_v3_lgbm_meta.json"),
    "v5": ("stuff_plus_v5_lgbm.txt", "stuff_plus_v5_lgbm_meta.json"),
}

_model = None
_meta = None
_loaded_version = None  # track which version is currently loaded


def _load():
    """Lazy-loaded module-level singletons - the booster and its metadata
    are read from disk once per process, not once per request."""
    global _model, _meta, _loaded_version
    if _model is None or _loaded_version != STUFF_ACTIVE_VERSION:
        import lightgbm as lgb  # here, not at the top: it takes about 60 MB, and the site only reads saved scores
        model_file, meta_file = _MODEL_FILES[STUFF_ACTIVE_VERSION]
        _model = lgb.Booster(model_file=str(MODELS_DIR / model_file))
        _meta = json.loads((MODELS_DIR / meta_file).read_text())
        _loaded_version = STUFF_ACTIVE_VERSION
    return _model, _meta


def _prepare_features(raw_df):
    """Runs the shared feature pipeline, then locks each categorical
    column to the EXACT category set/order seen at training time. This
    matters because LightGBM encodes pandas categoricals as integer codes
    based on `.cat.categories` order - if scoring built its own category
    list from just this season's data, a code could point to a different
    pitch type than it did during training. A value not seen in training
    (e.g. a brand-new pitch type after the model was last trained) becomes
    NaN, which LightGBM's native categorical handling treats as its own
    "missing" branch rather than crashing.

    Unlike v2, this also needs a fastball-reference table (Part A of the
    v3 feature pipeline) - built fresh from `raw_df` itself, the same way
    the training data was built: whichever pitcher-
    seasons are present in `raw_df` get their own primary_fb_type computed
    from THEIR OWN pitches in this exact query, not reused from training
    time. This is the correct behavior, not an approximation - a
    pitcher's primary fastball for a given season is a fact about that
    season's own pitches, and `_score_season` always queries a full
    season at once, so every pitcher-season here has its complete data to
    classify from."""
    _, meta = _load()
    # vaa_coefs may be a plain list (legacy pooled) or a dict
    # {"pooled": [...], pitch_type: [...], ...} (per-type, added in v3.1).
    # add_vaa_residual in stuff_features.py handles both shapes.
    raw_vaa = meta["vaa_coefs"]
    if isinstance(raw_vaa, dict):
        vaa_coefs = raw_vaa  # already the per-type dict; keep as-is
    else:
        vaa_coefs = np.array(raw_vaa)  # legacy: convert to numpy array
    calibrations = {
        "vaa_coefs": vaa_coefs,
        "spin_calibration": meta["spin_calibration"],
        # haa_coefs present in v5 meta; absent in v3 meta (engineer_features
        # skips HAA computation when the key is missing or None).
        "haa_coefs": meta.get("haa_coefs"),
    }
    pre = merge_pitch_type(raw_df)
    pre = add_movement_columns(pre)
    fb_ref = build_fb_reference_table(pre)
    feat = engineer_features(raw_df, calibrations, fb_ref)
    for col, levels in meta["category_levels"].items():
        feat[col] = pd.Categorical(feat[col].astype(str), categories=levels)
    return feat


def _score_season(conn, season):
    """Full-season per-pitch DataFrame: pitcher_id, pitch_type, stand, and the model's raw predicted
    delta_run_exp (`pred`, lower = better pitch from the batting team's perspective)."""
    model, meta = _load()
    parts = []
    # Every feature is built from one pitcher's own pitches, so scoring in batches changes nothing.
    for ids in pitcher_batches(conn, season):
        df = pd.read_sql(f"""
            SELECT {', '.join(RAW_QUERY_COLUMNS)} FROM pitches
            WHERE season = ? AND pitcher_id IN ({','.join('?' * len(ids))})
              AND delta_run_exp IS NOT NULL {regular_season_filter()}
        """, conn, params=(season, *ids))
        if df.empty:
            continue
        feat = _prepare_features(df)
        if feat.empty:  # 2015 has no usable release data
            continue
        parts.append(feat[["pitcher_id", "pitch_type", "stand"]].assign(pred=model.predict(feat[meta["all_features"]])))
    return (pd.concat(parts, ignore_index=True) if parts
            else pd.DataFrame(columns=["pitcher_id", "pitch_type", "stand", "pred"]))


DEFAULT_SHRINKAGE_K = 1.5  # fallback for pitch types too rare to estimate their own (see below)


def _shrinkage_params(raw):
    """
    Empirical-Bayes shrinkage parameters, estimated fresh from this
    season's own predictions (never hardcoded - a pitch type's natural
    pitch-to-pitch variability isn't a fixed constant).

    ## Why this is needed
    A pitcher's raw mean predicted value for a pitch type is itself noisy
    when the sample is small - not from contact-outcome luck (that's
    already gone; `pred` is the model's prediction, not the actual
    outcome), but because no pitcher throws a pitch with EXACTLY the same
    velo/movement/release every single time. A 1-2 pitch sample of a rare
    show-me pitch can land on an unrepresentative extreme purely from that
    natural variation - which is exactly what showed up in practice (a
    single-pitch "UN" sample scoring an extreme outlier). Shrinking a
    pitcher's small-sample mean toward the pitch type's league mean, by an
    amount that shrinks less as the sample grows, fixes this without
    touching well-sampled pitch types at all.

    ## The method
    Classic method-of-moments variance decomposition, per pitch type:
    the observed variance of pitchers' mean predictions = true
    between-pitcher variance + sampling noise variance / n. Solving for
    the true variance gives a reliability constant K (in units of
    "pitches") - the pitch count at which a pitcher's own sample and the
    league mean are weighted 50/50. Reliability at sample size n is then
    n / (n + K).

    Measured on 2025 data, K came out tiny (0.4-2.8 pitches) for every
    well-populated pitch type - meaning this metric stabilizes almost
    immediately once a pitcher has more than a handful of pitches, which
    matches an independent split-half reliability check (correlation
    0.98+ even at n=20). The pitch types where this matters in practice
    are the rare ones (a handful of pitchers leaguewide throw a screwball
    or eephus at all) - too few pitchers to even estimate their own K, so
    those fall back to the median K across pitch types that COULD be
    estimated (a reasonable default given how consistent the estimated
    values are with each other).

    Returns (k_by_type: dict, fallback_k: float, type_means: Series).
    """
    k_by_type = {}
    for pitch_type, group in raw.groupby("pitch_type", observed=True):
        by_pitcher = group.groupby("pitcher_id")["pred"].agg(["mean", "var", "count"])
        by_pitcher = by_pitcher[by_pitcher["count"] >= 2].dropna()
        if len(by_pitcher) < 10:
            continue  # not enough pitchers to trust a type-specific estimate
        noise_var = np.average(by_pitcher["var"], weights=by_pitcher["count"])
        weighted_mean = np.average(by_pitcher["mean"], weights=by_pitcher["count"])
        observed_var = np.average((by_pitcher["mean"] - weighted_mean) ** 2, weights=by_pitcher["count"])
        true_var = observed_var - noise_var / by_pitcher["count"].mean()
        if true_var > 0:
            k_by_type[pitch_type] = noise_var / true_var

    fallback_k = float(np.median(list(k_by_type.values()))) if k_by_type else DEFAULT_SHRINKAGE_K
    type_means = raw.groupby("pitch_type", observed=True)["pred"].mean()
    return k_by_type, fallback_k, type_means


def _shrunk_group_means(raw, group_cols, k_by_type, fallback_k, type_means):
    """Groups `raw` by `group_cols` (always including pitch_type) and
    shrinks each group's mean prediction toward its PITCH TYPE's league
    mean (not the grand mean across all types - a slider and a sinker
    have different baseline run values, so shrinking a rare slider sample
    toward the overall league average would bias it toward whatever pitch
    type happens to be most common). Returns group_cols + n_pitches +
    shrunk_mean (still in raw delta_run_exp units - _to_stuff_plus below
    converts to the display scale)."""
    g = raw.groupby(group_cols, observed=True)["pred"].agg(mean="mean", n_pitches="count").reset_index()
    pitch_type_str = g["pitch_type"].astype(str)
    g["type_mean"] = pitch_type_str.map(type_means.to_dict())
    g["k"] = pitch_type_str.map(k_by_type).fillna(fallback_k)
    reliability = g["n_pitches"] / (g["n_pitches"] + g["k"])
    g["shrunk_mean"] = g["type_mean"] + reliability * (g["mean"] - g["type_mean"])
    return g.drop(columns=["mean", "type_mean", "k"])


def _score_table(raw):
    """A season's small table from its per-pitch predictions: pitcher_id, pitch_type, stand, n_pitches,
    stuff_plus. Rows with stand "ALL" blend both batter sides; pitch_type "ALL" is the pitcher's whole arsenal.

    Small samples are shrunk toward the pitch type's league mean (see `_shrinkage_params`) before converting to
    the Stuff+ scale. The constants are estimated from the ALL-stand pool (splitting by stand first would leave
    too little data per pitch type to estimate K reliably) but applied to each stand split's own, smaller sample.
    Scores are normalized league-wide (all pitch types pooled) so that cross-type differences in average value
    remain visible in the output."""
    columns = ["pitcher_id", "pitch_type", "stand", "n_pitches", "stuff_plus"]
    raw = raw.astype({"pred": "float64"})
    if raw.empty or raw["pred"].std() == 0:
        return pd.DataFrame(columns=columns)
    k_by_type, fallback_k, type_means = _shrinkage_params(raw)
    norm_mean, norm_std = float(raw["pred"].mean()), float(raw["pred"].std())

    def scored(group_cols):
        g = _shrunk_group_means(raw, group_cols, k_by_type, fallback_k, type_means)
        g["stuff_plus"] = to_plus_scale(g["shrunk_mean"], norm_mean, norm_std)
        return g.astype({c: str for c in group_cols if c != "pitcher_id"})

    by_type = scored(["pitcher_id", "pitch_type"]).assign(stand="ALL")
    by_stand = scored(["pitcher_id", "pitch_type", "stand"])
    overall = pd.DataFrame(
        [(pid, "ALL", "ALL", d["n_pitches"].sum(), np.average(d["stuff_plus"], weights=d["n_pitches"]))
         for pid, d in by_type.groupby("pitcher_id")], columns=columns)
    return pd.concat([by_type[columns], by_stand[columns], overall], ignore_index=True)


def _season_rows(conn, season):
    return season_table(f"stuff_plus_{STUFF_ACTIVE_VERSION}", season, _score_table,
                        None if conn is None else lambda: _score_season(conn, season))


def compute_stuff_plus(conn, season):
    """DataFrame indexed by (pitcher_id, pitch_type) with columns:
    n_pitches, stuff_plus - blended across both batter sides."""
    t = _season_rows(conn, season)
    t = t[(t["stand"] == "ALL") & (t["pitch_type"] != "ALL")]
    return t.set_index(["pitcher_id", "pitch_type"])[["n_pitches", "stuff_plus"]]


def compute_stuff_plus_by_stand(conn, season):
    """Same as compute_stuff_plus but also split by batter handedness -
    DataFrame indexed by (pitcher_id, pitch_type, stand)."""
    t = _season_rows(conn, season)
    t = t[t["stand"] != "ALL"]
    return t.set_index(["pitcher_id", "pitch_type", "stand"])[["n_pitches", "stuff_plus"]]


def pitcher_overall(conn, season):
    """One row per pitcher_id: n_pitches and stuff_plus over his whole arsenal. With conn=None it never scores
    a season: the result is then None when there is no saved file."""
    t = _season_rows(conn, season)
    if t is None:
        return None
    return t[t["pitch_type"] == "ALL"].set_index("pitcher_id")[["n_pitches", "stuff_plus"]]


def overall_stuff_plus(stuff_plus_table, pitcher_id):
    """Usage-weighted average Stuff+ across every pitch type this pitcher
    throws, from the table returned by compute_stuff_plus."""
    if pitcher_id not in stuff_plus_table.index.get_level_values("pitcher_id"):
        return np.nan
    rows = stuff_plus_table.xs(pitcher_id, level="pitcher_id")
    return np.average(rows["stuff_plus"], weights=rows["n_pitches"])
