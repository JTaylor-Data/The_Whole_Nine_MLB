"""A playoff roster is called official only when it is one, and only for its own season."""
import sqlite3
from datetime import date, timedelta

import pytest

from analytics import playoffs


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE schedule_games (game_date TEXT)")
    c.execute("CREATE TABLE rosters (team_id INTEGER, player_id INTEGER, roster_type TEXT, pulled_at TEXT)")
    return c


def test_only_games_after_the_regular_season_are_postseason_play(conn, monkeypatch):
    today = date.today()
    cal = {"regular_end": today - timedelta(days=3), "post_end": today + timedelta(days=30)}
    monkeypatch.setattr(playoffs.season_calendar, "calendar", lambda year: cal)
    add = lambda day: conn.execute("INSERT INTO schedule_games VALUES (?)", (day.isoformat(),))
    add(today - timedelta(days=10))  # regular season
    add(today + timedelta(days=2))   # scheduled, not yet played
    assert not playoffs._postseason_played(conn, today.year)
    add(today - timedelta(days=1))
    assert playoffs._postseason_played(conn, today.year)


def _store(conn, players, day):
    conn.executemany("INSERT INTO rosters VALUES (1, ?, 'postseason_WC', ?)", [(p, f"{day}T12:00:00") for p in players])


def test_a_stored_roster_counts_only_for_its_season(conn):
    _store(conn, range(26), "2026-10-02")
    assert len(playoffs._find_reported_roster(conn, 2026, 1)[3]) == 26
    assert not playoffs._find_reported_roster(conn, 2027, 1)[3]


def test_a_forty_man_list_is_not_a_postseason_roster(conn):
    _store(conn, range(40), "2026-10-02")
    assert not playoffs._find_reported_roster(conn, 2026, 1)[3]
    _store(conn, range(100, 126), "2026-10-05")  # the latest pull alone is judged
    assert playoffs._find_reported_roster(conn, 2026, 1)[3] == set(range(100, 126))
