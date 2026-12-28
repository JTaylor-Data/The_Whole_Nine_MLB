"""The "back by ..." screens (api/refresh_window.py): they open, close and can never stick."""
import json
import time
from datetime import datetime, timedelta, timezone

import pytest

from api import pull, refresh_window as rw, scheduler


@pytest.fixture(autouse=True)
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(rw, "_WINDOW_FILE", tmp_path / "refresh_window.json")
    monkeypatch.setattr(rw, "_HISTORY_FILES", {kind: tmp_path / f"{kind}.json" for kind in rw._HISTORY_FILES})
    monkeypatch.setenv("FLY_APP_NAME", "test")


def _started(seconds_ago, kind=rw.NIGHTLY):
    rw._WINDOW_FILE.write_text(json.dumps({"started": time.time() - seconds_ago, "kind": kind}))


def test_open_then_end_records_the_length():
    assert rw.active() is None
    _started(600)
    assert rw.active() is not None
    rw.end()
    assert rw.active() is None
    assert json.loads(rw._HISTORY_FILES[rw.NIGHTLY].read_text()) == [pytest.approx(600, abs=2)]


def test_estimate_is_the_typical_run_and_never_in_the_past():
    rw._HISTORY_FILES[rw.NIGHTLY].write_text("[500, 700, 5000]")
    _started(60)
    assert rw.active() == (rw.NIGHTLY, pytest.approx(time.time() - 60 + 700, abs=2))
    _started(900)  # running late
    assert rw.active()[1] == pytest.approx(time.time() + 120, abs=2)


def test_restart_estimate_is_the_average_plus_a_minute():
    rw._HISTORY_FILES[rw.RESTART].write_text("[200, 220, 270]")
    _started(10, rw.RESTART)
    assert rw.active() == (rw.RESTART, pytest.approx(time.time() - 10 + 230 + 60, abs=2))


def test_old_or_broken_window_shows_the_site():
    for kind, limit in rw.MAX_WINDOW_SECONDS.items():
        _started(limit + 1, kind)
        assert rw.active() is None
    rw._WINDOW_FILE.write_text("not json")
    assert rw.active() is None


def test_end_without_a_window_records_nothing():
    rw.end()  # manual refreshes and boots
    assert not any(f.exists() for f in rw._HISTORY_FILES.values())


def _boot(monkeypatch, finished_ago, pending=None):
    """Runs scheduler.start(); returns what it would call once the warm-up is done."""
    done = []
    monkeypatch.delenv("SKIP_WARMUP", raising=False)
    monkeypatch.setattr(scheduler, "_last_daily_run", lambda: datetime.now(timezone.utc) - timedelta(hours=12))
    monkeypatch.setattr(pull, "last_pull_finished_at", lambda: time.time() - finished_ago)
    monkeypatch.setattr(pull, "rebuild_pending", lambda: pending)
    monkeypatch.setattr(pull, "start_pull", lambda **kw: True)
    monkeypatch.setattr(pull, "start_rebuild_after_restart", lambda note: True)
    monkeypatch.setattr("api.warmup.warm_cache_background", lambda then=None: done.append(then))
    monkeypatch.setattr(scheduler.threading, "Thread", lambda *a, **kw: type("T", (), {"start": lambda self: None})())
    scheduler.start()
    return done


def test_restart_inside_the_nightly_run_keeps_the_nightly_screen(monkeypatch):
    _started(60)
    _boot(monkeypatch, 60, pending={"written_at": time.time(), "precompute_tunneling": False})
    assert rw.active()[0] == rw.NIGHTLY


@pytest.mark.parametrize("finished_ago, kind", [(60, rw.RESTART), (25 * 3600, rw.RESTART_PULL)])
def test_deploy_shows_the_maintenance_screen(monkeypatch, finished_ago, kind):
    done = _boot(monkeypatch, finished_ago)
    assert rw.active()[0] == kind
    if done:
        done[0]()
        assert rw.active() is None


def test_crash_loop_does_not_extend_the_closure(monkeypatch):
    _started(rw.MAX_WINDOW_SECONDS[rw.RESTART] - 5, rw.RESTART)
    _boot(monkeypatch, 60)
    assert rw.active() is not None
    _started(rw.MAX_WINDOW_SECONDS[rw.RESTART] + 5, rw.RESTART)
    _boot(monkeypatch, 60)
    assert rw.active() is None


def test_no_screen_on_a_local_run(monkeypatch):
    monkeypatch.delenv("FLY_APP_NAME")
    _boot(monkeypatch, 60)
    assert rw.active() is None
