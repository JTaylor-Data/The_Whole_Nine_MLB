"""Official games played on the Career page, and the order of two games on one day."""
import sqlite3
from pathlib import Path

from api import db
from api.routers import career
from pulls.daily import pull_players_games as pull

SCHEMA = (Path(__file__).resolve().parent.parent / "schema.sql").read_text(encoding="utf-8")


def _game(pk, number, **extra):
    team = {"team": {"id": 1}, "score": 3}
    return {"gamePk": pk, "gameNumber": number, "status": {"abstractGameState": "Final"},
            "teams": {"home": team, "away": team}, **extra}


def test_schedule_gives_the_order_within_a_day(monkeypatch):
    days = [{"date": "2026-06-16", "games": [_game(30, 1, resumeDate="2026-06-17")]},
            {"date": "2026-06-17", "games": [_game(30, 1, resumedFromDate="2026-06-16"), _game(20, 1), _game(10, 2)]}]

    class Response:
        raise_for_status = staticmethod(lambda: None)
        json = staticmethod(lambda: {"dates": days})

    monkeypatch.setattr(pull.requests, "get", lambda *a, **k: Response)
    games = pull.fetch_schedule_games("2026-06-16", "2026-06-17")
    assert {pk: g["game_number"] for pk, g in games.items()} == {30: 0, 20: 1, 10: 2}


def test_missing_columns_are_added_once(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript("CREATE TABLE games (game_id); CREATE TABLE player_advanced_stats (player_id);"
                       "INSERT INTO games VALUES (1);")
    monkeypatch.setattr(db, "DB_PATH", str(path))
    db.add_missing_columns()
    db.add_missing_columns()
    assert conn.execute("SELECT game_id, game_number FROM games").fetchall() == [(1, None)]
    assert conn.execute("SELECT games_batting FROM player_advanced_stats").fetchall() == []


def test_career_shows_official_games_and_falls_back_to_games_with_a_pitch():
    conn = sqlite3.connect(":memory:")
    conn.executescript(SCHEMA + "PRAGMA foreign_keys = OFF;")
    for column in ("fwar_batting", "war", "primary_position", "avg_ev_batting", "hard_hit_pct_batting"):  # not in schema.sql
        conn.execute(f"ALTER TABLE player_advanced_stats ADD COLUMN {column}")
    conn.execute("CREATE TABLE player_awards (player_id, season, award)")
    conn.executemany("INSERT INTO pitches (season, game_id, batter_id, at_bat_number, pitch_number) VALUES (?, ?, 5, 1, 1)",
                     [(2018, 1), (2018, 2), (2019, 3)])
    conn.execute("INSERT INTO player_advanced_stats (player_id, season, games_batting) VALUES (5, 2018, 114)")
    rows = career._batter_career(conn, 5)["rows"]
    assert [(r["season"], r["gp"]) for r in rows] == [(2018, 114), (2019, 1)]
