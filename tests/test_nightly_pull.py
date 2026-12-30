"""A night that goes partly wrong still saves what is good and says what is not. No network, no large database."""
import sqlite3

import pandas as pd
import pytest

from analytics import stuff_model
from api import pull, scheduler
from config import season_calendar
from pulls.daily import pull_statcast

PITCH = {"game_pk": 1, "game_date": "2026-08-18", "game_year": 2026, "game_type": "R", "at_bat_number": 1,
         "pitch_number": 1, "pitcher": 10, "batter": 20, "pitch_type": "FF", "release_speed": 95.0, "plate_x": 0.1,
         "plate_z": 2.5, "description": "ball"}


@pytest.fixture
def pitch_db(tmp_path, monkeypatch):
    path = tmp_path / "p.db"
    conn = sqlite3.connect(path)
    conn.execute(f"CREATE TABLE pitches ({', '.join(pull_statcast.TARGET_COLUMNS)}, "
                 "UNIQUE (game_id, at_bat_number, pitch_number))")
    conn.execute("CREATE TABLE ingested_dates (game_date TEXT PRIMARY KEY, rows_inserted, ingested_at)")
    conn.commit()
    monkeypatch.setattr(pull_statcast, "DB_PATH", str(path))
    return conn


def _pull_one_day(monkeypatch, answer):
    monkeypatch.setattr(pull_statcast, "statcast", lambda **kw: pd.DataFrame([answer]))
    return pull_statcast.run("2026-08-18", "2026-08-18")


def _count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


@pytest.mark.parametrize("change", [{"pitcher": None}, {"game_type": None}, {"plate_x": None}])
def test_a_chunk_without_a_core_column_is_not_saved(pitch_db, monkeypatch, change):
    result = _pull_one_day(monkeypatch, {**PITCH, **change})
    assert result["failures"] == 1 and _count(pitch_db, "pitches") == 0 and _count(pitch_db, "ingested_dates") == 0


def test_a_chunk_without_another_column_is_saved_and_read_again(pitch_db, monkeypatch):
    result = _pull_one_day(monkeypatch, PITCH)  # no arm_angle and the rest
    assert result["rows_inserted"] == 1 and "arm_angle" in result["missing_columns"]
    assert _count(pitch_db, "ingested_dates") == 0
    complete = {**dict.fromkeys(pull_statcast.COLUMN_MAP), **PITCH, "arm_angle": 40.0}
    assert _pull_one_day(monkeypatch, complete)["missing_columns"] == []
    assert pitch_db.execute("SELECT arm_angle FROM pitches").fetchone()[0] == 40.0
    assert _count(pitch_db, "ingested_dates") == 1


def _steps(monkeypatch, result):
    """_pull_steps with only the pitch step, returning `result` from the Statcast pull."""
    monkeypatch.setattr(pull_statcast, "run", lambda *a: result)
    monkeypatch.setattr(pull.pull_schedule, "runs", lambda label: label == "checking for new pitch data")
    for name in ("run_due", "reread_days"):
        monkeypatch.setattr(pull.transitions, name, lambda *a: None)
    monkeypatch.setattr(pull, "_record_pull_finished", lambda: None)
    monkeypatch.setattr(pull.cache, "clear_modules", lambda modules: None)


def test_pitches_that_arrived_are_counted_when_a_date_range_failed(monkeypatch):
    _steps(monkeypatch, {"rows_inserted": 500, "failures": 1, "missing_columns": []})
    assert pull._pull_steps(full_warmup=False, season=2026)[:2] == (False, 500)


def test_a_missing_column_is_reported_without_failing_the_pull(monkeypatch):
    _steps(monkeypatch, {"rows_inserted": 5, "failures": 0, "missing_columns": ["arm_angle"]})
    failed = []
    assert pull._pull_steps(full_warmup=False, season=2026, failed=failed)[:2] == (True, 5)
    assert "arm_angle" in failed[0]


def test_the_season_is_read_again_after_the_pitch_step(monkeypatch):
    season_calendar._cache.clear()
    on_record = [2026]
    monkeypatch.setattr(season_calendar, "latest_season_on_record", lambda: on_record[0])
    assert season_calendar.data_season() == 2026
    _steps(monkeypatch, {"rows_inserted": 300, "failures": 0, "missing_columns": []})
    on_record[0] = 2027  # the pull stored the first games
    pull._pull_steps(full_warmup=False, season=2026)
    assert season_calendar.data_season() == 2027
    season_calendar._cache.clear()


def test_problems_are_emailed_before_the_transitions_and_when_they_raise(monkeypatch):
    emails = []
    _steps(monkeypatch, {"rows_inserted": 5, "failures": 0, "missing_columns": ["arm_angle"]})
    monkeypatch.setattr(pull, "email_problem", emails.append)

    def broken(ok):
        assert len(emails) == 1  # the night's list is already out
        raise OSError("disk full")
    monkeypatch.setattr(pull.transitions, "run_due", broken)
    monkeypatch.setattr(pull.cache, "clear_current_season", lambda season: None)
    monkeypatch.setattr(pull.boxscore, "clear_cache", lambda: None)
    monkeypatch.setattr(stuff_model, "clear_cache", lambda season: None)
    monkeypatch.setattr(pull, "_precompute_tunneling_pairs", lambda season: None)
    monkeypatch.setattr(pull, "warm_cache_sync", lambda full=True: None)
    monkeypatch.setattr(pull.refresh_window, "end", lambda: None)
    pull._lock.acquire()
    pull._run(full_warmup=True)
    assert "disk full" in emails[1][0] and "arm_angle" in emails[1][1]


def test_one_bad_night_does_not_end_the_nightly_updates(monkeypatch):
    class Stop(BaseException):
        pass

    nights, emails = [], []

    def sleep(seconds):
        nights.append(seconds)
        if len(nights) == 3:
            raise Stop

    def rescore_due():
        raise ValueError("boom")
    monkeypatch.setattr(scheduler.time, "sleep", sleep)
    monkeypatch.setattr(pull, "rescore_due", rescore_due)
    monkeypatch.setattr(pull, "email_problem", emails.append)
    with pytest.raises(Stop):
        scheduler._daily_loop()
    assert len(emails) == 2 and "boom" in emails[0][0]


@pytest.mark.parametrize("pulled, url, pings", [(True, "https://monitor.test/x", 1), (False, "https://monitor.test/x", 0),
                                                (True, "", 0)])
def test_a_finished_rebuild_pings_the_monitor(tmp_path, monkeypatch, pulled, url, pings):
    sent = []

    def get(address, timeout):
        sent.append(address)
        raise OSError("monitor down")  # never breaks the night
    monkeypatch.setattr(pull.requests, "get", get)
    monkeypatch.setenv("HEARTBEAT_URL", url)
    monkeypatch.setattr(pull, "_REBUILD_PENDING_FILE", tmp_path / "rebuild_pending.json")
    monkeypatch.setattr(pull, "warm_cache_sync", lambda full=True: None)
    monkeypatch.setattr(pull.refresh_window, "end", lambda: None)
    pull._write_rebuild_pending(precompute_tunneling=False, pulled=pulled)
    pull._lock.acquire()
    pull._rebuild_after_restart(pull.rebuild_pending())
    assert len(sent) == pings and pull.get_status()["state"] == "done"
