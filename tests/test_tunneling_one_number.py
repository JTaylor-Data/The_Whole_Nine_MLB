"""One Tunneling+ per pitcher and season: the player page, Career, Probable Pitchers and the Tunneling+ page agree."""
import sqlite3

import pytest

from api.db import DB_PATH
from api import player_data
from api.routers import career, probable_pitchers, tunneling_report

pytestmark = pytest.mark.needs_data


@pytest.fixture(scope="module")
def conn():
    connection = sqlite3.connect(DB_PATH)
    yield connection
    connection.close()


# Cole, Sale, Skenes
@pytest.mark.parametrize("pitcher_id, season", [
    (543037, 2018), (519242, 2018),
    (543037, 2024), (519242, 2024), (694973, 2024),
    (543037, 2026), (694973, 2026),
])
def test_every_page_shows_the_same_tunneling_plus(conn, pitcher_id, season):
    score = player_data._tunneling_plus_badge(conn, season, pitcher_id)  # the player page's badge
    career_row = next(r for r in career._pitcher_career(conn, pitcher_id)["rows"] if r["season"] == season)
    assert score is not None
    assert career_row["tunneling_plus"] == score
    assert probable_pitchers._pitcher_scores(conn, season, pitcher_id)["tunneling_plus"] == score
    detail = tunneling_report.get_v3_pitcher_breakdown(pitcher_id, season, conn)
    assert detail["tunneling_plus"] == pytest.approx(score)


def test_no_score_without_a_pitch_pair(conn):
    """Skubal has no pair of pitch types thrown 100+ times each in 2020."""
    assert player_data._tunneling_plus_badge(conn, 2020, 669373) is None
    rows = career._pitcher_career(conn, 669373)["rows"]
    assert next(r for r in rows if r["season"] == 2020)["tunneling_plus"] is None
