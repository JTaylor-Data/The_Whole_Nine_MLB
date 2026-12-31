"""Trains and tests Deception+ (v2b). Run by hand from the project folder; nothing on the site calls it.

    python training/deception_plus.py                  every season, 2021-2026 (about a minute)
    python training/deception_plus.py --seasons 2024 2025

One row per pitcher-season with 300+ usable pitches: his average release side (arm-side positive), release height,
extension and arm angle. A small LightGBM regression predicts his average run value per pitch (delta_run_exp) from
those four numbers, so a lower prediction is a better delivery. Pitchers are split into five folds by
pitcher_id % 5 and each is scored only by models that never saw him. The five folds are fitted three times with
different seeds (15 models) and the three predictions averaged. The result is pulled toward the average by
n / (n + 300) and set to 100 = average that season, 10 = one standard deviation.

Writes to training/output/deception_plus/ only: the 15 models, meta.json, pitcher_scores.csv and validation.json.
The live files in models/ and diagnostics/ are not touched.

How it is tested (validation.json), all on the held-out scores: correlation with xFIP and ERA in the same season
and with xFIP the next season, year-to-year stability, how closely the three repeats agree, and what the score adds
to last season's xFIP when predicting the next one. The bar set before the model was built was a next-season xFIP
correlation of -0.20 or stronger; it is missed by a wide margin, so the score is limited evidence, not a
forecast. The added R-squared is fitted and measured on the same pitchers and therefore cannot be below zero; on
its own it shows nothing.

The features and settings are fixed. They came from a comparison of model forms and feature sets (per-pitch
models, body size, delivery variability, season), which is not repeated here; the archive's extra checks
(split-half reliability, overlap with the other models) are left out too.

Rerun in full on 2021-2026 (December 2026). The inputs and scoring reproduce the live ones: the live models in
models/, applied to the rows built here, give the stored predictions. The refit models are not the live files: the
live ones were trained on 3,363 pitcher-seasons and the database now holds 3,429. Scores from the refit correlate
0.96 with the live ones and differ by 2.2 points on average (16 at most).
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from analytics.location_features import to_plus_scale  # noqa: E402
from api.db import DB_PATH  # noqa: E402

OUT = ROOT / "training" / "output" / "deception_plus"
SEASONS = list(range(2021, 2027))  # arm angle is not reliably recorded before 2021
FEATURES = ["release_pos_x_as", "release_pos_z", "release_extension", "arm_angle"]
MIN_PITCHES = 300
SHRINKAGE = 300
FOLDS = 5
SEEDS = [42, 142, 242]
PARAMS = dict(objective="regression", num_leaves=4, min_child_samples=100, n_estimators=200, learning_rate=0.05,
              subsample=0.8, colsample_bytree=0.8, verbose=-1, n_jobs=-1)


def load(conn, seasons):
    """Pitcher-season averages over pitches that have every input."""
    return pd.read_sql(f"""
        SELECT pitcher_id, CAST(season AS TEXT) AS season, COUNT(*) AS n_pitches,
               AVG(CASE WHEN p_throws = 'R' THEN -release_pos_x ELSE release_pos_x END) AS release_pos_x_as,
               AVG(release_pos_z) AS release_pos_z, AVG(release_extension) AS release_extension,
               AVG(arm_angle) AS arm_angle, AVG(delta_run_exp) AS delta_run_exp
        FROM pitches
        WHERE season IN ({','.join('?' * len(seasons))}) AND pitch_type NOT IN ('PO', 'UN', 'EP')
          AND release_pos_x IS NOT NULL AND release_pos_z IS NOT NULL AND release_extension IS NOT NULL
          AND arm_angle IS NOT NULL AND delta_run_exp IS NOT NULL
        GROUP BY pitcher_id, season HAVING COUNT(*) >= ?
        ORDER BY pitcher_id, season
    """, conn, params=(*seasons, MIN_PITCHES))


def cross_fit(df):
    """Held-out predictions, one column per repeat. Saves every fold model."""
    fold_of = df["pitcher_id"] % FOLDS
    predictions = pd.DataFrame(index=df.index)
    for rep, seed in enumerate(SEEDS):
        column = np.zeros(len(df))
        for fold in range(FOLDS):
            held = (fold_of == fold).to_numpy()
            model = lgb.LGBMRegressor(**PARAMS, seed=seed)
            model.fit(df.loc[~held, FEATURES], df.loc[~held, "delta_run_exp"])
            column[held] = model.predict(df.loc[held, FEATURES])
            model.booster_.save_model(str(OUT / f"deception_plus_v2b_fold{fold}_rep{rep}.txt"))
        predictions[rep] = column
    return predictions


def pitcher_scores(df, predictions):
    out = df[["pitcher_id", "season", "n_pitches"]].copy()
    out["raw_pred"] = predictions.mean(axis=1)
    weight = out["n_pitches"] / (out["n_pitches"] + SHRINKAGE)
    grand_mean = out["raw_pred"].mean()
    out["shrunk_pred"] = weight * out["raw_pred"] + (1 - weight) * grand_mean
    by_season = out.groupby("season")["shrunk_pred"]
    out["deception_plus"] = to_plus_scale(out["shrunk_pred"], by_season.transform("mean"), by_season.transform("std"))
    return out, float(grand_mean)


def correlation(x, y, draws=1000):
    """Pearson r with a bootstrap 95% interval (one row per pitcher-season)."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    rng = np.random.default_rng(42)
    picks = (rng.integers(0, len(x), len(x)) for _ in range(draws))
    lo, hi = np.percentile([np.corrcoef(x[p], y[p])[0, 1] for p in picks], [2.5, 97.5])
    return {"r": round(float(np.corrcoef(x, y)[0, 1]), 4), "ci95": [round(float(lo), 4), round(float(hi), 4)],
            "n": len(x)}


def r_squared(columns, y):
    X = np.column_stack([np.ones(len(y)), *columns])
    residual = y - X @ np.linalg.lstsq(X, y, rcond=None)[0]
    return 1 - residual.var() / y.var()


def validate(conn, scores, predictions):
    stored = pd.read_sql("SELECT player_id AS pitcher_id, CAST(season AS TEXT) AS season, xfip, era "
                         "FROM player_advanced_stats", conn)
    merged = scores.merge(stored, on=["pitcher_id", "season"])
    same = {}
    for outcome in ["xfip", "era"]:
        sub = merged.dropna(subset=[outcome])
        same[outcome] = correlation(sub["deception_plus"], sub[outcome])

    seasons = sorted(scores["season"].unique())
    next_season, stability, added = {}, {}, {}
    xfip = stored.dropna(subset=["xfip"]).drop(columns="era")
    for now, then in zip(seasons, seasons[1:]):
        if int(then) != int(now) + 1:
            continue
        label = f"{now}-{then}"
        current = scores[scores["season"] == now][["pitcher_id", "deception_plus"]]
        following = scores[scores["season"] == then][["pitcher_id", "deception_plus"]]
        both = current.merge(following, on="pitcher_id", suffixes=("", "_next"))
        if len(both) >= 20:
            stability[label] = correlation(both["deception_plus"], both["deception_plus_next"])
        xfip_now = xfip[xfip["season"] == now][["pitcher_id", "xfip"]]
        xfip_then = xfip[xfip["season"] == then][["pitcher_id", "xfip"]]
        next_xfip = current.merge(xfip_then, on="pitcher_id")
        if len(next_xfip) >= 20:
            next_season[label] = correlation(next_xfip["deception_plus"], next_xfip["xfip"])
        m = next_xfip.merge(xfip_now, on="pitcher_id", suffixes=("_next", ""))
        if len(m) >= 20:
            y = m["xfip_next"].to_numpy(float)
            added[label] = round(float(r_squared([m["xfip"], m["deception_plus"]], y) - r_squared([m["xfip"]], y)), 5)

    repeats = predictions.corr().to_numpy()[np.triu_indices(len(SEEDS), 1)]
    mean = lambda values: round(float(np.mean(values)), 4) if values else None  # noqa: E731
    report = {
        "same_season": same,
        "next_season_xfip": next_season,
        "next_season_xfip_mean_r": mean([v["r"] for v in next_season.values()]),
        "year_to_year": stability,
        "year_to_year_mean_r": mean([v["r"] for v in stability.values()]),
        "lowest_repeat_correlation": round(float(repeats.min()), 4),
        "added_r2_over_last_xfip": added,
    }
    pair_rs = [v["r"] for v in stability.values()]
    next_r = report["next_season_xfip_mean_r"]
    report["gates"] = {
        "same_season_xfip_and_era_negative": bool(same["xfip"]["r"] < 0 and same["era"]["r"] < 0),
        "year_to_year_at_least_0.30_no_pair_below_0.25": bool(
            pair_rs and np.mean(pair_rs) >= 0.30 and min(pair_rs) >= 0.25),
        "repeats_correlate_at_least_0.98": bool(repeats.min() >= 0.98),
        "evidence_bar_next_season_xfip_at_most_-0.20": bool(next_r is not None and next_r <= -0.20),
    }
    return report


def main(seasons):
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    OUT.mkdir(parents=True, exist_ok=True)
    df = load(conn, seasons)
    print(f"{len(df)} pitcher-seasons with {MIN_PITCHES}+ pitches", flush=True)
    predictions = cross_fit(df)
    scores, grand_mean = pitcher_scores(df, predictions)
    scores.to_csv(OUT / "pitcher_scores.csv", index=False)
    (OUT / "meta.json").write_text(json.dumps({
        "features": FEATURES, "seasons": seasons, "seeds": SEEDS, "folds": FOLDS, "shrinkage": SHRINKAGE,
        "grand_mean": grand_mean}, indent=2))
    report = validate(conn, scores, predictions)
    conn.close()
    (OUT / "validation.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({k: report[k] for k in ["same_season", "next_season_xfip_mean_r", "year_to_year_mean_r",
                                             "lowest_repeat_correlation", "gates"]}, indent=2))
    print(f"grand mean {grand_mean!r}; written to {OUT}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--seasons", type=int, nargs="+", default=SEASONS)
    main(parser.parse_args().seasons)
