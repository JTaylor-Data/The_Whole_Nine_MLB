"""Trains and tests Stuff+. Run by hand from the project folder; nothing on the site calls it.

    python training/stuff_plus.py build      one feature file per season in training/cache/ (from DB_PATH)
    python training/stuff_plus.py validate   test it on pitchers and seasons it has not seen
    python training/stuff_plus.py fit v5     train on every season and write models/stuff_plus_v5_*

The features come from analytics/stuff_features.py, the same code that scores pitches for the site. The target is
the run value of each pitch (delta_run_exp), so a lower prediction is a better pitch.
"""
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from analytics import stuff_features as sf  # noqa: E402
from analytics import stuff_model as sm  # noqa: E402
from analytics.score_parquet_cache import pitcher_batches  # noqa: E402
from api.db import DB_PATH  # noqa: E402
from config.qualifiers import regular_season_filter  # noqa: E402

CACHE = ROOT / "training" / "cache"
SEASONS = [2016, 2017, 2018, 2019, 2021, 2022, 2023, 2024, 2025, 2026]  # 2020 was 60 games
META = json.loads((sm.MODELS_DIR / sm._MODEL_FILES[sm.STUFF_ACTIVE_VERSION][1]).read_text())  # the live model's settings
CALIBRATIONS = {"vaa_coefs": META["vaa_coefs"], "spin_calibration": META["spin_calibration"], "haa_coefs": None}
HAA_INPUTS = ["haa", "px", "rx"]  # the angle, and what it is compared with: plate and release side (arm-side positive)
CORES = 6


def connect():
    return sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)


def build(seasons=SEASONS):
    CACHE.mkdir(exist_ok=True)
    conn = connect()
    for season in seasons:
        parts = []
        for ids in pitcher_batches(conn, season):
            raw = pd.read_sql(f"""SELECT {', '.join(sf.RAW_QUERY_COLUMNS)} FROM pitches
                WHERE season = ? AND pitcher_id IN ({','.join('?' * len(ids))})
                  AND delta_run_exp IS NOT NULL {regular_season_filter()}""", conn, params=(season, *ids))
            pre = sf.add_movement_columns(sf.merge_pitch_type(raw))
            f = sf.engineer_features(raw, CALIBRATIONS, sf.build_fb_reference_table(pre))
            sign = sf._arm_side_sign(f["p_throws"])
            f["haa"], f["px"], f["rx"] = sf.compute_haa(f), f["plate_x"] * sign, f["release_pos_x"] * sign
            f = f[["pitcher_id"] + sf.ALL_FEATURES + HAA_INPUTS + ["delta_run_exp"]]
            parts.append(f.astype({c: "float32" for c in f.select_dtypes("float64").columns}))
        out = pd.concat(parts, ignore_index=True)
        out.astype({c: str for c in sf.CATEGORICAL_FEATURES}).to_parquet(CACHE / f"stuff_{season}.parquet", index=False)
        print(season, f"{len(out):,} pitches", flush=True)


def load(seasons, pitchers=None):
    df = pd.concat([pd.read_parquet(CACHE / f"stuff_{s}.parquet") for s in seasons], ignore_index=True)
    return df if pitchers is None else df[df["pitcher_id"].isin(pitchers)].reset_index(drop=True)


def haa_design(d):
    return np.column_stack([np.ones(len(d)), d["px"], d["px"] ** 2, d["rx"], d["release_speed"]])


def fit_haa_coefs(df, min_pitches=5000):
    """What approach angle to expect from where the pitch started, where it crossed and how hard it was, by type."""
    df = df.dropna(subset=HAA_INPUTS)
    fit = lambda d: np.linalg.lstsq(haa_design(d), d["haa"].to_numpy(float), rcond=None)[0].tolist()  # noqa: E731
    coefs = {t: fit(d) for t, d in df.groupby("pitch_type") if len(d) >= min_pitches}
    return {"pooled": fit(df), **coefs}


def add_haa_residual(df, coefs):
    out = np.full(len(df), np.nan, dtype="float32")
    for t, at in df.groupby("pitch_type").indices.items():
        d = df.iloc[at]
        out[at] = d["haa"].to_numpy(float) - haa_design(d) @ np.array(coefs.get(t, coefs["pooled"]))
    df["haa_residual"] = out
    return df


def matrix(df, features, levels):
    X = df[features].copy()
    for c in set(features) & set(levels):
        X[c] = pd.Categorical(X[c], categories=levels[c])
    return X


def levels_of(df, features):
    return {c: sorted(df[c].unique()) for c in sf.CATEGORICAL_FEATURES if c in features}


def train(df, features, trees, learning_rate):
    levels = levels_of(df, features)
    params = {k: v for k, v in META["lgbm_params"].items() if k not in ("n_estimators", "learning_rate")}
    model = lgb.LGBMRegressor(**params, n_estimators=trees, learning_rate=learning_rate, n_jobs=CORES, verbose=-1)
    return model.fit(matrix(df, features, levels), df["delta_run_exp"]), levels


def pitcher_scores(df, pred, min_pitches=100):
    """Stuff+ per pitcher and season, through the same shrinkage and scale as the site."""
    out = []
    for season, d in df.assign(pred=pred).groupby("season"):
        t = sm._score_table(d)
        t = t[(t["pitch_type"] == "ALL") & (t["n_pitches"] >= min_pitches)]
        out.append(t[["pitcher_id", "n_pitches", "stuff_plus"]].set_axis(["pitcher_id", "n", "score"], axis=1)
                   .assign(season=int(season)))
    return pd.concat(out)


def results_table(conn):
    """Each pitcher-season's xFIP and K-BB%, with the season after's xFIP beside it."""
    d = pd.read_sql("""SELECT player_id AS pitcher_id, season, xfip, k_pct_pitching - bb_pct_pitching AS k_bb
                       FROM player_advanced_stats WHERE xfip IS NOT NULL""", conn)
    following = d.assign(season=d["season"] - 1).rename(columns={"xfip": "next_xfip"})
    return d.merge(following[["pitcher_id", "season", "next_xfip"]], on=["pitcher_id", "season"], how="left")


def validate(trees=400, learning_rate=0.12):
    """Trains without a season (or without some pitchers), scores what was left out, and prints how the score lines
    up with xFIP that season and the next, beside K-BB% and xFIP themselves. An unseen season is an unknown category
    to the model, exactly as a new season is on the site. Fewer, larger steps than the live model, to finish in
    about an hour."""
    results = results_table(connect())
    ids = np.random.default_rng(42).permutation(np.unique(np.concatenate(
        [pd.read_parquet(CACHE / f"stuff_{s}.parquet", columns=["pitcher_id"])["pitcher_id"].unique() for s in SEASONS])))
    held_out = ids[:len(ids) // 5]
    tests = [("pitchers left out", SEASONS, ids[len(ids) // 5:], SEASONS, held_out)]
    tests += [(f"season {y} left out", [s for s in SEASONS if s < y], None, [y], None) for y in (2023, 2024, 2025)]
    features = sf.ALL_FEATURES + ["haa_residual"]
    for name, train_on, train_ids, test_on, test_ids in tests:
        df = load(train_on, train_ids)
        coefs = fit_haa_coefs(df)
        model, levels = train(add_haa_residual(df, coefs), features, trees, learning_rate)
        df = add_haa_residual(load(test_on, test_ids), coefs)
        scored = pitcher_scores(df, model.predict(matrix(df, features, levels))).merge(results, on=["pitcher_id", "season"])
        for target, label in (("xfip", "same-season xFIP"), ("next_xfip", "next-season xFIP")):
            d = scored.dropna(subset=[target, "k_bb"])
            others = ["k_bb"] + (["xfip"] if target == "next_xfip" else [])
            print(f"{name:<22} {label}: Stuff+ {d['score'].corr(d[target]):+.3f}  "
                  + "  ".join(f"{o} {d[o].corr(d[target]):+.3f}" for o in others) + f"  (n={len(d)})", flush=True)
        if len(test_on) > 1:
            years = scored[["pitcher_id", "season", "score"]]
            pairs = years.merge(years.assign(season=years["season"] - 1), on=["pitcher_id", "season"])
            print(f"{name:<22} score, year to year: {pairs['score_x'].corr(pairs['score_y']):.3f}  (n={len(pairs)})", flush=True)


def fit(version):
    """Trains on every season with the live model's settings and writes models/stuff_plus_<version>_lgbm*."""
    df = load(SEASONS)
    coefs = fit_haa_coefs(df)
    features = META["all_features"]
    p = META["lgbm_params"]
    model, levels = train(add_haa_residual(df, coefs), features, p["n_estimators"], p["learning_rate"])
    path = ROOT / "models" / f"stuff_plus_{version}_lgbm.txt"
    model.booster_.save_model(str(path))
    meta = {k: META[k] for k in ("numeric_features", "categorical_features", "all_features", "lgbm_params", "vaa_coefs",
                                 "spin_calibration", "seeds")}
    meta |= {"category_levels": levels, "haa_coefs": coefs, "seasons_trained_on": SEASONS, "n_training_rows": len(df),
             "trained_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"),
             "model_hash_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    path.with_name(f"{path.stem}_meta.json").write_text(json.dumps(meta, indent=2))
    print(f"{path.name}: {len(df):,} pitches")


if __name__ == "__main__":
    {"build": build, "validate": validate, "fit": fit}[sys.argv[1]](*sys.argv[2:])
