"""Game times stored by the schedule pull, on a made-up MLB answer (no network)."""
import sqlite3
from types import SimpleNamespace

from data import mlb_stats_api


def _game(pk, start, tbd):
    team = {"team": {"id": 141, "name": "Toronto Blue Jays"}}
    return {"gamePk": pk, "gameDate": start, "status": {"detailedState": "Scheduled", "startTimeTBD": tbd},
            "teams": {"home": team, "away": team}}


def test_game_without_a_set_time_is_stored_as_tbd(monkeypatch, tmp_path):
    answer = {"dates": [{"date": "2027-02-20", "games": [
        _game(1, "2027-02-20T18:05:00Z", False), _game(2, "2027-02-20T10:33:00Z", True)]}]}
    monkeypatch.setattr(mlb_stats_api.requests, "get",
                        lambda *args, **kwargs: SimpleNamespace(raise_for_status=lambda: None, json=lambda: answer))
    db = str(tmp_path / "test.db")
    mlb_stats_api.schedule("2027-02-20", "2027-02-20", db_path=db)
    conn = sqlite3.connect(db)
    times = dict(conn.execute("SELECT game_pk, game_time_et FROM schedule_games"))
    conn.close()
    assert times == {1: "1:05 PM ET", 2: "Time TBD"}
