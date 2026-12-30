"""Height/weight for the player card, and the career-seasons list behind the year buttons."""
import sqlite3

from analytics.player_body import all_bodies, body_for
from api.routers import players
from pulls.daily import pull_player_body


def test_parse_height():
    assert pull_player_body.parse_height("6' 7\"") == 79
    assert pull_player_body.parse_height("5' 10\"") == 70
    assert pull_player_body.parse_height("") is None
    assert pull_player_body.parse_height(None) is None


def test_body_for_formats_and_tolerates_missing_data():
    conn = sqlite3.connect(":memory:")
    assert body_for(conn, 1) == {}  # table not created yet
    conn.execute(pull_player_body.CREATE_SQL)
    conn.executemany("INSERT INTO player_body VALUES (?, ?, ?, NULL)", [(1, 79, 282), (2, None, 190), (3, 70, None)])
    assert body_for(conn, 1) == {"height": "6'7\"", "weight": 282}
    assert body_for(conn, 2) == {"weight": 190}
    assert body_for(conn, 3) == {"height": "5'10\""}
    assert body_for(conn, 4) == {}


def test_all_bodies_works_before_debut_years_are_pulled():
    conn = sqlite3.connect(":memory:")
    columns = ["player_id", "height_in", "weight_lb", "debut_year"]
    assert list(all_bodies(conn).columns) == columns and all_bodies(conn).empty  # table not created yet
    conn.execute("CREATE TABLE player_body (player_id INTEGER PRIMARY KEY, height_in INTEGER, weight_lb INTEGER)")
    conn.execute("INSERT INTO player_body VALUES (1, 79, 282)")
    old = all_bodies(conn)
    assert old.height_in[0] == 79 and old.debut_year.isna().all()


def test_pull_looks_up_new_players_and_missing_debut_years(tmp_path, monkeypatch):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE players (player_id INTEGER)")
    conn.execute("CREATE TABLE rosters (player_id INTEGER)")
    conn.executemany("INSERT INTO players VALUES (?)", [(1,), (2,)])
    conn.executemany("INSERT INTO rosters VALUES (?)", [(2,), (3,)])
    # A table from before debut years: player 1 is in the search list, player 4 (a minor leaguer) is not.
    conn.execute("CREATE TABLE player_body (player_id INTEGER PRIMARY KEY, height_in INTEGER, weight_lb INTEGER)")
    conn.executemany("INSERT INTO player_body VALUES (?, 70, 180)", [(1,), (4,)])
    conn.execute("CREATE TABLE qualified_players (player_id INTEGER, role TEXT, latest_season INTEGER)")
    conn.execute("INSERT INTO qualified_players VALUES (1, 'batter', 2026)")
    conn.commit()
    conn.close()

    asked = []

    def fake_batch(batch):
        asked.append(list(batch))
        return [(i, 72, 200, 2020) for i in batch]

    monkeypatch.setattr(pull_player_body, "_fetch_batch", fake_batch)
    pull_player_body.run(str(db))
    assert asked == [[1, 2, 3]]
    asked.clear()
    pull_player_body.run(str(db), refresh=True)  # weekly: everyone on a roster again
    assert asked == [[2, 3]]


def test_career_seasons_only_lists_years_the_player_played_in_that_role():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE games (game_id INTEGER, season INTEGER)")
    conn.execute("CREATE TABLE pitches (season INTEGER, pitcher_id INTEGER, batter_id INTEGER)")
    conn.executemany("INSERT INTO games VALUES (?, ?)", [(1, 2024), (2, 2025), (3, 2026), (4, 2026)])
    conn.executemany("INSERT INTO pitches VALUES (?, ?, ?)", [(2025, 10, 20), (2026, 10, 20), (2024, 30, 10)])
    assert players.get_career_seasons(10, "pitcher", conn) == [2026, 2025]
    assert players.get_career_seasons(10, "batter", conn) == [2024]
    assert players.get_career_seasons(99, "pitcher", conn) == []


def test_audit_flags_a_stored_weight_that_no_longer_matches_the_api(monkeypatch, capsys):
    from tools import audit_stale_numbers as audit

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE rosters (player_id INTEGER)")
    conn.executemany("INSERT INTO rosters VALUES (?)", [(1,), (2,)])
    conn.execute(pull_player_body.CREATE_SQL)
    conn.executemany("INSERT INTO player_body VALUES (?, ?, ?, NULL)", [(1, 79, 282), (2, 70, 180)])
    monkeypatch.setattr(pull_player_body, "_fetch_batch", lambda batch: [(1, 79, 282, 2018), (2, 70, 195, 2020)])
    assert audit.check_body(conn) == 1
    assert "player_body weight: 1 of 2 differ" in capsys.readouterr().out

    monkeypatch.setattr(pull_player_body, "_fetch_batch", lambda batch: [(1, 79, 282, 2018), (2, 70, 180, 2020)])
    assert audit.check_body(conn) == 0
