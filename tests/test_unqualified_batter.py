"""A below-cutoff batter's page computes only that batter's row; it must equal their row in the full pool."""
import sqlite3
import sys
from pathlib import Path

import pandas as pd
import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from analytics.percentiles import batter_percentile_metrics  # noqa: E402
from analytics.player_page import swing_profile  # noqa: E402

COLUMNS = {
    "season": "INT", "batter_id": "INT", "p_throws": "TEXT", "description": "TEXT", "zone": "INT", "events": "TEXT",
    "stand": "TEXT", "launch_speed": "REAL", "launch_angle": "REAL", "bb_type": "TEXT", "hc_x": "REAL", "hc_y": "REAL",
    "bat_speed": "REAL", "swing_length": "REAL", "attack_angle": "REAL", "swing_path_tilt": "REAL",
    "attack_direction": "REAL", "woba_denom": "INT", "estimated_woba_using_speedangle": "REAL",
    "estimated_slg_using_speedangle": "REAL", "estimated_ba_using_speedangle": "REAL",
}


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE pitches (%s)" % ", ".join(f"{k} {v}" for k, v in COLUMNS.items()))
    c.execute("CREATE TABLE player_advanced_stats (season INT, player_id INT, sprint_speed REAL, oaa REAL, "
              "barrel_pct_batting REAL, avg_ev_batting REAL, arm_strength REAL)")
    c.execute("INSERT INTO player_advanced_stats VALUES (2026, 2, 28.1, 3, 11.5, NULL, 88.0)")
    rows = []
    for batter in (1, 2, 3):
        for i in range(40):
            hit = i % 4 == 0
            rows.append((2026, batter, "L" if i % 3 == 0 else "R", "hit_into_play" if hit else "ball", 1 + i % 14,
                         ("single" if i % 8 == 0 else "field_out") if hit else None, "R", 80.0 + i / 2 + batter if hit else None,
                         5.0 + i - batter if hit else None, "line_drive" if hit else None, 100.0 + i if hit else None,
                         120.0 - i if hit else None, 65.0 + i / 10 + batter if hit else None, 7.0 + batter / 10 if hit else None,
                         8.0 + i / 10 if hit else None, 30.0 + batter if hit else None, 1.0 + i / 10 if hit else None,
                         1 if hit else None, 0.3 + batter / 50 if hit else None, 0.4 if hit else None, 0.25 if hit else None))
    # Batter 4 never put a ball in play: every batted-ball and swing column is empty.
    rows += [(2026, 4, "L" if i % 2 else "R", "ball", 12, "walk" if i % 4 == 3 else None, "L") + (None,) * 14
             for i in range(8)]
    c.executemany("INSERT INTO pitches VALUES (%s)" % ",".join("?" * len(COLUMNS)), rows)
    return c


@pytest.mark.parametrize("split", [None, "L", "R"])
def test_single_batter_equals_row_in_full_pool(conn, split):
    full = batter_percentile_metrics(conn, 2026, min_pa=0, throws_filter=split)
    assert len(full) == 4
    for batter in full.index:
        one = batter_percentile_metrics(conn, 2026, throws_filter=split, player_id=batter)
        pd.testing.assert_frame_equal(one, full.loc[[batter]], check_dtype=False)


def test_batter_without_pitches_is_empty(conn):
    assert batter_percentile_metrics(conn, 2026, player_id=99).empty


def test_attack_direction_is_the_same_number_on_the_gauge_and_in_the_pool(conn):
    """Both are Statcast's own reading averaged over competitive swings, not where the hits landed."""
    pool = batter_percentile_metrics(conn, 2026, min_pa=0)
    for batter in (1, 2, 3):
        assert pool.loc[batter, "attack_direction"] == pytest.approx(swing_profile(conn, 2026, batter)["attack_direction"])
