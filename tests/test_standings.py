"""Games back: half the gap in wins plus half the gap in losses to the division leader."""
import sqlite3

from analytics.standings import compute_standings


def _conn(records):
    """records: {team_id: (division, wins, losses)}. Each result is a game against a filler team."""
    conn = sqlite3.connect(":memory:")
    conn.executescript("CREATE TABLE games (season, game_date, home_team, away_team, final_score, game_number);"
                       "CREATE TABLE teams (team_id INTEGER, name, abbreviation, league, division);")
    for team, (division, wins, losses) in records.items():
        conn.execute("INSERT INTO teams VALUES (?, ?, ?, 'AL', ?)", (team, f"T{team}", f"T{team}", division))
        conn.executemany("INSERT INTO games VALUES (2026, '2026-05-01', ?, '99', ?, 1)",
                         [(str(team), "5-1")] * wins + [(str(team), "1-5")] * losses)
    return conn


def test_games_back_within_each_division():
    # 1 and 2 have played a different number of games, so the gap can be a half game
    table = compute_standings(_conn({1: ("Central", 10, 5), 2: ("Central", 9, 5), 3: ("Central", 4, 11),
                                     4: ("East", 7, 8), 5: ("East", 5, 10)}), 2026)
    assert dict(zip(table["team_id"], table["games_back"])) == {1: 0.0, 2: 0.5, 3: 6.0, 4: 0.0, 5: 2.0}


def test_empty_season_has_the_column():
    assert "games_back" in compute_standings(_conn({}), 2026).columns


def test_a_tie_is_neither_a_win_nor_a_loss():
    conn = _conn({1: ("Central", 3, 1), 2: ("Central", 2, 2)})
    conn.execute("INSERT INTO games VALUES (2026, '2026-05-02', '1', '2', '1-1', 1)")
    table = compute_standings(conn, 2026).set_index("team_id")
    assert table.loc[1, ["wins", "losses", "win_pct", "last_10"]].tolist() == [3, 1, 0.75, "3-1"]
    assert table.loc[2, ["wins", "losses", "games_back"]].tolist() == [2, 2, 1.0]


def test_last_10_reads_a_doubleheader_in_playing_order():
    conn = _conn({1: ("Central", 0, 0)})
    # Game 2 is stored first. Only game 2 (a win) belongs in the last 10, not game 1 (a loss).
    conn.execute("INSERT INTO games VALUES (2026, '2026-05-01', '1', '99', '5-1', 2)")
    conn.execute("INSERT INTO games VALUES (2026, '2026-05-01', '1', '99', '1-5', 1)")
    conn.executemany("INSERT INTO games VALUES (2026, ?, '1', '99', '5-1', 1)", [(f"2026-05-{d:02d}",) for d in range(2, 11)])
    assert compute_standings(conn, 2026).set_index("team_id").loc[1, "last_10"] == "10-0"


def test_a_team_that_has_not_played_yet_is_listed():
    conn = _conn({1: ("Central", 1, 0), 2: ("East", 0, 0)})  # Opening Night: only team 1 has played
    table = compute_standings(conn, 2026).set_index("team_id")
    assert table.loc[2, ["wins", "losses", "last_10"]].tolist() == [0, 0, "0-0"]
