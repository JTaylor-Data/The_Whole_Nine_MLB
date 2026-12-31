"""Recent starts are remembered per list of pitchers, and a failed request is not remembered."""
import sqlite3
from datetime import date

import pytest
import requests

from api.routers import probable_pitchers as pp


class _Reply:
    def __init__(self, ids):
        self.ids = ids

    def raise_for_status(self):
        pass

    def json(self):
        game = {"gamesStarted": 1, "outs": 18, "earnedRuns": 2, "strikeOuts": 7, "baseOnBalls": 1, "homeRuns": 0}
        return {"people": [{"id": i, "stats": [{"splits": [{"stat": game}]}]} for i in self.ids]}


@pytest.fixture(autouse=True)
def _fresh():
    pp._recent_starts.clear()
    yield
    pp._recent_starts.clear()


def test_each_day_gets_its_own_pitchers(monkeypatch):
    monkeypatch.setattr(pp.requests, "get",
                        lambda url, params, timeout: _Reply([int(i) for i in params["personIds"].split(",")]))
    assert set(pp._recent_starts((1, 2), 2026)) == {1, 2}
    assert set(pp._recent_starts((3, 4), 2026)) == {3, 4}


def test_a_failure_is_tried_again(monkeypatch):
    def fail(*args, **kwargs):
        raise requests.ConnectionError

    monkeypatch.setattr(pp.requests, "get", fail)
    with pytest.raises(requests.RequestException):
        pp._recent_starts((5,), 2026)
    monkeypatch.setattr(pp.requests, "get", lambda *a, **k: _Reply([5]))
    assert pp._recent_starts((5,), 2026)[5]["k"] == 7


def test_unreadable_game_logs_are_not_reported_as_no_starts(monkeypatch):
    def fail(*args, **kwargs):
        raise requests.ConnectionError

    monkeypatch.setattr(pp.requests, "get", fail)
    monkeypatch.setattr(pp, "_team_name", lambda conn, team_id, fallback=None: {"team_id": team_id})
    monkeypatch.setattr(pp, "_player_name", lambda conn, player_id: "A")
    monkeypatch.setattr(pp, "_pitcher_scores", lambda conn, season, pitcher_id: {})
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE schedule_games (game_pk, game_date, home_team_id, away_team_id, home_probable_pitcher_id,"
                 " away_probable_pitcher_id, venue_name, game_status, pulled_at, venue_id, game_time_et,"
                 " home_team_name, away_team_name)")
    conn.execute("INSERT INTO schedule_games VALUES (1, '2026-09-01', 1, 2, 5, 6, 'V', 'Final', 'x', 3, '7:05 PM ET', 'H', 'A')")
    game = pp.get_probable_pitchers(date=date(2026, 9, 1), season=2026, conn=conn)["games"][0]
    assert game["home_probable"]["recent_starts"] is False and game["away_probable"]["recent_starts"] is False
