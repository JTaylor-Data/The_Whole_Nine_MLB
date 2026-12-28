"""
Automatic daily data refresh - runs the full pull + cache-warm pipeline
once at server startup and again every day at DAILY_REFRESH_HOUR (America/Toronto),
so the site is current without anyone needing to click
"Refresh data" and wait on it. That manual button still exists (see
api/pull.py) as an on-demand fallback for "I want this exact second," but
the schedule is the primary mechanism now - clicking through a ~30-70s
wait every session was the actual complaint that led here.

Both triggers use full_warmup=True (see pull.start_pull's docstring) -
nobody's watching a 2am or startup refresh finish, so it's worth fully
warming every percentile split rather than optimizing for someone staring
at a button, which is what full_warmup=False (the button's default) is for.

On Sundays in the regular season the same night also rescores the current season's models, while the site is
closed (see pull.rescore_due).
"""
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

log = logging.getLogger("scheduler")

from api import pull, refresh_window

SCHEDULE_TZ = ZoneInfo("America/Toronto")

DAILY_REFRESH_HOUR = 4  # 4:00 AM Toronto - the previous day's games have finished
                        # and their Statcast data has settled.


def _next_daily_run():
    now = datetime.now(SCHEDULE_TZ)
    target = now.replace(hour=DAILY_REFRESH_HOUR, minute=0, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target


def _seconds_between(now, target):
    return (target.astimezone(timezone.utc) - now.astimezone(timezone.utc)).total_seconds()


def _seconds_until_next_run():
    now = datetime.now(SCHEDULE_TZ)
    return _seconds_between(now, _next_daily_run())


def _wait_for_pull_to_finish(poll_seconds=5):
    while pull.get_status()["state"] == "running":
        time.sleep(poll_seconds)


def _daily_loop():
    while True:
        time.sleep(_seconds_until_next_run())
        # restart_after: once the pull is saved the app restarts and rebuilds in a fresh process
        # (see pull._REBUILD_PENDING_FILE), so this loop normally ends here and starts again at boot.
        kind = refresh_window.WEEKLY if pull.rescore_due() else refresh_window.NIGHTLY
        # Not started when a pull is already running: that one has its own "refreshing" screen, left alone here.
        if pull.start_pull(full_warmup=True, restart_after=True):
            refresh_window.begin(kind)  # visitors see the "refreshing" screen until the rebuild finishes
        _wait_for_pull_to_finish()


def start():
    """Kicks off an immediate startup refresh plus the recurring daily
    schedule, both in background threads - the app starts
    accepting requests right away regardless (any request that lands before
    the startup refresh finishes just recomputes/caches on demand, same as
    any other cold-cache request on this site).

    If a pull finished very recently (see RESTART_PULL_SKIP_WINDOW_SECONDS),
    this is treated as a restart (crash/redeploy), not a genuinely stale
    boot: skip the pull and just re-warm from whatever's already in the DB.
    Without this, a crash-loop (OOM-killed mid-warmup, say) would repeat
    the same pull + cache-clear + rebuild on every single restart. A
    restart after a longer gap (a real stale deploy) still pulls fresh
    data as before - this only guards against *immediate* repeats.
    """
    if os.environ.get("SKIP_WARMUP") == "1":
        log.info("SKIP_WARMUP=1 - scheduler and warm-up not started")
        return
    last_finished = pull.last_pull_finished_at()
    pending = pull.rebuild_pending()
    if pending is not None and time.time() - pending["written_at"] < pull.RESTART_PULL_SKIP_WINDOW_SECONDS:
        # The scheduled run finished its pull and restarted the app to rebuild here, in a fresh process.
        pull.start_rebuild_after_restart(pending)
    elif last_finished is not None and (time.time() - last_finished) < pull.RESTART_PULL_SKIP_WINDOW_SECONDS:
        age = time.time() - last_finished
        log.info(
            "last pull finished %.0fs ago (< %.0fs) - treating this as a restart, "
            "skipping the pull and warming from existing data only",
            age, pull.RESTART_PULL_SKIP_WINDOW_SECONDS,
        )
        refresh_window.begin_restart(pulls=False)
        from api.warmup import warm_cache_background
        warm_cache_background(then=refresh_window.end)
    else:
        refresh_window.begin_restart(pulls=True)  # pull._run closes it
        # A note older than the window is stale: this boot pulls and rebuilds everything anyway.
        if pending is not None:
            pull.clear_rebuild_pending()
        pull.start_pull(full_warmup=True)
    log.info("daily refresh scheduled for %s (America/Toronto)", _next_daily_run().isoformat())
    threading.Thread(target=_daily_loop, daemon=True).start()
