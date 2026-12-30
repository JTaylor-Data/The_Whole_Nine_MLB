"""Trains and tests Location+ (v3). Run by hand from the project folder; nothing on the site calls it.

    python training/location_plus.py                        every season, 2015-2026
    python training/location_plus.py --seasons 2024 2025    a quick run on part of the data

Five LightGBM classifiers give each pitch's chance of a swing, a called strike, a whiff, a foul and each kind of
ball in play (batted-ball type by exit-velocity band) from where it crossed the plate, the count, the pitch type,
the batter's side and the season. A table of what each outcome is worth in each count turns those chances into an
expected run value (lower is better for the pitcher). A pitcher's season score is the average over his pitches,
set to 100 = average qualified pitcher and 10 = one standard deviation (300 pitches to qualify, 111 in 2020).
2020 is left out of training and scored as the average of 2019 and 2021.

Scoring uses the same code as the site (analytics/location_v3_model.py).

Writes to training/output/location_plus/ only: count_rv_table.json, the five models, meta.json, pitcher_scores.csv
and validation.json. The live files in models/ and diagnostics/ are not touched.

How it is tested (validation.json): correlation of the score with walk rate, strikeout rate, ERA and xFIP in the
same season and with walk rate and xFIP the next season, what it adds to last season's walk rate when predicting
the next one, year-to-year stability, and split-half reliability. The models have seen the seasons they are
scored on, so these are in-sample figures.

The features and settings are fixed. They were chosen before this fit by an ablation on held-out pitchers, which
is not repeated here (nor is the comparison with the retired v2). The year-to-year (0.659) and split-half
(0.8145) figures in docs/methodology/05_models_reference.md come from that selection stage, on a variant that
subtracted a league baseline and on the v2 models; this script reports both for the live method.

What was rerun (December 2026): scoring with the live models and run-value table through this script gives the
stored 2025 scores (checked on a sample of pitchers, to 1e-9). Training and testing were run on 2024-2025 only; a
full 2015-2026 fit was not rerun, so this is not shown to reproduce the live model files.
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

from analytics.location_features import ALL_FEATURES, CATEGORICAL_FEATURES, to_plus_scale  # noqa: E402
from analytics.location_v3_model import (  # noqa: E402
    MIN_PITCHES, MIN_PITCHES_2020, _build_rv_arrays, _combine_xrv, _prep,
)
from analytics.stuff_features import exclude_junk_pitch_types, merge_pitch_type  # noqa: E402
from api.db import DB_PATH  # noqa: E402

OUT = ROOT / "training" / "output" / "location_plus"
SEASONS = list(range(2015, 2027))
UNTRAINED = 2020  # 60 games

SWINGS_MISSED = {"swinging_strike", "swinging_strike_blocked", "foul_tip", "bunt_foul_tip", "missed_bunt",
                 "swinging_pitchout"}
FOULS = {"foul", "foul_bunt", "foul_pitchout"}
IN_PLAY = {"hit_into_play", "hit_into_play_no_out", "hit_into_play_score"}
SWINGS = SWINGS_MISSED | FOULS | IN_PLAY
CALLED_STRIKES = {"called_strike", "automatic_strike"}
BALLS = {"ball", "blocked_ball", "pitchout", "automatic_ball", "intent_ball", "pitchout_hit_into_play",
         "pitchout_hit_into_play_score"}
EV_BINS = [0, 90, 95, 100, 105, 999]
EV_LABELS = ["ev_lt90", "ev_90_95", "ev_95_100", "ev_100_105", "ev_105plus"]
MIN_CELL = 200  # pitches a count needs to get its own run value

BINARY_PARAMS = dict(objective="binary", n_estimators=400, learning_rate=0.05, num_leaves=31,
                     min_child_samples=200, subsample=0.8, subsample_freq=1, colsample_bytree=0.8,
                     reg_lambda=1.0, metric="binary_logloss", random_state=42, verbose=-1)
BIP_PARAMS = {**BINARY_PARAMS, "objective": "multiclass", "min_child_samples": 100, "metric": "multi_logloss"}


def query(conn, columns, where, seasons):
    sql = f"SELECT {columns} FROM pitches WHERE season IN ({','.join('?' * len(seasons))}) AND {where}"
    return pd.concat(pd.read_sql(sql, conn, params=seasons, chunksize=200_000), ignore_index=True)


def bip_class(df):
    ev = pd.cut(df["launch_speed"].astype(float), bins=EV_BINS, labels=EV_LABELS, right=False).astype(str)
    return df["bb_type"] + "__" + ev


def run_value_table(conn, seasons):
    """Average delta_run_exp of each outcome in each count; a rare count uses that outcome's overall average."""
    df = query(conn, "description, balls, strikes, delta_run_exp, bb_type, launch_speed",
               "delta_run_exp IS NOT NULL", seasons)
    desc = df["description"].fillna("")
    table = {}

    def add(name, rows):
        overall = float(rows["delta_run_exp"].mean())
        table[f"{name}__all"] = overall
        cells = rows.groupby(["balls", "strikes"])["delta_run_exp"].agg(["mean", "count"])
        for (b, s), cell in cells.iterrows():
            table[f"{name}__{b}_{s}"] = float(cell["mean"]) if cell["count"] >= MIN_CELL else overall

    for event, descriptions in [("whiff", SWINGS_MISSED), ("foul", FOULS), ("called_strike", CALLED_STRIKES),
                                ("ball", BALLS), ("hbp", {"hit_by_pitch"})]:
        add(event, df[desc.isin(descriptions)])
    in_play = df[desc.isin(IN_PLAY) & df["launch_speed"].notna() & df["bb_type"].notna()]
    in_play = in_play.assign(cls=bip_class(in_play))
    for cls, rows in in_play.groupby("cls"):
        add(f"bip__{cls}", rows)
    hbp_rate = float((desc[~desc.isin(SWINGS)] == "hit_by_pitch").mean())
    return {"rv_count": table, "bip_classes": sorted(in_play["cls"].unique()), "hbp_rate_no_swing": hbp_rate,
            "min_cell": MIN_CELL}


def load_pitches(conn, seasons):
    """Every pitch with a location. Season stays a number here; _prep() makes it a model category."""
    df = query(conn, "pitcher_id, plate_x, plate_z, balls, strikes, pitch_type, stand, season, description",
               "plate_x IS NOT NULL AND plate_z IS NOT NULL", seasons)
    df = exclude_junk_pitch_types(merge_pitch_type(df))
    return df.dropna(subset=["plate_x", "plate_z", "balls", "strikes", "pitch_type", "stand"])


def fit(params, X, y):
    """The last 5% of rows (at least 500) decide when to stop adding trees."""
    held = max(500, int(0.05 * len(X)))
    model = lgb.LGBMClassifier(**params)
    model.fit(X.iloc[:-held], y.iloc[:-held], eval_set=[(X.iloc[-held:], y.iloc[-held:])],
              categorical_feature=CATEGORICAL_FEATURES, callbacks=[lgb.early_stopping(30, verbose=False)])
    print(f"  {len(X):,} pitches, {model.best_iteration_} trees", flush=True)
    return model.booster_


def train(conn, pitches, seasons):
    """The five models and the categories they were trained on."""
    df = pitches[pitches["season"] != UNTRAINED].copy()
    df["season"] = df["season"].astype(str)
    levels = {c: sorted(df[c].dropna().astype(str).unique()) for c in CATEGORICAL_FEATURES}
    for c in CATEGORICAL_FEATURES:
        df[c] = pd.Categorical(df[c].astype(str), categories=levels[c])
    desc = df["description"].fillna("")
    swing, whiff = desc.isin(SWINGS), desc.isin(SWINGS_MISSED)

    models = {}
    for name, rows, label in [
        ("xswing", df.index, swing),
        ("xcs", df.index[~swing], desc.isin(CALLED_STRIKES)),
        ("xwhiff", df.index[swing], whiff),
        ("xfoul", df.index[swing & ~whiff], desc.isin(FOULS)),
    ]:
        print(name, flush=True)
        models[name] = fit(BINARY_PARAMS, df.loc[rows, ALL_FEATURES], label.loc[rows].astype(np.int8))

    balls_in_play = query(
        conn, "season, pitch_type, stand, plate_x, plate_z, balls, strikes, bb_type, launch_speed",
        "bb_type IS NOT NULL AND launch_speed IS NOT NULL", [s for s in seasons if s != UNTRAINED])
    balls_in_play = exclude_junk_pitch_types(merge_pitch_type(balls_in_play))
    for c in CATEGORICAL_FEATURES:
        balls_in_play[c] = pd.Categorical(balls_in_play[c].astype(str), categories=levels[c])
    classes = pd.Categorical(bip_class(balls_in_play))
    print("bip", flush=True)
    models["bip"] = fit({**BIP_PARAMS, "num_class": len(classes.categories)}, balls_in_play[ALL_FEATURES],
                        pd.Series(classes.codes, index=balls_in_play.index))
    return models, levels, list(classes.categories)


def score_pitches(pitches, models, levels, classes, table):
    """Expected run value of every pitch."""
    rv_arrays, rv_hbp, bip_rv = _build_rv_arrays(table["rv_count"], classes)
    out = []
    for season, df in pitches.groupby("season"):
        score_as = [2019, 2021] if season == UNTRAINED else [season]
        xrv = 0
        for s in score_as:
            ready = _prep(df.assign(season=s), levels, ALL_FEATURES, CATEGORICAL_FEATURES)
            xrv += _combine_xrv(ready, models, table["rv_count"], rv_arrays, rv_hbp, classes, bip_rv,
                                table["hbp_rate_no_swing"], ALL_FEATURES)
        out.append(df[["pitcher_id", "season"]].assign(xrv=(xrv / len(score_as)).astype(np.float32)))
        print(f"scored {season}: {len(df):,} pitches", flush=True)
    return pd.concat(out, ignore_index=True)


def pitcher_scores(per_pitch):
    """Location+ for every qualified pitcher-season."""
    out = []
    for season, df in per_pitch.groupby("season"):
        g = df.groupby("pitcher_id")["xrv"].agg(mean_xrv="mean", n="size").reset_index()
        q = g[g["n"] >= (MIN_PITCHES_2020 if season == 2020 else MIN_PITCHES)].copy()
        q["score"] = to_plus_scale(q["mean_xrv"], q["mean_xrv"].mean(), q["mean_xrv"].std())
        out.append(q.assign(season=season))
    return pd.concat(out, ignore_index=True)


def outcomes(conn):
    """Walk and strikeout rate (50+ plate appearances) from the pitch data, with stored ERA and xFIP."""
    pa = pd.read_sql("""SELECT pitcher_id, season, events FROM pitches
        WHERE events IS NOT NULL AND events NOT IN ('truncated_pa', 'game_advisory')
          AND season BETWEEN 2015 AND 2026""", conn)
    pa["bb"] = pa["events"].isin(["walk", "intent_walk"])
    pa["so"] = pa["events"].isin(["strikeout", "strikeout_double_play"])
    rates = pa.groupby(["pitcher_id", "season"]).agg(pa=("events", "size"), bb_rate=("bb", "mean"),
                                                     k_rate=("so", "mean")).reset_index()
    stored = pd.read_sql("""SELECT player_id AS pitcher_id, season, era, xfip FROM player_advanced_stats
        WHERE primary_position IS NULL OR primary_position IN ('SP', 'RP', 'P')""", conn)
    return rates[rates["pa"] >= 50].merge(stored, on=["pitcher_id", "season"], how="left")


def correlation(x, y, draws=1000):
    """Pearson r with a bootstrap 95% interval."""
    both = np.column_stack([x, y]).astype(float)
    both = both[np.isfinite(both).all(axis=1)]
    rng = np.random.default_rng(42)
    boot = [np.corrcoef(both[rng.integers(0, len(both), len(both))].T)[0, 1] for _ in range(draws)]
    lo, hi = np.percentile(boot, [2.5, 97.5])
    return {"r": round(float(np.corrcoef(both.T)[0, 1]), 4), "ci95": [round(float(lo), 4), round(float(hi), 4)],
            "n": len(both)}


def r_squared(columns, y):
    X = np.column_stack([np.ones(len(y)), *columns])
    residual = y - X @ np.linalg.lstsq(X, y, rcond=None)[0]
    return 1 - residual.var() / y.var()


def next_season(scores, results):
    """For each pair of seasons (none touching 2020): does this season's score tell next season's walks and xFIP?"""
    records = []
    for s in sorted(scores["season"].unique()):
        if UNTRAINED in (s, s + 1):
            continue
        now = scores[scores["season"] == s][["pitcher_id", "score"]]
        this_year = results[results["season"] == s][["pitcher_id", "bb_rate"]]
        following = results[results["season"] == s + 1][["pitcher_id", "bb_rate", "xfip"]]
        corr = now.merge(following, on="pitcher_id").dropna()
        walks = now.merge(this_year, on="pitcher_id").merge(
            following[["pitcher_id", "bb_rate"]], on="pitcher_id", suffixes=("", "_next")).dropna()
        if len(corr) < 20:
            continue
        y = walks["bb_rate_next"].to_numpy(float)
        records.append({
            "seasons": f"{s}-{s + 1}",
            "bb_rate": correlation(corr["score"], corr["bb_rate"]),
            "xfip": correlation(corr["score"], corr["xfip"]),
            "added_r2_over_last_bb_rate": round(float(
                r_squared([walks["score"], walks["bb_rate"]], y) - r_squared([walks["bb_rate"]], y)), 5),
        })
    return records


def year_to_year(scores):
    pairs, first, second = [], [], []
    for s in sorted(scores["season"].unique()):
        if UNTRAINED in (s, s + 1):
            continue
        m = scores[scores["season"] == s].merge(scores[scores["season"] == s + 1], on="pitcher_id")
        if len(m) < 10:
            continue
        pairs.append({"seasons": f"{s}-{s + 1}", "r": round(float(m["score_x"].corr(m["score_y"])), 4), "n": len(m)})
        first += list(m["score_x"])
        second += list(m["score_y"])
    pooled = round(float(np.corrcoef(first, second)[0, 1]), 4) if first else None
    return {"pairs": pairs, "pooled": pooled}


def split_half(per_pitch):
    """Correlation between a pitcher's odd and even pitches, with the Spearman-Brown correction."""
    keys = ["pitcher_id", "season"]
    order = per_pitch.groupby(keys)
    half = order.cumcount() % 2
    size = order["xrv"].transform("size")
    out = {}
    for threshold in [100, 150, 200, 300, 400, 500, 600, 800, 1000, 1500, 2000]:
        keep = size >= threshold
        halves = per_pitch[keep].groupby(keys + [half[keep]])["xrv"].mean().unstack()
        if len(halves) < 10:
            continue
        r = float(halves[0].corr(halves[1]))
        out[threshold] = {"r": round(r, 4), "spearman_brown": round(2 * r / (1 + r), 4), "n": len(halves)}
    return out


def validate(conn, scores, per_pitch):
    results = outcomes(conn)
    merged = scores.merge(results, on=["pitcher_id", "season"])
    same = {o: correlation(merged["score"], merged[o]) for o in ["bb_rate", "k_rate", "era", "xfip"]}
    stability = year_to_year(scores)
    return {
        "same_season": same,
        "next_season": next_season(scores, results),
        "year_to_year": stability,
        "split_half": split_half(per_pitch),
        # What the model had to pass before going live.
        "gates": {
            "era_and_xfip_negative_and_bb_at_most_-0.20": bool(
                same["era"]["r"] < 0 and same["xfip"]["r"] < 0 and same["bb_rate"]["r"] <= -0.20),
            "no_season_pair_below_0.30": bool(all(p["r"] >= 0.30 for p in stability["pairs"])),
        },
    }


def main(seasons):
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    OUT.mkdir(parents=True, exist_ok=True)
    table = run_value_table(conn, [s for s in seasons if s != UNTRAINED])
    (OUT / "count_rv_table.json").write_text(json.dumps(table, indent=2))
    pitches = load_pitches(conn, seasons)
    models, levels, classes = train(conn, pitches, seasons)
    for name, model in models.items():
        model.save_model(str(OUT / f"location_plus_v3_{name}.txt"))
    (OUT / "meta.json").write_text(json.dumps({
        "feat_cols": ALL_FEATURES, "cat_cols": CATEGORICAL_FEATURES, "all_cats": levels, "bip_classes": classes,
        "hbp_rate_no_swing": table["hbp_rate_no_swing"],
        "train_seasons": [s for s in seasons if s != UNTRAINED]}, indent=2))
    per_pitch = score_pitches(pitches, models, levels, classes, table)
    del pitches
    scores = pitcher_scores(per_pitch)
    scores.to_csv(OUT / "pitcher_scores.csv", index=False)
    report = validate(conn, scores, per_pitch)
    conn.close()
    (OUT / "validation.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({k: report[k] for k in ["same_season", "gates"]}, indent=2))
    print(f"year to year {report['year_to_year']['pooled']}; written to {OUT}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--seasons", type=int, nargs="+", default=SEASONS)
    main(parser.parse_args().seasons)
