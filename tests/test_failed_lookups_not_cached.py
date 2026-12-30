"""A failed MLB call or read must not be cached as an empty answer."""
import sqlite3

import pytest
from fastapi import HTTPException

from api import player_data
from api.routers import players


@pytest.fixture
def conn(monkeypatch):
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE pitches (season, pitcher_id, batter_id)")
    c.execute("INSERT INTO pitches VALUES (2026, 1, 2)")
    monkeypatch.setattr(player_data, "_pitcher_roles", lambda conn, season: None)
    for cached in (player_data._last_5_basic, player_data._last_5_highlighted):
        cached.clear()
    yield c
    c.close()


def _games(monkeypatch, *answers):
    answers = iter(answers)

    def games(*args, **kwargs):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return [dict(g) for g in answer]

    monkeypatch.setattr(player_data, "player_last_n_games", games)


GAME = {"game_id": 10, "date": "2026-09-01"}


def test_last_5_says_it_failed_and_tries_again(conn, monkeypatch):
    _games(monkeypatch, OSError("MLB"), [GAME])  # a box score fails the first time
    monkeypatch.setattr(player_data, "_leaderboard_for_date", lambda day: {"entries": [{"player_id": 1}]})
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

    monkeypatch.setattr(player_data, "_leaderboard_for_date", board)
    assert player_data._last_5_games(conn, 2026, 1, "pitcher")[0]["top_performer"] is False
    assert player_data._last_5_games(conn, 2026, 1, "pitcher")[0]["top_performer"] is True


def test_location_plus_is_retried_after_a_failed_read(conn, monkeypatch):
    def fail(conn, season, player_id):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(player_data, "location_v3_pitcher_score", fail)
    assert player_data._location_plus_badge(conn, 2026, 1) is None
    monkeypatch.setattr(player_data, "location_v3_pitcher_score", lambda *args: 104.0)
    assert player_data._location_plus_badge(conn, 2026, 1) == 104.0


def test_tunneling_plus_is_retried_after_a_failed_computation(conn, monkeypatch):
    for cached in (player_data._tunneling_pair_season, player_data._tunneling_plus_season):
        cached.clear()
    monkeypatch.setattr(player_data, "_read_precomputed", lambda name, season: None)

    def fail(conn, season):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(player_data, "season_all_pairs", fail)
    assert player_data._tunneling_plus_badge(conn, 2026, 1) is None
    assert players.get_tunneling_pairs(1, 2026, conn) == []
    assert not player_data._tunneling_pair_season.store and not player_data._tunneling_plus_season.store
