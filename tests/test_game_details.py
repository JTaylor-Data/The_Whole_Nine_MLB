"""Details that only some games have: doubleheaders, seven-inning games, knuckle-curves, traded pitchers."""
import sqlite3

import pytest

from analytics.location_v3_model import pitcher_score
from analytics.player_page import (
    add_season_teams, batter_rolling_xwoba, pitch_usage_by_stand, pitcher_pitch_table,
)
from analytics.wpa import find_walkoff_batter
from api.db import DB_PATH
from api.routers.location_report import _pitcher_breakdown_cached
from api.routers.players import get_pitcher_outing

pytestmark = pytest.mark.needs_data


@pytest.fixture
def conn():
    c = sqlite3.connect(DB_PATH)
    yield c
    c.close()


def test_rolling_xwoba_counts_both_games_of_a_doubleheader(conn):
    first, second = conn.execute("""
        SELECT a.game_id, b.game_id FROM games a JOIN games b
          ON b.season = 2026 AND b.game_date = a.game_date AND b.home_team = a.home_team AND b.game_id > a.game_id
        WHERE a.season = 2026 LIMIT 1""").fetchone()
    batter = conn.execute("SELECT batter_id FROM pitches WHERE game_id = ? AND at_bat_number = 1", (first,)).fetchone()[0]
    expected = conn.execute("SELECT COUNT(*) FROM pitches WHERE season = 2026 AND batter_id = ? AND woba_denom = 1 "
                            "AND events IS NOT NULL", (batter,)).fetchone()[0]
    assert len(batter_rolling_xwoba(conn, 2026, batter)) == expected


def test_seven_inning_walkoff(conn):
    assert find_walkoff_batter(conn, 630896) == 628450  # 2020-09-22, second game of a doubleheader


def test_knuckle_curves_are_graded_in_an_outing(conn):
    pitcher, game = conn.execute(
        "SELECT pitcher_id, game_id FROM pitches WHERE season = 2026 AND pitch_type = 'KC' "
        "GROUP BY pitcher_id, game_id HAVING COUNT(*) > 15 LIMIT 1").fetchone()
    types = {t["pitch_type"]: t for t in get_pitcher_outing(pitcher, game, 2026, conn)["pitch_types"]}
    assert "KC" not in types and types["CU"]["yr_usage_pct"] > 0


def test_usage_shares_leave_out_pitches_without_a_type(conn):
    kershaw = 477132  # 2017: about 1 pitch in 30 has no type
    shares = pitch_usage_by_stand(conn, 2017, kershaw)
    for side in ("vs_l", "vs_r"):
        assert sum(row[side] for row in shares) == pytest.approx(100)
    assert pitcher_pitch_table(conn, 2017, kershaw)["usage_pct"].sum() > 99  # types under 1% are not listed


def test_location_page_uses_the_short_seasons_minimum(conn):
    page = _pitcher_breakdown_cached(conn, 2020, 605388)  # 219 pitches; a full season needs 300
    assert page["score"] == pytest.approx(pitcher_score(conn, 2020, 605388), abs=0.1)


def test_leaderboard_team_is_that_seasons_team(conn):
    rows = [{"pitcher_id": 605483}]  # Blake Snell: Giants in 2024, Dodgers since
    add_season_teams(conn, 2024, rows)
    assert rows[0]["team_abbrev"] == "SF"
