"""The laptop copy of the live database (tools/maintenance/fetch_live_db.py), with a made-up Fly: a small folder
stands in for the volume. Nothing is contacted."""
import shutil
import sqlite3
import time
from types import SimpleNamespace

import pytest

from tools.maintenance import fetch_live_db as backup


@pytest.fixture
def fly(tmp_path, monkeypatch):
    volume, local = tmp_path / "volume", tmp_path / "copy"
    volume.mkdir()
    live = sqlite3.connect(volume / "mlb_data.db")  # left open, so the newest row is still in the log
    live.execute("PRAGMA journal_mode=WAL")
    live.execute("CREATE TABLE pitches (game_date TEXT)")
    live.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    live.execute("INSERT INTO pitches VALUES ('2027-04-02')")
    live.commit()
    state = SimpleNamespace(volume=volume, local=local, final=local / "mlb_data.db", cut_short=False, live=live)

    finished = time.time()

    def live_state():
        size = (volume / "mlb_data.db").stat().st_size
        return f'/data/mlb_data.db {size} 1\n0\n{{"finished_at": {finished}}}', "2027-04-02"

    def sftp(command, **kwargs):
        assert command[:4] == ["fly", "ssh", "sftp", "get"]
        source = volume / command[4].rsplit("/", 1)[1]
        data = source.read_bytes()
        with open(command[5], "wb") as out:
            out.write(data[:100] if state.cut_short else data)

    monkeypatch.setattr(backup, "live_state", live_state)
    monkeypatch.setattr(backup.subprocess, "run", sftp)
    monkeypatch.setattr(backup.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(backup, "LOCAL", local)
    monkeypatch.setattr(backup, "STAGE", local / "staging")
    monkeypatch.setattr(backup, "FINAL", state.final)
    yield state
    live.close()


def _rows(path):
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT game_date FROM pitches").fetchall()
    finally:
        conn.close()


def test_the_copy_holds_what_was_still_in_the_log(fly):
    backup.main()
    assert _rows(fly.final) == [("2027-04-02",)]
    assert not (fly.local / "staging").exists()


def test_a_log_left_by_the_old_copy_is_not_applied_to_the_new_one(fly, tmp_path):
    fly.local.mkdir()
    old = sqlite3.connect(tmp_path / "old.db")
    old.execute("PRAGMA journal_mode=WAL")
    old.execute("CREATE TABLE pitches (game_date TEXT)")
    old.execute("INSERT INTO pitches VALUES ('2026-01-01')")
    old.commit()
    for suffix in ("", "-wal"):  # as an app stopped without closing leaves them
        shutil.copy(f"{tmp_path / 'old.db'}{suffix}", f"{fly.final}{suffix}")
    old.close()
    backup.main()
    assert _rows(fly.final) == [("2027-04-02",)]


def test_a_cut_short_download_leaves_the_old_copy(fly):
    fly.local.mkdir()
    fly.final.write_text("the old copy")
    fly.cut_short = True
    with pytest.raises(SystemExit):
        backup.main()
    assert fly.final.read_text() == "the old copy"
