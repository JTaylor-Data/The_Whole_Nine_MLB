"""Window and leaderboard logic of the winter league views (api/routers/winter_leagues.py); no network."""
import sqlite3
from datetime import date

import pytest

from api.routers import winter_leagues as wl

SEASONS = {
    2026: {"postSeasonEndDate": "2026-10-28", "regularSeasonStartDate": "2026-03-25"},
    2027: {"postSeasonEndDate": "2027-10-31", "regularSeasonStartDate": "2027-03-24"},
}


@pytest.fixture
def window_on(monkeypatch):
    """Returns f(day, seasons) -> is the winter view on that day?"""
    def check(day, seasons=SEASONS):
        def season_dates(year):
            if seasons is None:
                raise wl.StatsApiDown
            return seasons.get(year, {})
        monkeypatch.setattr(wl, "_season_dates", season_dates)
        monkeypatch.setattr(wl, "_today", lambda: day)
        wl._window.clear()
        return wl._active_window() is not None
    yield check
    wl._window.clear()


@pytest.mark.parametrize("day, on", [
    (date(2026, 10, 28), False),  # World Series ends
    (date(2026, 10, 29), True),
    (date(2026, 12, 31), True),
    (date(2027, 1, 1), True),     # same winter, new year
    (date(2027, 3, 9), True),
    (date(2027, 3, 10), False),   # two weeks before Opening Day
    (date(2027, 7, 1), False),
])
def test_window_from_api_dates(window_on, day, on):
    assert window_on(day) is on


@pytest.mark.parametrize("seasons", [None, {}])  # API down, or dates not published yet
@pytest.mark.parametrize("day, on", [
    (date(2026, 11, 4), False), (date(2026, 11, 5), True),
    (date(2027, 3, 10), True), (date(2027, 3, 11), False),
])
def test_window_fallback(window_on, seasons, day, on):
    assert window_on(day, seasons) is on


def test_in_season_never_asks_the_api(monkeypatch):
    monkeypatch.setattr(wl, "_season_dates", lambda year: pytest.fail("looked up in season"))
    wl._window.clear()
    assert wl._window(date(2027, 6, 1)) is None


def test_leaders_mix_roles_and_split_by_league(monkeypatch):
    """Finished games only, hitters and pitchers ranked together, one list per league."""
    def game(pk, league, state):
        team = lambda i: {"team_id": i, "name": f"T{i}", "abbr": f"T{i}"}
        return {"game_pk": pk, "league": league, "state": state, "away": team(pk * 10), "home": team(pk * 10 + 1)}

    def player(pid, stats):
        group = "pitching" if "inningsPitched" in stats else "batting"
        return {"person": {"fullName": f"P{pid}"}, "battingOrder": "100", "stats": {group: stats}, "seasonStats": {}}

    def box(pk):
        hitter = player(pk, {"atBats": 4, "hits": 2, "homeRuns": pk, "rbi": 1, "stolenBases": 0})  # 8 + 4 per HR
        starter = player(100 + pk, {"inningsPitched": "5.1", "hits": 3, "runs": 1, "earnedRuns": 1, "strikeOuts": 3})  # 15
        empty = {"batters": [], "pitchers": [], "players": {}}
        return {"away": {"batters": [pk], "pitchers": [100 + pk], "players": {f"ID{pk}": hitter, f"ID{100 + pk}": starter}},
                "home": empty}

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE players (player_id INTEGER)")
    conn.execute("INSERT INTO players VALUES (1)")
    monkeypatch.setattr(wl, "_games", lambda day: [game(1, "LIDOM", "final"), game(2, "LMP", "final"), game(3, "LMP", "live")])
    monkeypatch.setattr(wl, "_fetch_box", box)
    wl._leaders.clear()
    leaders = wl._leaders(conn, "2026-12-16", (1, 2))
    wl._leaders.clear()

    assert [(r["name"], r["score"]) for r in leaders["ALL"]] == [("P2", 16), ("P101", 15), ("P102", 15), ("P1", 12)]
    assert [r["name"] for r in leaders["LIDOM"]] == ["P101", "P1"]
    assert leaders["LVBP"] == []
    assert leaders["LIDOM"][1]["player_id"] == 1 and leaders["LIDOM"][0]["player_id"] is None  # link only known players
    assert leaders["LIDOM"][0]["opponent"] == "@ T11"


def test_standings_sorted_with_games_back_from_first():
    rows = wl._standings_table([{"wins": 20, "losses": 20}, {"wins": 25, "losses": 16}, {"wins": 0, "losses": 0}])
    assert [(r["wins"], r["games_back"]) for r in rows] == [(25, 0.0), (20, 4.5), (0, 4.5 + 0.0)]


def test_round_robin_counts_only_played_games(monkeypatch):
    def game(home, away, score=None):
        sides = {}
        for side, team, runs, other in (("home", home, 0, 1), ("away", away, 1, 0)):
            sides[side] = {"team": {"id": team, "name": f"T{team}", "league": {"id": 131}}}
            if score:
                sides[side].update(score=score[runs], isWinner=score[runs] > score[other])
        return {"teams": sides}
    games = [game(1, 2, (3, 2)), game(2, 1, (0, 5)), game(1, 2), game(2, 3, (4, 1))]  # the third was postponed
    monkeypatch.setattr(wl, "_get", lambda path, **params: {"dates": [{"games": games}]})
    table = wl._round_robins(2026)
    assert list(table) == [131]
    rows = {r["team_id"]: r for r in table[131]}
    assert [r["team_id"] for r in table[131]] == [1, 2, 3]
    assert (rows[1]["wins"], rows[1]["losses"], rows[1]["run_diff"], rows[1]["one_run"], rows[1]["streak"]) == (2, 0, 6, "1-0", "W2")
    assert (rows[2]["wins"], rows[2]["losses"], rows[2]["last_10"], rows[2]["streak"]) == (1, 2, "1-2", "W1")


def _knockout_game(description, away, home, score=None):
    teams = {}
    for side, team, i in (("away", away, 0), ("home", home, 1)):
        teams[side] = {"team": {"id": team, "name": f"T{team}"}}
        if score:
            teams[side].update(score=score[i], isWinner=score[i] > score[1 - i])
    state = "Final" if score else "Preview"
    return {"gameType": "R", "description": description, "teams": teams, "date": "2027-02-01",
            "status": {"abstractGameState": state, "detailedState": state}}


def test_caribbean_series_seeds_and_unknown_teams(monkeypatch):
    tbd = wl.TBD_TEAM
    games = [
        _knockout_game(None, 1, 2, (3, 1)), _knockout_game(None, 2, 1, (3, 1)),
        _knockout_game("Semifinal 1: 3rd place at 2nd place", tbd, 1),
        _knockout_game("Semifinal 2: 4th place at 1st place", tbd, 2),
        _knockout_game("3rd place game", tbd, tbd), _knockout_game("Championship Game", tbd, tbd),
    ]
    monkeypatch.setattr(wl, "_playoff_games", lambda *a, **k: games)
    series = wl._caribbean_series(2026)
    assert [row["team_id"] for row in series["table"]] == [2, 1]  # tied; the semifinals say who is 1st
    top, bottom = series["semifinals"]
    assert (top["home"]["seed"], top["away"]["seed"], top["away"]["team_id"]) == (1, 4, None)
    assert (bottom["home"]["seed"], bottom["away"]["seed"]) == (2, 3)
    assert series["final"]["home"]["team_id"] is None and series["third_place"]


def test_lidom_final_needs_four_wins(monkeypatch):
    games = [{**_knockout_game(None, 1, 2, (3, 1)), "gameType": "W"} for _ in range(3)]
    monkeypatch.setattr(wl, "_playoff_games", lambda *a, **k: games)
    monkeypatch.setattr(wl, "_winter_standings", lambda year: [])
    assert [(t["wins"], t["won"]) for t in wl._lidom_playoffs(2026)["finalists"]] == [(3, False), (0, False)]
    games.append(games[0])
    assert wl._lidom_playoffs(2026)["finalists"][0]["won"]
