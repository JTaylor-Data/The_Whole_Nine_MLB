"""Homepage clips and moves (api/routers/home.py); no network."""
import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from api.routers import home
from api.routers import winter_leagues as wl


def _item(slug, player_id=None, tag="in-game-highlight"):
    tags = [{"type": "taxonomy", "value": tag}]
    if player_id:
        tags.append({"type": "player_id", "value": str(player_id)})
    return {"slug": slug, "headline": f"{slug}\xa0", "keywordsAll": tags}


def _game(pk, *items):
    side = lambda i: {"team": {"id": i, "abbreviation": f"T{i}"}, "score": i}
    return {"gamePk": pk, "status": {"codedGameState": "F"}, "teams": {"away": side(1), "home": side(2)},
            "content": {"highlights": {"highlights": {"items": list(items)}}}}


@pytest.fixture
def site(monkeypatch):
    """Stands in for MLB and the leaderboard; returns the settings a test can change."""
    state = {"games": [], "entries": [], "winter": []}
    monkeypatch.setattr(wl, "_get", lambda path, **kw: {"dates": [{"date": "2026-06-20", "games": state["games"]}]})
    monkeypatch.setattr(wl, "winter_status", lambda: {"game_days": state["winter"]})
    monkeypatch.setattr(wl, "_today", lambda: date(2026, 6, 21))
    monkeypatch.setattr(home, "_leaderboard", lambda conn, day: {"entries": state["entries"]})
    home._clips.clear()
    yield state
    home._clips.clear()


def _titles():
    return [c["title"] for c in home.home_clips(None)["clips"]]


def test_clips_follow_the_leaderboard_then_fill_up(site):
    entry = lambda pid, role, walkoff=False: {"game_id": 1, "player_id": pid, "role": role, "walkoff": walkoff}
    site["games"] = [_game(1, _item("recap", tag="game-recap"), _item("other"), _item("interview", 10, "interview"),
                           _item("homer", 10), _item("walkoff", 11), _item("strikeouts", 20))]
    site["entries"] = [entry(10, "batter"), entry(11, "batter", True), entry(12, "batter"), entry(20, "pitcher")]
    # walk-off, best hitter, best pitcher, then the one highlight left; player 12 has no clip
    assert _titles() == ["walkoff", "homer", "strikeouts", "other"]


def test_without_leaders_games_take_turns_in_mlbs_order(site):
    site["games"] = [_game(1, _item("a1"), _item("a2"), _item("a3"), _item("a4")), _game(2, _item("b1"))]
    assert _titles() == ["a1", "b1", "a2", "a3", "a4"]
    clip = home.home_clips(None)["clips"][0]
    assert clip["embed"] == home.MLB_PLAYER + "a1" and clip["page"] == home.MLB_PAGE + "a1"
    assert clip["home"] == {"team_id": 2, "abbr": "T2", "runs": 2}


def test_winter_playlist_only_while_games_are_on(site):
    site["winter"] = ["2026-06-20"]
    assert home.home_clips(None)["playlist"] == home.LIDOM_PLAYER
    home._clips.clear()
    site["winter"] = ["2026-06-10", "2026-06-25"]
    assert home.home_clips(None) == {"date": None, "clips": [], "playlist": None}


def test_no_clips_when_mlb_is_down(site, monkeypatch):
    def down(*args, **kwargs):
        raise wl.StatsApiDown
    monkeypatch.setattr(wl, "_get", down)
    assert home.home_clips(None)["clips"] == []


def test_moves_list_a_trade_once():
    conn = sqlite3.connect(":memory:")
    assert home.home_moves(5, conn) == []  # before the first pull
    conn.execute("CREATE TABLE team_moves (team_id INTEGER, move_date TEXT, type_code TEXT, description TEXT)")
    conn.executemany("INSERT INTO team_moves VALUES (?, ?, ?, ?)", [
        (1, "2026-12-01", "SFA", "One signs a player."), (1, "2026-12-01", "TR", "One trades with Two."),
        (2, "2026-12-01", "TR", "One trades with Two."), (2, "2026-12-02", "DFA", "Two designates a player.")])
    assert [(m["type"], sorted(m["team_ids"])) for m in home.home_moves(5, conn)] == [("TR", [1, 2]), ("SFA", [1])]


def test_season_clips_are_complete():
    """The pool the page picks from when there are no other clips."""
    path = Path(__file__).resolve().parent.parent / "frontend" / "content" / "season-clips.json"
    pool = json.loads(path.read_text(encoding="utf-8"))
    assert len(pool["clips"]) >= 40 and len({c["embed"] for c in pool["clips"]}) == len(pool["clips"])
    for clip in pool["clips"]:
        assert clip["title"] and clip["date"].startswith(str(pool["season"]))
        assert clip["embed"].startswith(home.MLB_PLAYER) and clip["page"].startswith(home.MLB_PAGE)
        assert all(clip[side]["abbr"] and clip[side]["runs"] is not None for side in ("away", "home"))
