"""/api/meta, which every page loads, must work on every special day of the year."""
import sqlite3
from datetime import date

import pytest

from api import main
from config import season_calendar


@pytest.mark.parametrize("games_today, expected", [(True, "opening_day"), (False, None)])
def test_opening_day_needs_a_scheduled_game(monkeypatch, games_today, expected):
    from data.mlb_stats_api import ensure_tables

    conn = sqlite3.connect(":memory:")
    ensure_tables(conn)  # the real table, so a column that does not exist fails here and not on Opening Day
    if games_today:
        conn.execute("INSERT INTO schedule_games (game_pk, game_date) VALUES (1, ?)", (date.today().isoformat(),))
    monkeypatch.setattr(season_calendar, "special_day", lambda today=None: "opening_day")
    assert main._special_day(conn) == expected
