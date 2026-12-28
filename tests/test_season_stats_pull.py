"""The daily season-stats pull replaces each column whole, and an empty source changes nothing
and is reported."""
import sqlite3

import pytest

from pulls.daily import pull_season_stats as pull


def test_replaces_whole_columns_but_keeps_them_when_a_source_is_empty(tmp_path, monkeypatch):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE player_advanced_stats (player_id, season, war_batting REAL, oaa REAL, "
                 "PRIMARY KEY (player_id, season))")
    conn.executemany("INSERT INTO player_advanced_stats VALUES (?, ?, ?, ?)",
                     [(1, 2026, 1.0, 5), (2, 2026, 2.0, 6), (1, 2025, 9.0, 9)])
    conn.commit()
    monkeypatch.setattr(pull, "_columns", lambda season: {"war_batting": {1: 1.5, 3: 0.2}, "oaa": {}})

    with pytest.raises(RuntimeError, match="oaa"):
        pull.run(2026, str(db))

    rows = conn.execute("SELECT * FROM player_advanced_stats ORDER BY season, player_id").fetchall()
    assert rows == [(1, 2025, 9.0, 9), (1, 2026, 1.5, 5), (2, 2026, None, 6), (3, 2026, 0.2, None)]
