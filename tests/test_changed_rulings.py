"""Re-reading a day applies what Savant revised, and never blanks a value it stopped sending."""
import sqlite3

import pandas as pd

from pulls.daily import pull_statcast as pull


def _day(events, pitch_type, arm_angle=None):
    return pd.DataFrame([{"game_pk": 1, "game_date": "2026-08-18", "game_year": 2026, "game_type": "R", "at_bat_number": n,
                          "pitch_number": 1, "pitch_type": pitch_type, "arm_angle": arm_angle, "events": e,
                          "pitcher": 10, "batter": 20, "release_speed": 95.0, "plate_x": 0.0, "plate_z": 2.0,
                          "description": "ball"}
                         for n, e in enumerate(events, 1)])


def test_revisions_are_applied_in_place():
    conn = sqlite3.connect(":memory:")
    conn.execute(f"CREATE TABLE pitches ({', '.join(pull.TARGET_COLUMNS)}, UNIQUE (game_id, at_bat_number, pitch_number))")
    assert pull.insert_chunk(conn, _day(["single", "strikeout", None], "CU"), "t")[0] == 3

    assert pull.insert_chunk(conn, _day(["field_error", None, "walk"], "KC", 41.5), "t")[0] == 0

    rows = conn.execute("SELECT events, pitch_type, arm_angle FROM pitches ORDER BY at_bat_number").fetchall()
    assert rows == [("field_error", "KC", 41.5), ("strikeout", "KC", 41.5), ("walk", "KC", 41.5)]
