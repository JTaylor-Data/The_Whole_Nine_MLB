"""The Games page's scores: read from MLB's schedule, and an outage is an error, not an empty day."""
import pytest
from fastapi import HTTPException

from api.routers import live_scores as ls
from api.routers import winter_leagues as wl
from datetime import date


def _game(pk, state, detail, away=None, home=None, inning=None):
    teams = {"away": {"score": away}, "home": {"score": home}}
    line = {"currentInning": inning, "inningState": "Top"} if inning else {}
    return {"gamePk": pk, "gameDate": "2026-06-21T23:10:00Z", "teams": teams, "linescore": line,
            "status": {"abstractGameState": state, "detailedState": detail}}


def test_scores_and_status(monkeypatch):
    ls._scores.clear()
    games = [_game(1, "Live", "In Progress", 3, 5, 6), _game(2, "Final", "Final", 1, 4, 10),
             _game(3, "Final", "Postponed"), _game(4, "Preview", "Scheduled")]
    monkeypatch.setattr(wl, "_get", lambda *a, **k: {"dates": [{"games": games}]})
    out = ls.live_scores(date(2026, 6, 21))["games"]
    assert out[1] == {"state": "live", "status": "Top 6", "away": 3, "home": 5}
    assert out[2]["status"] == "Final/10"
    assert (out[3]["state"], out[3]["status"]) == ("off", "Postponed")
    assert (out[4]["state"], out[4]["status"]) == ("scheduled", "7:10 PM ET")


def test_an_outage_is_an_error(monkeypatch):
    ls._scores.clear()

    def down(*a, **k):
        raise wl.StatsApiDown
    monkeypatch.setattr(wl, "_get", down)
    with pytest.raises(HTTPException):
        ls.live_scores(date(2026, 6, 22))
