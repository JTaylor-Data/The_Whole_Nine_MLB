"""The player page opens on a random strong, qualified player in the offseason, and on the top performer in season."""
import sqlite3
from datetime import date, timedelta

from api.routers import players


def _picks(last_game):
    conn = sqlite3.connect(":memory:")
    conn.executescript("CREATE TABLE games (season); CREATE TABLE schedule_games (game_date);"
                       "CREATE TABLE player_advanced_stats (player_id, season, war_batting, war_pitching);"
                       "CREATE TABLE qualified_players (player_id, role, latest_season);"
                       "CREATE TABLE pitches (season, game_id, at_bat_number, pitcher_id, batter_id)")
    year = last_game.year
    conn.execute("INSERT INTO games VALUES (?)", (year,))
    conn.executemany("INSERT INTO schedule_games VALUES (?)", [(last_game.isoformat(),), (f"{year + 1}-03-01",)])
    conn.executemany("INSERT INTO player_advanced_stats VALUES (?, ?, ?, ?)",
                     [(1, year, 3.0, None),    # batter at exactly 3 WAR, enough plate appearances: picked
                      (2, year, None, 6.0),    # pitcher, enough pitches: picked
                      (3, year, 2.9, None),    # just under 3 WAR
                      (4, year, 5.0, None),    # over 3 WAR but too few plate appearances
                      (5, year, None, 4.0),    # over 3 WAR but too few pitches
                      (6, year, 7.0, None),    # over 3 WAR but not in qualified_players
                      (7, year - 1, 9.0, None),  # an earlier season
                      (8, year, 0.5, 6.0)])    # a pitcher: his batting WAR does not count, his pitching WAR does
    conn.executemany("INSERT INTO qualified_players VALUES (?, ?, ?)",
                     [(1, "batter", year), (2, "pitcher", year), (3, "batter", year), (4, "batter", year),
                      (5, "pitcher", year), (7, "batter", year), (8, "pitcher", year)])
    # one pitch per plate appearance: 100 plate appearances for players 1 and 3, 40 for player 4;
    # 300 pitches for pitchers 2 and 8, 50 for pitcher 5
    conn.executemany("INSERT INTO pitches VALUES (?, ?, ?, ?, ?)",
                     [(year, 1, i, 90, 1) for i in range(100)] + [(year, 1, i + 1000, 90, 3) for i in range(100)]
                     + [(year, 1, i + 2000, 90, 4) for i in range(40)]
                     + [(year, 2, i, 2, 91) for i in range(300)] + [(year, 3, i, 8, 91) for i in range(300)]
                     + [(year, 4, i, 5, 91) for i in range(50)])
    players._offseason_picks.clear()
    return players._offseason_picks(conn)


def test_three_war_or_better_and_qualified_after_the_last_game():
    assert sorted(_picks(date.today() - timedelta(days=1))) == [1, 2, 8]


def test_nobody_while_games_remain():
    assert _picks(date.today()) == []
