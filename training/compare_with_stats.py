"""Do the four scores say more about next season than plain K-BB%? Run by hand from the project folder.

    python training/compare_with_stats.py            2021 to the last season with a season after it

For every pitcher with a score and 30+ innings in both seasons, how well the score lines up with his xFIP
the season after, beside K-BB% for the same pitchers. "Adds" is the score's correlation with next season's xFIP
once K-BB% and this season's xFIP are taken out of both: 0 means those two already say everything the score does. The
range is a 95% interval from drawing pitchers at random 1,000 times.

The scores are the ones the site shows. Stuff+ and Location+ were trained on these seasons, so their figures
flatter them. Trained only on earlier seasons and tested on 2023 to 2025, Stuff+ adds -0.10 (-0.15 to -0.06).
"""
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from analytics.location_v3_model import MIN_PITCHES, qualified_scores  # noqa: E402
from analytics.stuff_model import pitcher_overall  # noqa: E402
from api.db import DB_PATH  # noqa: E402
from api.player_data import _tunneling_plus_season  # noqa: E402

FIRST = 2021  # arm angle, which Deception+ needs, starts here


def scores(conn, seasons):
    parts = []
    for season in seasons:
        stuff = pitcher_overall(conn, season)
        columns = [stuff.loc[stuff["n_pitches"] >= MIN_PITCHES, "stuff_plus"].rename("Stuff+"),
                   qualified_scores(conn, season).set_index("pitcher_id")["score"].rename("Location+"),
                   pd.Series(_tunneling_plus_season(conn, season), name="Tunneling+")]
        parts.append(pd.concat(columns, axis=1).rename_axis("pitcher_id").reset_index().assign(season=season))
    deception = pd.read_parquet(ROOT / "diagnostics/deception_v2/deception_v2b_scores.parquet")
    deception = deception.assign(season=deception["season"].astype(int)).rename(columns={"deception_plus_v2b": "Deception+"})
    return pd.concat(parts).merge(deception[["pitcher_id", "season", "Deception+"]], on=["pitcher_id", "season"], how="left")


def results(conn):
    d = pd.read_sql("""SELECT player_id AS pitcher_id, season, xfip, k_pct_pitching - bb_pct_pitching AS k_bb
        FROM player_advanced_stats WHERE xfip IS NOT NULL AND outs_pitched >= 90""", conn)
    following = d.assign(season=d["season"] - 1)[["pitcher_id", "season", "xfip"]].rename(columns={"xfip": "next_xfip"})
    return d.merge(following, on=["pitcher_id", "season"])


def left_over(y, X):
    X = np.column_stack([np.ones(len(X)), X])
    return y - X @ np.linalg.lstsq(X, y, rcond=None)[0]


def added(d, score):
    known = d[["k_bb", "xfip"]].to_numpy()
    return np.corrcoef(left_over(d[score].to_numpy(), known), left_over(d["next_xfip"].to_numpy(), known))[0, 1]


def main():
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    table = results(conn)
    d = scores(conn, range(FIRST, table["season"].max() + 1)).merge(table, on=["pitcher_id", "season"])
    rng = np.random.default_rng(0)
    print(f"{'Score':<12}{'pairs':>6}{'next xFIP':>11}{'K-BB%':>8}{'adds':>8}   95% range")
    for score in ("Stuff+", "Location+", "Tunneling+", "Deception+"):
        s = d.dropna(subset=[score])
        rows = list(s.groupby("pitcher_id").indices.values())
        draws = [added(s.iloc[np.concatenate([rows[i] for i in rng.integers(len(rows), size=len(rows))])], score)
                 for _ in range(1000)]
        low, high = np.percentile(draws, [2.5, 97.5])
        print(f"{score:<12}{len(s):>6}{s[score].corr(s['next_xfip']):>+11.3f}{s['k_bb'].corr(s['next_xfip']):>+8.3f}"
              f"{added(s, score):>+8.3f}   {low:+.3f} to {high:+.3f}")


if __name__ == "__main__":
    main()
