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

Weekly rescore
--------------
Every Sunday at 5:00 AM America/Toronto the score cache is refreshed: tools/maintenance/rescore_models.py
is run for the current season (past seasons are static and never need a rescore).
The new score files go next to the database (analytics/score_parquet_cache.py), so they survive the nightly
restart. The job then clears the model caches and rewarms them.
"""
import logging
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger("scheduler")

from api import pull, refresh_window
from config import season_calendar

SCHEDULE_TZ = ZoneInfo("America/Toronto")

DAILY_REFRESH_HOUR = 4  # 4:00 AM Toronto - the previous day's games have finished
                        # and their Statcast data has settled.

WEEKLY_RESCORE_WEEKDAY = 6   # Sunday (0=Monday, 6=Sunday)
WEEKLY_RESCORE_HOUR    = 5   # 5:00 AM Toronto - moved from 4 so it doesn't
                             # run alongside the 4:00 daily refresh on Sundays

ROOT = Path(__file__).resolve().parent.parent
RESCORE_TIMEOUT_SECONDS = 3 * 3600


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


def _seconds_until_next_sunday_rescore():
    """Seconds until next Sunday 5 AM Toronto."""
    now = datetime.now(SCHEDULE_TZ)
    days_until_sunday = (WEEKLY_RESCORE_WEEKDAY - now.weekday()) % 7
    # If today is Sunday but we've already passed the rescore hour, aim for NEXT Sunday.
    if days_until_sunday == 0 and now.hour >= WEEKLY_RESCORE_HOUR:
        days_until_sunday = 7
    target = (now + timedelta(days=days_until_sunday)).replace(
        hour=WEEKLY_RESCORE_HOUR, minute=0, second=0, microsecond=0
    )
    return max(0.0, _seconds_between(now, target))


def _wait_for_pull_to_finish(poll_seconds=5):
    while pull.get_status()["state"] == "running":
        time.sleep(poll_seconds)


def _run_rescore(season: int):
    """Run tools/maintenance/rescore_models.py for the current season in a subprocess."""
    script = ROOT / "tools" / "maintenance" / "rescore_models.py"
    if not script.exists():
        log.warning("rescore script not found at %s, skipping", script)
        return
    try:
        log.info("starting weekly rescore for season %s...", season)
        result = subprocess.run(
            [sys.executable, str(script), "--season", str(season), "--model", "all"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(ROOT),
            timeout=RESCORE_TIMEOUT_SECONDS, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        if result.returncode != 0:
            log.error("weekly rescore failed (exit %s):\n%s", result.returncode, result.stderr[-2000:])
            pull.email_problem([f"Weekly model rescore: {result.stderr.strip()[-600:] or 'stopped, probably out of memory'}"])
        # Each model saves its own file, so one failing does not hold back the others.
        if "saved" in result.stdout:
            log.info("weekly rescore:\n%s", result.stdout[-2000:])
            # The player-page tables (Stuff+, Location+, Tunneling+ and everything derived from them) are
            # cached on top of the raw predictions, so they must go too or the new scores would only appear
            # after the next pull with new pitches. The warm-up below rebuilds them.
            try:
                from api import cache as _api_cache
                from config.model_policy import CURRENT_SEASON as _SEASON
                _api_cache.clear_current_season(_SEASON)
            except Exception:
                log.exception("clearing the player-page caches after the rescore failed")
            # Invalidate model raw-predictions caches so next warmup/request
            # picks up the newly written parquets.
            try:
                from analytics.stuff_model import _raw_predictions_cache, clear_cache as stuff_clear
                stuff_clear()
            except Exception:
                pass
            try:
                from analytics.tunneling_v2_model import _cache as tun_cache
                tun_cache.clear()
            except Exception:
                pass
            try:
                from analytics.location_v3_model import _cache as loc_cache
                loc_cache.clear()
            except Exception:
                pass
            # Trigger a background warmup so the fresh parquets are hot
            # before the next user request arrives.
            from api.warmup import warm_cache_background
            warm_cache_background()
    except Exception as e:
        log.error("weekly rescore exception: %s", e)
        pull.email_problem([f"Weekly model rescore: {type(e).__name__}: {e}"])


def _daily_loop():
    while True:
        time.sleep(_seconds_until_next_run())
        # restart_after: once the pull is saved the app restarts and rebuilds in a fresh process
        # (see pull._REBUILD_PENDING_FILE), so this loop normally ends here and starts again at boot.
        refresh_window.begin(refresh_window.NIGHTLY)  # visitors see the "refreshing" screen until the rebuild finishes
        if not pull.start_pull(full_warmup=True, restart_after=True):
            refresh_window.clear()
        _wait_for_pull_to_finish()


def _weekly_rescore_loop():
    """Background thread that fires the rescore script every Sunday at 4 AM.
    Gated on the regular season - skipped in the postseason, spring and winter
    (postseason pitch data doesn't affect historical parquets; offseason has no
    new pitches; only the current regular season accumulates pitches week-to-week)."""
    while True:
        time.sleep(_seconds_until_next_sunday_rescore())
        if season_calendar.phase() != season_calendar.REGULAR_SEASON:
            log.info("weekly rescore skipped: phase is %s (only runs during the regular season)", season_calendar.phase())
            time.sleep(3600)
            continue
        from api.warmup import CURRENT_SEASON
        _run_rescore(CURRENT_SEASON)
        # After firing, sleep at least 1 hour before re-checking so we don't
        # re-trigger immediately (the next _seconds_until_next_sunday_rescore
        # call will be safe after the rescore has advanced past the 4 AM window).
        time.sleep(3600)


def start():
    """Kicks off an immediate startup refresh plus the recurring daily
    schedule and weekly rescore, all in background threads - the app starts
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
    if last_finished is not None and (time.time() - last_finished) < pull.RESTART_PULL_SKIP_WINDOW_SECONDS:
        age = time.time() - last_finished
        log.info(
            "last pull finished %.0fs ago (< %.0fs) - treating this as a restart, "
            "skipping the pull and warming from existing data only",
            age, pull.RESTART_PULL_SKIP_WINDOW_SECONDS,
        )
        if pending is not None:
            # The scheduled run saved its pull and restarted the app to rebuild here, in a fresh process.
            pull.start_rebuild_after_restart(pending)
        else:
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
    threading.Thread(target=_weekly_rescore_loop, daemon=True).start()
