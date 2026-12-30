"""A failed MLB call or read must not be cached as an empty answer."""
import sqlite3

import pytest
from fastapi import HTTPException

from api.routers import players


@pytest.fixture
def conn(monkeypatch):
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE pitches (season, pitcher_id, batter_id)")
    c.execute("INSERT INTO pitches VALUES (2026, 1, 2)")
    monkeypatch.setattr(players, "_pitcher_roles", lambda conn, season: None)
    for cached in (players._last_5_basic, players._last_5_highlighted, players._location_plus_score):
        cached.clear()
    yield c
    c.close()


def _games(monkeypatch, *answers):
    answers = iter(answers)
    monkeypatch.setattr(players, "player_last_n_games", lambda *args, **kwargs: [dict(g) for g in next(answers)])


GAME = {"game_id": 10, "date": "2026-09-01"}


def test_last_5_says_it_failed_and_tries_again(conn, monkeypatch):
    _games(monkeypatch, [], [GAME])  # no box score loaded the first time
    monkeypatch.setattr(players, "_leaderboard_for_date", lambda day: {"entries": [{"player_id": 1}]})
    with pytest.raises(HTTPException) as error:
        players.get_player_last_5(1, "pitcher", 2026, conn)
    assert error.value.status_code == 502
    assert players.get_player_last_5(1, "pitcher", 2026, conn)["last_5_games"][0]["top_performer"]


def test_a_player_with_no_games_is_not_a_failure(conn, monkeypatch):
    _games(monkeypatch, [])
    assert players.get_player_last_5(99, "pitcher", 2026, conn) == {"last_5_games": []}


def test_a_failed_leaderboard_keeps_the_games_and_is_retried(conn, monkeypatch):
    _games(monkeypatch, [GAME])
    boards = iter([OSError("MLB"), {"entries": [{"player_id": 1}]}])

    def board(day):
        answer = next(boards)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(players, "_leaderboard_for_date", board)
    assert players._last_5_games(conn, 2026, 1, "pitcher")[0]["top_performer"] is False
    assert players._last_5_games(conn, 2026, 1, "pitcher")[0]["top_performer"] is True


def test_location_plus_is_retried_after_a_failed_read(conn, monkeypatch):
    def fail(conn, season):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(players, "_location_raw_predictions_table", fail)
    assert players._location_plus_badge(conn, 2026, 1) is None
    monkeypatch.setattr(players, "_location_raw_predictions_table", lambda conn, season: type("T", (), {"empty": False}))
    monkeypatch.setattr(players, "location_v3_pitcher_score", lambda *args: 104.0)
    assert players._location_plus_badge(conn, 2026, 1) == 104.0
