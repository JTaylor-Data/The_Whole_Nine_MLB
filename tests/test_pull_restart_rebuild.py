"""The scheduled run restarts the app after saving its pull, and the boot rebuilds in a fresh process."""
import datetime
import os
import time

import pytest

from api import pull, refresh_window, scheduler


class _Exited(Exception):
    pass


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(pull, "_REBUILD_PENDING_FILE", tmp_path / "rebuild_pending.json")
    monkeypatch.setattr(pull, "_PULL_STATE_FILE", tmp_path / "pull_state.json")
    monkeypatch.setattr(pull, "LIVE_DIR", tmp_path)
    calls = []
    monkeypatch.setattr(pull, "warm_cache_sync", lambda full=True: calls.append(("warm", full)))
    monkeypatch.setattr(pull, "_precompute_tunneling_pairs", lambda season: calls.append(("precompute", season)))

    def fake_exit(code):
        calls.append(("exit", code))
        raise _Exited

    monkeypatch.setattr(pull.os, "_exit", fake_exit)
    monkeypatch.setattr(pull.logging, "shutdown", lambda: None)
    monkeypatch.setattr(pull.pull_schedule, "in_season", lambda today=None: True)  # winter and spring: tests below
    # These clear in-memory caches only; nothing to check about them here.
    monkeypatch.setattr(pull.cache, "clear_current_season", lambda season: None)
    monkeypatch.setattr(pull.boxscore, "clear_cache", lambda: None)
    return calls


def _fake_pull(monkeypatch, succeeded, new_pitches):
    def steps(full_warmup, season, failed):
        if succeeded:
            pull._record_pull_finished()
        return succeeded, new_pitches, "summary"
    monkeypatch.setattr(pull, "_pull_steps", steps)


def _run(full_warmup, restart_after):
    pull._lock.acquire()
    try:
        pull._run(full_warmup, restart_after)
    except _Exited:
        pull._lock.release()


def test_scheduled_run_saves_then_restarts_without_rebuilding(state, monkeypatch):
    _fake_pull(monkeypatch, succeeded=True, new_pitches=1200)
    _run(full_warmup=True, restart_after=True)
    assert state == [("exit", pull.RESTART_EXIT_CODE)]
    assert pull.rebuild_pending()["precompute_tunneling"] is True
    assert pull.last_pull_finished_at() is not None


def test_no_new_pitches_restarts_without_precompute(state, monkeypatch):
    _fake_pull(monkeypatch, succeeded=True, new_pitches=0)
    _run(full_warmup=True, restart_after=True)
    assert pull.rebuild_pending()["precompute_tunneling"] is False


def test_winter_night_with_nothing_new_still_restarts_and_rebuilds(state, monkeypatch):
    # Cached entries last a day, so a night without a rebuild would leave the player pages cold.
    monkeypatch.setattr(pull.pull_schedule, "in_season", lambda today=None: False)
    _fake_pull(monkeypatch, succeeded=True, new_pitches=0)
    _run(full_warmup=True, restart_after=True)
    assert pull.rebuild_pending()["precompute_tunneling"] is False


def test_winter_night_with_new_pitches_restarts(state, monkeypatch):
    monkeypatch.setattr(pull.pull_schedule, "in_season", lambda today=None: False)
    _fake_pull(monkeypatch, succeeded=True, new_pitches=40)
    _run(full_warmup=True, restart_after=True)
    assert pull.rebuild_pending()["precompute_tunneling"] is True


def test_failed_pull_also_rebuilds_in_a_fresh_process(state, monkeypatch):
    # Yesterday's cached pages expire minutes later, so they are rebuilt from the stored data; no second pull.
    pull._PULL_STATE_FILE.write_text('{"finished_at": %f}' % (time.time() - 24 * 3600))
    _fake_pull(monkeypatch, succeeded=False, new_pitches=0)
    _run(full_warmup=True, restart_after=True)
    assert state == [("exit", pull.RESTART_EXIT_CODE)]
    assert [s[0] for s in _boot(monkeypatch)] == ["rebuild"]


def test_unwritable_note_rebuilds_in_place(state, monkeypatch):
    _fake_pull(monkeypatch, succeeded=True, new_pitches=0)

    def cannot_write(precompute_tunneling, rescore):
        raise OSError("disk full")
    monkeypatch.setattr(pull, "_write_rebuild_pending", cannot_write)
    _run(full_warmup=True, restart_after=True)
    assert ("exit", pull.RESTART_EXIT_CODE) not in state
    assert ("warm", True) in state


def test_boot_and_manual_pulls_never_restart(state, monkeypatch):
    _fake_pull(monkeypatch, succeeded=True, new_pitches=500)
    _run(full_warmup=True, restart_after=False)
    _run(full_warmup=False, restart_after=False)
    assert all(c[0] != "exit" for c in state)
    assert pull.rebuild_pending() is None


def _boot(monkeypatch, now=None):
    """Starts the scheduler (at `now`, Toronto time) and returns what it set off."""
    started = []
    if now is not None:
        monkeypatch.setattr(scheduler, "datetime", type("Clock", (datetime.datetime,), {"now": classmethod(lambda cls, tz: now)}))
    monkeypatch.delenv("SKIP_WARMUP", raising=False)
    monkeypatch.setattr(scheduler.threading, "Thread", lambda *a, **kw: type("T", (), {"start": lambda self: None})())
    monkeypatch.setattr(pull, "start_pull", lambda **kw: started.append(("pull", kw)))
    monkeypatch.setattr(pull, "start_rebuild_after_restart", lambda pending: started.append(("rebuild", pending)))
    import api.warmup
    monkeypatch.setattr(api.warmup, "warm_cache_background", lambda then=None: started.append(("warm", None)))
    scheduler.start()
    return started


def test_boot_after_scheduled_restart_runs_the_pending_rebuild(state, monkeypatch):
    pull._record_pull_finished()
    pull._write_rebuild_pending(precompute_tunneling=True)
    started = _boot(monkeypatch)
    assert [s[0] for s in started] == ["rebuild"]
    assert started[0][1]["precompute_tunneling"] is True


def test_boot_after_a_crash_just_warms(state, monkeypatch):
    pull._record_pull_finished()
    assert [s[0] for s in _boot(monkeypatch)] == ["warm"]


def _toronto(day, hour, minute=0):
    return datetime.datetime(2027, 6, day, hour, minute, tzinfo=scheduler.SCHEDULE_TZ)


@pytest.mark.parametrize("finished, booted, expected", [
    (_toronto(7, 4, 10), _toronto(7, 21), "warm"),       # a deploy the same evening
    (_toronto(7, 4, 10), _toronto(8, 3, 55), "warm"),    # just before the next run, which pulls by itself
    (_toronto(7, 4, 10), _toronto(8, 4, 2), "pull"),     # down at 4 AM: made up
    (_toronto(6, 4, 10), _toronto(7, 12), "pull"),       # last night's pull failed
    (_toronto(7, 13), _toronto(7, 21), "warm"),          # "Refresh data" was clicked in between
])
def test_a_deploy_pulls_only_when_the_4_am_run_is_missing(state, monkeypatch, finished, booted, expected):
    pull._PULL_STATE_FILE.write_text('{"finished_at": %f}' % finished.timestamp())
    assert [s[0] for s in _boot(monkeypatch, booted)] == [expected]


def test_a_rebuild_that_did_not_finish_is_finished_by_the_next_deploy(state, monkeypatch):
    pull._PULL_STATE_FILE.write_text('{"finished_at": %f}' % _toronto(7, 4, 10).timestamp())
    pull._REBUILD_PENDING_FILE.write_text('{"written_at": %f}' % _toronto(7, 4, 10).timestamp())
    assert [s[0] for s in _boot(monkeypatch, _toronto(7, 21))] == ["rebuild"]


def test_stale_note_is_dropped_and_boot_pulls(state, monkeypatch):
    pull._PULL_STATE_FILE.write_text('{"finished_at": %f}' % _toronto(6, 4, 10).timestamp())
    pull._REBUILD_PENDING_FILE.write_text('{"written_at": %f}' % _toronto(6, 4, 10).timestamp())
    started = _boot(monkeypatch, _toronto(7, 21))
    assert [s[0] for s in started] == ["pull"]
    assert pull.rebuild_pending() is None


def test_rebuild_runs_precompute_then_warm_and_clears_the_note(state):
    pull._write_rebuild_pending(precompute_tunneling=True)
    pull._lock.acquire()
    pull._rebuild_after_restart(pull.rebuild_pending())
    assert state == [("precompute", pull.CURRENT_SEASON), ("warm", True)]
    assert pull.rebuild_pending() is None
    assert not pull._lock.locked()


def test_crash_during_warm_does_not_repeat_precompute(state, monkeypatch):
    pull._write_rebuild_pending(precompute_tunneling=True)

    def boom(full=True):
        raise MemoryError
    monkeypatch.setattr(pull, "warm_cache_sync", boom)
    pull._lock.acquire()
    pull._rebuild_after_restart(pull.rebuild_pending())
    # The note stays (the next boot retries the warm-up) but no longer asks for the precompute.
    assert pull.rebuild_pending()["precompute_tunneling"] is False
    assert not pull._lock.locked()


SUNDAY, MONDAY = datetime.date(2027, 6, 6), datetime.date(2027, 6, 7)


LAST_DAY, DAY_AFTER = datetime.date(2027, 9, 26), datetime.date(2027, 9, 27)


@pytest.mark.parametrize("day, phase, last, due", [
    (SUNDAY, "REGULAR_SEASON", datetime.date(2027, 5, 30), True),
    (MONDAY, "REGULAR_SEASON", SUNDAY, False),
    (MONDAY, "REGULAR_SEASON", datetime.date(2027, 5, 30), True),  # Sunday's was missed
    (MONDAY, "REGULAR_SEASON", None, True),  # a new season's first scores
    (DAY_AFTER, "POSTSEASON", LAST_DAY, True),  # the season's last games
    (datetime.date(2027, 9, 28), "POSTSEASON", DAY_AFTER, False),
    (SUNDAY, "WINTER", None, False), (SUNDAY, "SPRING", None, False),
])
def test_when_models_are_rescored(state, monkeypatch, tmp_path, day, phase, last, due):
    monkeypatch.setattr(pull, "date", type("Day", (datetime.date,), {"today": classmethod(lambda cls: day)}))
    monkeypatch.setattr(pull.season_calendar, "data_season", lambda: 2027)
    monkeypatch.setattr(pull.pull_schedule, "in_season", lambda today=None: phase in ("REGULAR_SEASON", "POSTSEASON"))
    monkeypatch.setenv("FORCE_SEASON_PHASE", phase)
    if last:
        for name in pull.RESCORED_WEEKLY:
            path = tmp_path / f"{name}_2027.parquet"
            path.touch()
            os.utime(path, (time.mktime(last.timetuple()),) * 2)
    _fake_pull(monkeypatch, succeeded=True, new_pitches=1200)
    _run(full_warmup=True, restart_after=True)
    assert pull.rebuild_pending()["rescore"] is due


def test_opening_night_fills_the_new_season(monkeypatch):
    seasons = {}
    monkeypatch.setattr(pull, "_step", lambda label, fn, failed, due=False: seasons.setdefault(label, fn) and None)
    monkeypatch.setattr(pull, "_prospects_due", lambda season: season == 2027)
    monkeypatch.setattr(pull.season_calendar, "latest_season_on_record", lambda: 2027)
    monkeypatch.setattr(pull.transitions, "run_due", lambda ok: None)
    monkeypatch.setattr(pull.cache, "clear_modules", lambda modules: None)
    monkeypatch.setattr(pull, "_email_problems", lambda *a: None)
    pull._pull_steps(full_warmup=True, season=2026)
    for label, module in (("updating team stats", pull.pull_team_stats), ("updating WAR and season stats", pull.pull_season_stats)):
        monkeypatch.setattr(module, "run", lambda season, *a: season)
        assert seasons[label]() == 2027
    assert "updating prospect rankings + scouting" in seasons


def test_rescore_runs_before_the_warm_up_with_the_site_closed_and_only_once(state, monkeypatch, tmp_path):
    monkeypatch.setattr(refresh_window, "_WINDOW_FILE", tmp_path / "refresh_window.json")
    monkeypatch.setattr(refresh_window, "_HISTORY_FILES", {refresh_window.WEEKLY: tmp_path / "weekly.json"})
    refresh_window.begin(refresh_window.WEEKLY)

    def rescore(season):
        state.append(("rescore", season, refresh_window.active() is not None, pull.rebuild_pending()["rescore"]))
    monkeypatch.setattr(pull, "_rescore", rescore)
    pull._write_rebuild_pending(precompute_tunneling=True, rescore=True)
    pull._lock.acquire()
    pull._rebuild_after_restart(pull.rebuild_pending())
    # Closed while it runs, and already marked done, so a crash in it cannot repeat it at every start.
    assert state == [("precompute", pull.CURRENT_SEASON), ("rescore", pull.CURRENT_SEASON, True, False), ("warm", True)]
    assert refresh_window.active() is None
