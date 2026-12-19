"""The nightly "back by ..." screen (api/refresh_window.py): it opens, closes and can never stick."""
import json
import time

import pytest

from api import pull, refresh_window as rw, scheduler


@pytest.fixture(autouse=True)
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(rw, "_WINDOW_FILE", tmp_path / "refresh_window.json")
    monkeypatch.setattr(rw, "_HISTORY_FILE", tmp_path / "refresh_history.json")


def _started(seconds_ago):
    rw._WINDOW_FILE.write_text(json.dumps({"started": time.time() - seconds_ago}))


def test_open_then_end_records_the_length():
    assert rw.active() is None
    _started(600)
    assert rw.active() is not None
    rw.end()
    assert rw.active() is None
    assert json.loads(rw._HISTORY_FILE.read_text()) == [pytest.approx(600, abs=2)]


def test_estimate_is_the_typical_run_and_never_in_the_past():
    rw._HISTORY_FILE.write_text("[500, 700, 5000]")
    _started(60)
    assert rw.active() == pytest.approx(time.time() - 60 + 700, abs=2)
    _started(900)  # running late
    assert rw.active() == pytest.approx(time.time() + 120, abs=2)


def test_old_or_broken_window_shows_the_site():
    _started(rw.MAX_WINDOW_SECONDS + 1)
    assert rw.active() is None
    rw._WINDOW_FILE.write_text("not json")
    assert rw.active() is None


def test_end_without_a_window_records_nothing():
    rw.end()  # manual refreshes and boots
    assert not rw._HISTORY_FILE.exists()


@pytest.mark.parametrize("finished_ago, pending, stays_open", [
    (60, {"precompute_tunneling": False}, True),  # the restart inside the nightly run
    (60, None, False),                            # crash or deploy
    (3 * 3600, None, False),                      # boot that pulls
])
def test_boot_keeps_the_screen_only_for_a_pending_rebuild(monkeypatch, finished_ago, pending, stays_open):
    monkeypatch.delenv("SKIP_WARMUP", raising=False)
    monkeypatch.setattr(pull, "last_pull_finished_at", lambda: time.time() - finished_ago)
    monkeypatch.setattr(pull, "rebuild_pending", lambda: pending)
    monkeypatch.setattr(pull, "start_pull", lambda **kw: True)
    monkeypatch.setattr(pull, "start_rebuild_after_restart", lambda note: True)
    monkeypatch.setattr("api.warmup.warm_cache_background", lambda: None)
    monkeypatch.setattr(scheduler.threading, "Thread", lambda *a, **kw: type("T", (), {"start": lambda self: None})())
    _started(60)
    scheduler.start()
    assert (rw.active() is not None) is stays_open
