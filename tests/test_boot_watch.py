"""The boot watch: an email when the app crashed, the warm-up failed, or the warm-up never finished."""
import json

import pytest

from api import boot_watch, visits, warmup


@pytest.fixture
def watch(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(boot_watch, "STATE_FILE", tmp_path / "boot_watch.json")
    monkeypatch.setattr(visits, "ENABLED", True)
    monkeypatch.setattr(visits, "_send", lambda subject, text: sent.append((subject, text)))
    monkeypatch.delenv("SKIP_WARMUP", raising=False)
    monkeypatch.setattr(boot_watch.threading, "Timer", lambda *a, **k: type("T", (), {"daemon": False, "start": lambda self: None})())
    boot_watch._warm_finished.clear()
    return sent


def test_first_start_and_clean_restarts_send_nothing(watch):
    boot_watch.start()
    assert watch == []
    boot_watch.clean_exit()
    boot_watch.start()
    assert watch == []


def test_start_after_an_unclean_stop_emails(watch):
    boot_watch.start()
    boot_watch.start()  # the first run never marked a clean exit
    assert len(watch) == 1 and "crash" in watch[0][1]


def test_failed_warm_up_steps_are_listed(watch):
    boot_watch.warm_finished([])
    assert watch == []
    boot_watch.warm_finished(["other_pages", "models_and_leaderboards"])
    assert "other_pages" in watch[0][1] and "models_and_leaderboards" in watch[0][1]


def test_a_warm_up_that_raises_emails(watch):
    boot_watch.warm_failed(RuntimeError("database is locked"))
    assert "database is locked" in watch[0][1]


def test_still_warming_after_the_limit_emails_only_if_not_finished(watch):
    boot_watch._slow_start(boot_watch.SLOW_START_SECONDS)
    assert len(watch) == 1
    boot_watch._write(last_email=0)
    boot_watch._warm_finished.set()
    boot_watch._slow_start(boot_watch.SLOW_START_SECONDS)
    assert len(watch) == 1


def test_emails_are_spaced_out(watch):
    boot_watch.warm_failed(RuntimeError("a"))
    boot_watch.warm_failed(RuntimeError("b"))
    assert len(watch) == 1
    state = json.loads(boot_watch.STATE_FILE.read_text())
    boot_watch._write(last_email=state["last_email"] - boot_watch.EMAIL_GAP_SECONDS - 1)
    boot_watch.warm_failed(RuntimeError("c"))
    assert len(watch) == 2


def test_nothing_is_sent_when_email_is_not_set_up(watch, monkeypatch):
    monkeypatch.setattr(visits, "ENABLED", False)
    boot_watch.warm_failed(RuntimeError("x"))
    assert watch == []


def test_warm_cache_sync_reports_to_the_watch(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(warmup, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(warmup.boot_watch, "warm_finished", lambda failed: seen.append(("done", failed)))
    monkeypatch.setattr(warmup.boot_watch, "warm_failed", lambda e: seen.append(("failed", str(e))))
    monkeypatch.setattr(warmup, "_warm", lambda conn, full: ["other_pages"])
    warmup.warm_cache_sync(full=True)
    warmup.warm_cache_sync(full=False)  # a manual refresh click is not a boot
    monkeypatch.setattr(warmup, "_warm", lambda conn, full: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        warmup.warm_cache_sync(full=True)
    assert seen == [("done", ["other_pages"]), ("failed", "boom")]


def test_the_sunday_rescore_gets_a_longer_limit(watch, monkeypatch):
    limits = []
    monkeypatch.setattr(boot_watch.threading, "Timer",
                        lambda limit, fn, args: limits.append(limit) or type("T", (), {"start": lambda self: None})())
    for rescoring in (False, True):
        monkeypatch.setattr(boot_watch.refresh_window, "rescoring", lambda: rescoring)
        boot_watch.start()
    assert limits == [boot_watch.SLOW_START_SECONDS, boot_watch.SLOW_RESCORE_START_SECONDS]
