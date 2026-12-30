"""
Validation of the live Tunneling+ (the pair composite in analytics/tunneling_pair_composite.py).

Tunneling+ is a hand-built formula, not a fitted model, so there is nothing to train: this scores each season
with the site's own code and measures how the scores line up with results.

  Pitcher level (usage-weighted pitcher score, the number the site shows), pooled over the seasons:
    year-to-year correlation of the score, correlation with same-season xFIP and whiff rate, and with
    next-season xFIP, whiff rate and ERA.
  Pair level (docs/methodology/10_tunneling_pair_composite.md, "Sequential Whiff-Rate Test"): for every pitch
    that follows its pair partner in the same at-bat, is it a swinging strike? Averaged per pitcher-season
    pair and correlated with the pair's score.

Correlations are Pearson r with a 95% interval (Fisher z). xFIP, ERA and whiff rate are the stored season
values (player_advanced_stats). Every pitcher with a score counts, with no innings minimum.

Run from the project root (needs mlb_data.db, or DB_PATH; about 3 minutes and 1 GB of memory):
    python training/validate_tunneling.py              # 2021-2026
    python training/validate_tunneling.py 2024 2025

Writes training/output/tunneling_validation.json. Nothing the site reads is touched. Its 2021-2026 figures
(December 2026) are the ones in the methodology document.
"""
import json
import os
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from analytics.tunneling_pair_composite import pitcher_composite_scores, season_all_pairs  # noqa: E402
from config.qualifiers import MODEL_EXCLUDED  # noqa: E402

OUT = REPO / "training" / "output" / "tunneling_validation.json"
SEASONS = list(range(2021, 2027))
WHIFFS = ["swinging_strike", "swinging_strike_blocked"]


def follow_up_whiff_rates(conn, season, pairs):
    """Per pair: the whiff rate of pitches thrown right after the pair's other pitch in the same at-bat."""
    pitches = pd.read_sql(f"""
        SELECT pitcher_id, pitch_type, game_id, at_bat_number, pitch_number, description
        FROM pitches
        WHERE season = ? AND pitch_type IS NOT NULL
          AND pitch_type NOT IN ({','.join('?' * len(MODEL_EXCLUDED))})
          AND release_pos_x IS NOT NULL AND release_pos_z IS NOT NULL AND vx0 IS NOT NULL AND vy0 IS NOT NULL
          AND vz0 IS NOT NULL AND ax IS NOT NULL AND ay IS NOT NULL AND az IS NOT NULL
          AND plate_x IS NOT NULL AND plate_z IS NOT NULL
    """, conn, params=[season, *sorted(MODEL_EXCLUDED)])
    pitches["pitch_type"] = pitches["pitch_type"].replace({"KC": "CU"})
    pitches = pitches.sort_values(["game_id", "at_bat_number", "pitch_number"])
    pitches["previous"] = pitches.groupby(["game_id", "at_bat_number"])["pitch_type"].shift(1)
    follow = pitches[pitches["previous"].notna() & (pitches["previous"] != pitches["pitch_type"])].copy()
    # Pairs are stored once, with the two types in alphabetical order.
    first = follow["pitch_type"] < follow["previous"]
    follow["type_a"] = follow["pitch_type"].where(first, follow["previous"])
    follow["type_b"] = follow["previous"].where(first, follow["pitch_type"])
    follow["whiff"] = follow["description"].isin(WHIFFS)
    rates = follow.groupby(["pitcher_id", "type_a", "type_b"])["whiff"].mean().rename("whiff_rate")
    return pairs.join(rates, on=["pitcher_id", "type_a", "type_b"], how="inner")


def season_scores(conn, season):
    """(pitcher scores, pair scores with follow-up whiff rates) for one season."""
    pairs = season_all_pairs(conn, season)
    no_totals = pd.Series(dtype=float, name="total_pitches")
    pitchers = pitcher_composite_scores(conn, season, all_pairs_df=pairs, total_pitches=no_totals)
    pitchers = pitchers[["pitcher_id", "tunneling_plus"]].assign(season=season)
    return pitchers, follow_up_whiff_rates(conn, season, pairs)


def correlation(x, y):
    both = pd.DataFrame({"x": x, "y": y}).dropna()
    n = len(both)
    r = float(both["x"].corr(both["y"]))
    half = 1.96 / np.sqrt(n - 3)
    lo, hi = np.tanh(np.arctanh(r) + np.array([-half, half]))
    return {"r": round(r, 4), "ci95": [round(float(lo), 4), round(float(hi), 4)], "n": n}


def pitcher_table(conn, pitchers):
    """One row per pitcher-season: the score, that season's results, and the next season's score and results."""
    results = pd.read_sql(
        "SELECT player_id AS pitcher_id, season, xfip, era, whiff_pct_pitching AS whiff FROM player_advanced_stats",
        conn,
    )
    table = pitchers.merge(results, on=["pitcher_id", "season"], how="left")
    following = pitchers.merge(results, on=["pitcher_id", "season"], how="left")
    following["season"] -= 1
    return table.merge(following, on=["pitcher_id", "season"], how="left", suffixes=("", "_next"))


def evaluate(table, pairs):
    score = table["tunneling_plus"]
    return {
        "pitcher_seasons": int(len(table)),
        "year_to_year": correlation(score, table["tunneling_plus_next"]),
        "same_season_xfip": correlation(score, table["xfip"]),
        "same_season_whiff": correlation(score, table["whiff"]),
        "next_season_xfip": correlation(score, table["xfip_next"]),
        "next_season_whiff": correlation(score, table["whiff_next"]),
        "next_season_era": correlation(score, table["era_next"]),
        "pair_follow_up_whiff": correlation(pairs["composite_score"], pairs["whiff_rate"]),
    }


def main(seasons):
    db_path = Path(os.environ.get("DB_PATH", REPO / "mlb_data.db")).resolve()
    conn = sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True)
    pitchers, pairs = [], []
    for season in seasons:
        season_pitchers, season_pairs = season_scores(conn, season)
        pitchers.append(season_pitchers)
        pairs.append(season_pairs)
        print(f"{season}: {len(season_pitchers)} pitchers, {len(season_pairs)} pairs", flush=True)
    results = {"seasons": seasons, **evaluate(pitcher_table(conn, pd.concat(pitchers)), pd.concat(pairs))}
    conn.close()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, indent=2))
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main([int(s) for s in sys.argv[1:]] or SEASONS)
