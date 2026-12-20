"""Re-reading a day updates plate appearances whose ruling MLB changed, and touches nothing else."""
import sqlite3

import pandas as pd

from pulls.daily import pull_statcast as pull


def _day(*events):
    return pd.DataFrame([{"game_pk": 1, "game_date": "2026-08-18", "game_year": 2026, "game_type": "R", "at_bat_number": n,
                          "pitch_number": 1, "release_speed": 95.0, "events": e, "woba_value": 0.9 if e == "single" else 0.0}
                         for n, e in enumerate(events, 1)])


def test_changed_ruling_is_updated_in_place():
    conn = sqlite3.connect(":memory:")
    conn.execute(f"CREATE TABLE pitches ({', '.join(pull.TARGET_COLUMNS)}, UNIQUE (game_id, at_bat_number, pitch_number))")
    assert pull.insert_chunk(conn, _day("single", "strikeout", None), "t")[0] == 3
    conn.execute("UPDATE pitches SET release_speed = 90")

    assert pull.insert_chunk(conn, _day("field_error", None, "walk"), "t")[0] == 0

    rows = conn.execute("SELECT events, woba_value, release_speed FROM pitches ORDER BY at_bat_number").fetchall()
    assert rows == [("field_error", 0.0, 90), ("strikeout", 0.0, 90), ("walk", 0.0, 90)]
