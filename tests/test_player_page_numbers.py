"""Small checks of the player page's numbers, on made-up data."""
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from analytics.percentiles import player_percentiles, player_percentiles_allow_unqualified  # noqa: E402
from analytics.player_page import field_zone_pcts, pitcher_approach_angle_percentile  # noqa: E402


def _hit_at(degrees):
    """hc_x/hc_y of a ball hit 100 units out at a true angle (negative = left field)."""
    rad = np.radians(degrees)
    return 125.42 + 100 * np.sin(rad), 198.27 - 100 * np.cos(rad)


def test_spray_shares_are_cut_at_the_drawn_wedges():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE pitches (season INT, batter_id INT, p_throws TEXT, stand TEXT, events TEXT, "
                 "hc_x REAL, hc_y REAL)")
    for degrees in (-30, -18, 0, 14, 16, 30, 30, 30, 30, 30):
        conn.execute("INSERT INTO pitches VALUES (2026, 1, 'R', 'R', 'single', ?, ?)", _hit_at(degrees))
    zones = field_zone_pcts(conn, 2026, 1)
    assert (zones["lf"], zones["cf"], zones["rf"]) == pytest.approx((20, 20, 60))
    assert zones["pull_angle"] == pytest.approx(13.2)
    assert zones["highlight_side"] == "rf"


def test_fb_vaa_is_ranked_within_the_same_fastball():
    pool = pd.DataFrame({"fb_vaa": [-4.0, -4.5, -5.0, -5.5, -6.0, -6.5],
                         "fb_vaa_primary_type": ["FF", "FF", "FF", "SI", "SI", "SI"]}, index=[1, 2, 3, 4, 5, 6])
    polarity = {"fb_vaa": True}
    assert player_percentiles(pool, 4, polarity)["fb_vaa"][1] == pytest.approx(200 / 3)
    assert player_percentiles(pool, 3, polarity)["fb_vaa"][1] == 0
    unqualified = pd.DataFrame({"fb_vaa": [-5.2], "fb_vaa_primary_type": ["SI"]}, index=[9])
    pct, qualified = player_percentiles_allow_unqualified(pool, 9, polarity, unqualified)
    assert not qualified and pct["fb_vaa"][1] == 100


def test_approach_angle_percentile_reads_the_same_for_both_hands():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE pitches (season INT, pitcher_id INT, release_pos_x REAL)")
    conn.executemany("INSERT INTO pitches VALUES (2026, ?, ?)", [(1, -3.0), (2, 3.0)])
    for pitcher, hand, sign in ((1, "R", -1), (2, "L", 1)):
        pool = pd.Series([sign * 1.0, sign * 2.0, sign * 3.0])
        assert pitcher_approach_angle_percentile(conn, 2026, pitcher, hand, pool=pool)["percentile"] == 100
