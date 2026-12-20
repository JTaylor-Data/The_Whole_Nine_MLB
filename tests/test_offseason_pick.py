"""The player page opens on a random strong player in the offseason, and on the top performer in season."""
import sqlite3
from datetime import date, timedelta

from api.routers import players


def _picks(last_game):
    conn = sqlite3.connect(":memory:")
    conn.executescript("CREATE TABLE games (season); CREATE TABLE schedule_games (game_date);"
                       "CREATE TABLE player_advanced_stats (player_id, season, war_batting, war_pitching)")
    year = last_game.year
    conn.execute("INSERT INTO games VALUES (?)", (year,))
    conn.executemany("INSERT INTO schedule_games VALUES (?)", [(last_game.isoformat(),), (f"{year + 1}-03-01",)])
    conn.executemany("INSERT INTO player_advanced_stats VALUES (?, ?, ?, ?)",
                     [(1, year, 0.1, None), (2, year, -1.0, 6.0), (3, year, 4.0, None), (4, year, None, -0.5),
                      (5, year - 1, 9.0, None), (6, year, 0.5, 0.2), (7, year, 1.0, None), (8, year, None, None),
                      (9, year, 0.0, None), (10, year, None, 0.3)])
    players._offseason_picks.clear()
    return players._offseason_picks(conn)


def test_top_quarter_by_war_after_the_last_game():
    assert _picks(date.today() - timedelta(days=1)) == [2, 3]


def test_nobody_while_games_remain():
    assert _picks(date.today()) == []
