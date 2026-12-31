"""Nothing from a game that isn't over is kept."""
import time
import types
from datetime import date, timedelta

import pandas as pd
import pytest

from analytics import boxscore
from api.routers import top_performers


@pytest.fixture
def mlb(monkeypatch):
    game = {"state": "Live"}
    body = lambda: {"gameData": {"status": {"abstractGameState": game["state"]}}, "liveData": {"boxscore": {"teams": {}}}}
    monkeypatch.setattr(boxscore.requests, "get",
                        lambda *a, **k: types.SimpleNamespace(raise_for_status=lambda: None, json=body))
    monkeypatch.setattr(boxscore, "_boxscore_cache", {})
    return game


def test_only_a_final_box_score_is_kept(mlb):
    assert not boxscore.fetch_boxscore(1)["final"] and not boxscore._boxscore_cache
    mlb["state"] = "Final"
    assert boxscore.fetch_boxscore(1)["final"] and 1 in boxscore._boxscore_cache


@pytest.mark.parametrize("state, days_ago, kept", [("Live", 1, False), ("Final", 0, False), ("Final", 1, True)])
def test_a_leaderboard_is_kept_once_the_day_is_over(mlb, monkeypatch, state, days_ago, kept):
    mlb["state"] = state
    players = pd.DataFrame([{"player_id": 7, "game_id": 1, "wpa": 0.0, "role": "batter", "name": "A", "team_id": None}])
    monkeypatch.setattr(top_performers, "all_daily_participants", lambda conn, day: players)
    monkeypatch.setattr(top_performers, "find_walkoff_batter", lambda conn, game_id: None)
    monkeypatch.setattr(top_performers, "batter_daily_stats", lambda box, pid: {})
    top_performers._leaderboard.clear()
    day = (date.today() - timedelta(days=days_ago)).isoformat()
    top_performers._leaderboard(None, day)
    (_, expires_at), = top_performers._leaderboard.store.values()
    assert (expires_at - time.monotonic() > 60) == kept  # an unfinished day is only held for a minute
    top_performers._leaderboard.clear()
