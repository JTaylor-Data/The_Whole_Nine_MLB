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


def test_hit_zone_cells_count_plate_appearances_and_name_the_side_batted_from():
    from api.routers.hitzones import _hit_zone_summary
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE pitches (season INT, batter_id INT, p_throws TEXT, stand TEXT, pitch_type TEXT, "
                 "plate_x REAL, plate_z REAL, sz_top REAL, sz_bot REAL, woba_denom INT, "
                 "estimated_woba_using_speedangle REAL)")
    middle = (0.0, 2.5, 3.5, 1.5)
    for throws, stand, ended_pa in [("R", "L", 1), ("R", "L", None), ("R", "L", None), ("L", "R", 1)]:
        conn.execute("INSERT INTO pitches VALUES (2026, 7, ?, ?, 'FF', ?, ?, ?, ?, ?, 0.5)",
                     (throws, stand, *middle, ended_pa))
    summary = _hit_zone_summary(conn, 2026, 7, "ALL")
    cell = summary["cells"]["ALL"][4]
    assert (cell["n"], cell["n_pa"], summary["stand"]) == (4, 2, "L")
    assert _hit_zone_summary(conn, 2026, 7, "L")["stand"] == "R"


def test_career_location_plus_is_the_player_page_score(monkeypatch):
    from analytics import location_v3_model
    from api.routers import career
    # two qualified pitchers and one far below the pitch minimum
    raw = pd.DataFrame({"pitcher_id": [1] * 300 + [2] * 300 + [3] * 10,
                        "xrv": [-0.01, 0.05] * 150 + [0.01, 0.07] * 150 + [0.0] * 10})
    monkeypatch.setattr(location_v3_model, "season_table", lambda model, season, summarise, score=None: summarise(raw))
    monkeypatch.setattr(career, "pitcher_overall", lambda conn, season: None)
    shown = career._pitcher_scores(1, 2026)["location_plus"]
    assert shown == round(location_v3_model.pitcher_score(None, 2026, 1), 1)
    assert shown > 105
    assert career._pitcher_scores(3, 2026)["location_plus"] is None


def test_xba_and_xslg_are_per_at_bat():
    from analytics.percentiles import batter_percentile_metrics
    from tests.test_unqualified_batter import COLUMNS
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE pitches (%s)" % ", ".join(f"{k} {v}" for k, v in COLUMNS.items()))
    conn.execute("CREATE TABLE player_advanced_stats (season INT, player_id INT, sprint_speed REAL, oaa REAL, "
                 "barrel_pct_batting REAL, avg_ev_batting REAL, arm_strength REAL)")
    # a single, a strikeout, a walk and a sacrifice fly: two at-bats
    for events, xba, xslg in [("single", 0.8, 1.2), ("strikeout", None, None), ("walk", None, None),
                              ("sac_fly", None, None)]:
        conn.execute("INSERT INTO pitches (season, batter_id, events, woba_denom, estimated_ba_using_speedangle, "
                     "estimated_slg_using_speedangle) VALUES (2026, 1, ?, 1, ?, ?)", (events, xba, xslg))
    row = batter_percentile_metrics(conn, 2026, player_id=1).loc[1]
    assert (row["xba"], row["xslg"]) == pytest.approx((0.4, 0.6))
