"""Last 5 Outings: which games count, and who the player was playing for in each."""
import sqlite3

import pandas as pd
import pytest

from analytics import player_page

HOME, AWAY = 141, 140
STARTER, RELIEVER, OPPONENT = 1, 2, 3


def _conn(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        "CREATE TABLE pitches (season, game_id, game_date, at_bat_number, pitcher_id, batter_id, inning_topbot);"
        "CREATE TABLE games (game_id, home_team, away_team, game_number);"
        "CREATE TABLE teams (team_id, abbreviation);"
        "CREATE TABLE players (player_id, team_id);"
        "INSERT INTO teams VALUES (141, 'TOR'), (140, 'TEX');"
        "INSERT INTO players VALUES (1, 141), (2, 141), (3, 140), (9, 141);"
        "INSERT INTO games VALUES (10, '141', '140', 1), (11, '140', '141', 1), (12, '141', '140', 1);")
    # The home pitcher works the Top half, the visitor the Bot half.
    conn.executemany("INSERT INTO pitches VALUES (2026, ?, ?, ?, ?, ?, ?)", [
        (10, "2026-09-01", 1, STARTER, 50, "Top"),    # home start
        (10, "2026-09-01", 4, OPPONENT, 9, "Bot"),
        (11, "2026-09-06", 1, OPPONENT, 9, "Top"),
        (11, "2026-09-06", 5, STARTER, 50, "Bot"),    # road start: his first at-bat is not at-bat 1
        (11, "2026-09-06", 30, RELIEVER, 50, "Bot"),
        (12, "2026-09-11", 1, RELIEVER, 50, "Top"),
        (12, "2026-09-11", 20, STARTER, 50, "Top"),   # relief appearance
    ])
    monkeypatch.setattr(player_page, "fetch_boxscore", lambda game_id: {})
    monkeypatch.setattr(player_page, "pitcher_daily_stats", lambda bx, pid: {"ip": "5.0"})
    monkeypatch.setattr(player_page, "batter_daily_stats", lambda bx, pid: {"ab": 4})
    return conn


ROLES = pd.DataFrame({"role": ["SP", "RP"]}, index=[STARTER, RELIEVER])


def test_starter_gets_home_and_road_starts_but_not_relief(monkeypatch):
    games = player_page.player_last_n_games(_conn(monkeypatch), 2026, STARTER, "pitcher", roles=ROLES)
    assert [g["game_id"] for g in games] == [11, 10]


def test_opponent_comes_from_the_team_he_pitched_for_not_his_current_team(monkeypatch):
    conn = _conn(monkeypatch)
    conn.execute("UPDATE players SET team_id = 121")  # traded away since
    games = player_page.player_last_n_games(conn, 2026, STARTER, "pitcher", roles=ROLES)
    assert [g["opponent"] for g in games] == ["@ TEX", "vs TEX"]
    batter = player_page.player_last_n_games(conn, 2026, 50, "batter")
    assert [(g["game_id"], g["opponent"]) for g in batter] == [(12, "@ TOR"), (11, "vs TOR"), (10, "@ TOR")]


def test_team_in_game_for_both_roles(monkeypatch):
    conn = _conn(monkeypatch)
    assert player_page.team_in_game(conn, 10, "pitcher", "Top") == (HOME, AWAY, True)
    assert player_page.team_in_game(conn, 10, "pitcher", "Bot") == (AWAY, HOME, False)
    assert player_page.team_in_game(conn, 10, "batter", "Top") == (AWAY, HOME, False)
    assert player_page.team_in_game(conn, 10, "batter", "Bot") == (HOME, AWAY, True)
    assert player_page.team_in_game(conn, 99, "batter", "Bot") is None


def test_doubleheader_games_follow_the_game_number_not_the_id(monkeypatch):
    conn = _conn(monkeypatch)
    conn.execute("UPDATE pitches SET game_date = '2026-09-06' WHERE game_id = 10")
    conn.execute("UPDATE games SET game_number = 2 WHERE game_id = 10")  # game 2 has the lower id
    games = player_page.player_last_n_games(conn, 2026, 50, "batter")
    assert [g["game_id"] for g in games] == [12, 10, 11]


def test_reliever_gets_every_appearance(monkeypatch):
    games = player_page.player_last_n_games(_conn(monkeypatch), 2026, RELIEVER, "pitcher", roles=ROLES)
    assert [g["game_id"] for g in games] == [12, 11]


def test_a_box_score_that_fails_to_load_fails_the_whole_list(monkeypatch):
    conn = _conn(monkeypatch)

    def fetch(game_id):
        if game_id == 11:
            raise OSError("MLB")
        return {}

    monkeypatch.setattr(player_page, "fetch_boxscore", fetch)
    with pytest.raises(OSError):
        player_page.player_last_n_games(conn, 2026, 50, "batter")
