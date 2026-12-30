"""
Data refresh pipeline - rebuilt from scratch (previous version's button
reportedly still didn't work reliably for the user, and was slow on top of
that). Two ways this gets triggered, both funnel through the exact same
`_run()`:

- Automatically, every day at 4 AM (api/scheduler.py; a start of the app
  makes up a missed night) - the primary mechanism now. The user shouldn't need to click anything
  for the site to stay current.
- The nav's "Refresh data" button (POST /api/admin/pull-data) - a manual
  "check right now" for when someone doesn't want to wait for the schedule.

There is deliberately no separate "fast" vs "full" pull mode anymore. The
previous version tried to make the button fast by only checking a recent
date window, which is exactly the kind of shortcut that can silently miss
a real gap. Instead:
  - pull_statcast.py's own `ingested_dates` skip-list means checking the
    ENTIRE season history on every single call costs almost nothing when
    everything's already covered (a few thousand cheap set lookups) - so
    every call here checks the full history, not a shortcut window.
  - pull_players_games.py's get_distinct_player_ids/get_distinct_games are
    gap-aware (recent activity UNION anything ever missing entirely), so
    a normal run stays fast (network calls only for what's actually new or
    genuinely never-seen) without needing a separate "full rescan" mode
    to catch real gaps.
The only thing that still varies by trigger is how thoroughly the display
cache gets rewarmed afterward (`full_warmup`) - see warmup.py's docstring -
since that's a pure UI-responsiveness tradeoff, not a data-correctness one.
"""
import logging
import os
import sqlite3
import json
import subprocess
import sys
import threading
import time
import traceback
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

log = logging.getLogger("refresh")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pulls.daily import pull_players_games
from pulls.daily import pull_birth_dates, pull_player_body
from pulls.daily import pull_awards
from pulls.daily import pull_injuries
from pulls.daily import pull_season_stats
from pulls.daily import pull_team_moves
from pulls.daily import pull_team_stats
from pulls.daily import pull_remaining_schedule
from api import boot_watch, refresh_window  # boot watch: unplug here
from analytics import boxscore
from analytics.qualified_players import refresh_season as _refresh_search_list

from api import cache
from api.db import DB_PATH
from api.warmup import warm_cache_sync
from config.model_policy import CURRENT_SEASON
from api import transitions, visits
from analytics import score_parquet_cache
from analytics.score_parquet_cache import LIVE_DIR
from analytics.location_v3_model import LOCATION_ACTIVE_VERSION
from analytics.stuff_model import STUFF_ACTIVE_VERSION
from tools import audit_known
from config import pull_schedule, season_calendar

# A few days before 2021's actual opening day (~April 1) - close enough
# that this doesn't sweep in a needless extra month of guaranteed-empty
# offseason date checks, but early enough to safely cover every backfilled
# season. Checking already-covered dates is cheap (see get_uningested_dates
# in pull_statcast.py) but a date that's NEVER been checked before still
# costs one real (if fast, 0-row) pybaseball call before it gets marked and
# becomes cheap forever after - so this constant is a genuine, if small,
# one-time cost lever, not just documentation.
EARLIEST_SEASON_START = date(2021, 3, 20)
# Mirrors pull_statcast.RECENT_WINDOW_DAYS - not imported from there directly
# because pull_statcast pulls in pybaseball (and transitively matplotlib/Pillow),
# which would otherwise be loaded at every boot just for this one module-level
# constant. pull_statcast itself is imported lazily in _run() below.
PLAYERS_GAMES_RECENT_WINDOW_DAYS = 3

_status = {"state": "idle", "detail": "", "started_at": None, "finished_at": None}
_lock = threading.Lock()

# Persisted (survives a restart, unlike _status above) so a start of the app
# knows the night's pull is done and does not repeat it (see scheduler.start).
# Lives next to the DB (same
# persistent volume), not in the DB itself, so it doesn't need a
# schema migration or risk corrupting real data.
ROOT = Path(__file__).resolve().parent.parent
_PULL_STATE_FILE = Path(DB_PATH).resolve().parent / "pull_state.json"

# The scheduled 4 AM run does not rebuild the caches in the process that has served traffic all day:
# freed memory stays with that process (see warmup._trim_memory), so the rebuild stacked on top of it
# and the machine OOM-killed the app most nights. Instead, once the pull is saved, it writes this file
# and exits; Fly starts the app again and the boot (scheduler.start) rebuilds in a fresh process.
_REBUILD_PENDING_FILE = Path(DB_PATH).resolve().parent / "rebuild_pending.json"
# Leaves room for the pull and the warm-up inside the longest closure (refresh_window.MAX_WINDOW_SECONDS).
RESCORE_TIMEOUT_SECONDS = 90 * 60
RESCORED_WEEKLY = (f"stuff_plus_{STUFF_ACTIVE_VERSION}", f"location_plus_{LOCATION_ACTIVE_VERSION}")
# Non-zero so Fly restarts the machine under either restart policy ("always" or "on-failure").
RESTART_EXIT_CODE = 3


def last_pull_finished_at():
    """Unix timestamp of the last pull cycle that completed successfully
    (didn't except), or None if unknown (first boot ever, or the state
    file is missing/corrupt - always safe to treat as None, which just
    means "pull as normal")."""
    try:
        return json.loads(_PULL_STATE_FILE.read_text())["finished_at"]
    except Exception:
        return None


def _record_pull_finished():
    try:
        _PULL_STATE_FILE.write_text(json.dumps({"finished_at": time.time()}))
    except Exception as e:
        log.warning("could not persist pull_state.json (non-fatal): %s", e)


def rebuild_pending():
    """The pending-rebuild note left by the scheduled run before it restarted the app, or None."""
    try:
        return json.loads(_REBUILD_PENDING_FILE.read_text())
    except Exception:
        return None


def _write_rebuild_pending(precompute_tunneling, rescore=False, pulled=False):
    _REBUILD_PENDING_FILE.write_text(json.dumps({
        "written_at": time.time(), "precompute_tunneling": bool(precompute_tunneling), "rescore": bool(rescore),
        "pulled": bool(pulled),
    }))


def clear_rebuild_pending():
    try:
        _REBUILD_PENDING_FILE.unlink(missing_ok=True)
    except Exception as e:
        log.warning("could not remove rebuild_pending.json: %s", e)


RESCORE_EVERY_DAYS = 7


def _last_rescore(season):
    """The day the season's oldest score file was written, or None if a model has none yet."""
    try:
        return min(date.fromtimestamp((LIVE_DIR / f"{name}_{season}.parquet").stat().st_mtime)
                   for name in RESCORED_WEEKLY)
    except OSError:
        return None


def rescore_due():
    """The models are rescored on Sundays in the regular season, and once more when it ends, for its last
    games. A Sunday that was missed (failed pull, deploy) is made up the next night. Past seasons never change."""
    if not pull_schedule.in_season():
        return False
    today, last = date.today(), _last_rescore(season_calendar.data_season())
    if season_calendar.phase() == season_calendar.POSTSEASON:
        return last is None or last <= season_calendar.calendar(today.year)["regular_end"]
    return today.weekday() == 6 or last is None or (today - last).days > RESCORE_EVERY_DAYS


def _rescore(season):
    """Scores this season's pitches with every model, in a separate process so its memory is freed before the
    warm-up. Each model saves its own file, so one failing keeps the others; a failure is emailed."""
    log.info("rescoring the %s season...", season)
    try:
        result = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "maintenance" / "rescore_models.py"), "--season", str(season)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT,
            timeout=RESCORE_TIMEOUT_SECONDS, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        log.info("rescore finished (exit %s):\n%s", result.returncode, result.stdout[-2000:])
        problem = result.returncode and (result.stderr.strip()[-600:] or "stopped, probably out of memory")
    except Exception as e:
        problem = f"{type(e).__name__}: {e}"
    if problem:
        log.error("rescore failed: %s", problem)
        email_problem([f"Weekly model rescore: {problem}"])


def _ping_heartbeat():
    """Tells the outside monitor at HEARTBEAT_URL, if there is one, that the night's update finished."""
    url = os.environ.get("HEARTBEAT_URL")
    if not url:
        return
    try:
        requests.get(url, timeout=10).raise_for_status()
    except Exception as e:
        log.warning("heartbeat ping failed: %s", type(e).__name__)  # the address itself stays out of the logs


def _restart_for_rebuild(new_pitches, pulled):
    """Leaves the rebuild to a fresh process: notes it on disk, then exits so Fly restarts the app.
    Returns only if the note could not be written, in which case the caller rebuilds in place."""
    try:
        _write_rebuild_pending(precompute_tunneling=new_pitches > 0, rescore=rescore_due(), pulled=pulled)
    except Exception as e:
        log.error("could not write rebuild_pending.json, rebuilding in this process instead: %s", e)
        return
    log.info("pull saved - restarting the app so the rebuild runs in a fresh process")
    boot_watch.clean_exit()  # boot watch: unplug here
    logging.shutdown()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(RESTART_EXIT_CODE)


def _rebuild_after_restart(pending):
    """Second half of the nightly refresh, in the fresh process: rescore if one is due, then warm every cache.
    Always reopens the site and releases the lock, whatever fails."""
    season = CURRENT_SEASON
    try:
        if pending.get("precompute_tunneling"):
            _precompute_tunneling_pairs(season)
        # Both marked done here, so a crash during the rescore or the warm-up does not repeat them.
        _write_rebuild_pending(precompute_tunneling=False, pulled=pending.get("pulled"))
        if pending.get("rescore"):
            _status["detail"] = "Rescoring the models..."
            _rescore(season)
        _status["detail"] = "Refreshing computed stats..."
        warm_cache_sync(full=True)
        clear_rebuild_pending()
        _status["state"] = "done"
        _status["detail"] = "Rebuilt after the scheduled pull."
        log.info("rebuild after restart done")
        if pending.get("pulled"):
            _ping_heartbeat()
    except Exception as e:
        _status["state"] = "error"
        _status["detail"] = f"Warm-up failed: {e}"
        log.error("rebuild after restart failed (%s): %s", type(e).__name__, e)
        traceback.print_exc()
    finally:
        _status["finished_at"] = date.today().isoformat()
        refresh_window.end()
        _lock.release()


def start_rebuild_after_restart(pending):
    """Boot path after the scheduled run restarted the app: runs the rebuild it left behind. Holds the
    pull lock so a "Refresh data" click cannot start a second rebuild alongside it."""
    if not _lock.acquire(blocking=False):
        return False
    _status["state"] = "running"
    _status["detail"] = "Rebuilding after the scheduled pull..."
    _status["started_at"] = date.today().isoformat()
    _status["finished_at"] = None
    threading.Thread(target=_rebuild_after_restart, args=(pending,), daemon=True).start()
    return True


def get_status():
    return dict(_status)


def _precompute_tunneling_pairs(season):
    """Regenerate the season's tunneling parquets so the player page reads
    fresh precomputed data. Runs in a subprocess (its memory is released when
    it exits) and has its own failure boundary: an error is emailed and never
    blocks warm-up."""
    script = Path(__file__).resolve().parent.parent / "tools" / "precompute_tunneling_pairs.py"
    started = time.monotonic()
    try:
        result = subprocess.run(
            [sys.executable, str(script), str(season)],
            capture_output=True, text=True, timeout=1200,
            env={**os.environ, "DB_PATH": str(DB_PATH)},
        )
        elapsed = time.monotonic() - started
        if result.returncode == 0:
            summary = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else ""
            log.info("tunneling precompute ok: season=%s elapsed=%.1fs %s", season, elapsed, summary)
            return
        problem = f"exit {result.returncode}: {result.stderr.strip()[-600:]}"
    except Exception as e:
        problem = f"{type(e).__name__}: {e}"
    log.error("tunneling precompute failed: season=%s elapsed=%.1fs %s", season, time.monotonic() - started, problem)
    email_problem([f"Tunneling+ pairs were not updated: {problem}"])


# Caches of pages built from tables the daily pull refreshes with or without new pitches.
DATA_TABLE_CACHE_MODULES = (
    "api.routers.team_card", "api.routers.probable_pitchers", "api.routers.playoffs",
)


PROSPECT_REFRESH_DAYS = 7


def _prospects_due(season) -> bool:
    """Prospects refresh weekly, on Mondays. They are also due whenever the stored rankings are more
    than a week old, so a Monday run that failed or never happened (machine down, deploy) is made up
    at the next scheduled refresh instead of waiting another week."""
    if date.today().weekday() == 0:
        return True
    conn = sqlite3.connect(DB_PATH)
    try:
        last = conn.execute("SELECT MAX(updated_at) FROM prospects WHERE season = ?", (season,)).fetchone()[0]
    finally:
        conn.close()
    if last is None:
        return True
    return datetime.now(timezone.utc) - datetime.fromisoformat(last) > timedelta(days=PROSPECT_REFRESH_DAYS)


PROSPECT_SCRIPT_TIMEOUT_SECONDS = 15 * 60
AUDIT_TIMEOUT_SECONDS = 20 * 60


def _refresh_prospects(season):
    """Rankings and stats, then scouting grades. Each runs as its own process with a time limit, so a hang or
    crash cannot stall or take down the site, and its memory is returned when it exits. Each script
    writes its table in one transaction at the very end, so a run that fails or is stopped leaves the
    data already stored untouched. Scouting still runs when rankings failed (it works from the
    prospects already stored). Raises after both have had their turn if either failed."""
    scripts_dir = Path(__file__).resolve().parent.parent / "pulls" / "daily"
    errors = []
    for script, args in (("pull_prospects.py", [str(season)]), ("pull_prospect_scouting.py", [])):
        started = time.monotonic()
        try:
            result = subprocess.run(
                [sys.executable, str(scripts_dir / script), *args],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=PROSPECT_SCRIPT_TIMEOUT_SECONDS, cwd=str(scripts_dir.parent.parent),
                env={**os.environ, "DB_PATH": str(DB_PATH), "PYTHONIOENCODING": "utf-8"},
            )
        except subprocess.TimeoutExpired:
            errors.append(f"{script} stopped after {PROSPECT_SCRIPT_TIMEOUT_SECONDS}s")
            continue
        elapsed = time.monotonic() - started
        if result.returncode == 0:
            log.info("%s ok in %.0fs: %s", script, elapsed, " | ".join(result.stdout.strip().splitlines()[-4:]))
        else:
            errors.append(f"{script} exit {result.returncode} after {elapsed:.0f}s: {result.stderr.strip()[-1500:]}")
    # Whatever was stored may have changed: drop the cached prospect pages (rebuilt by the warm-up).
    cache.clear_modules(("api.routers.prospects",))
    if errors:
        raise RuntimeError("; ".join(errors))


AUDIT_REPORT_FILE = Path(DB_PATH).resolve().parent / "audit_report.txt"


def _audit_stale_numbers(season=None):
    """Compares the stored numbers with their official sources (tools/audit_stale_numbers.py) and keeps
    the report in AUDIT_REPORT_FILE. One season, or all of them. Runs as its own process, like the prospect
    scripts. Read-only."""
    script = Path(__file__).resolve().parent.parent / "tools" / "audit_stale_numbers.py"
    result = subprocess.run(
        [sys.executable, str(script), "--weekly", *([str(season)] if season else [])], capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=AUDIT_TIMEOUT_SECONDS,
        env={**os.environ, "DB_PATH": str(DB_PATH), "PYTHONIOENCODING": "utf-8"},
    )
    # Its last line is always the verdict; without it the audit crashed or was stopped part-way.
    if not result.stdout.rstrip().endswith(("out of date.", "matches its source.")):
        raise RuntimeError(f"audit stopped early (exit {result.returncode}): {result.stderr.strip()[-1500:]}")
    AUDIT_REPORT_FILE.write_text(f"{datetime.now().isoformat(timespec='minutes')}\n{result.stdout}", encoding="utf-8")
    log.log(logging.WARNING if result.returncode else logging.INFO, "stale-number audit:\n%s", result.stdout.strip())
    return audit_known.unexpected(result.stdout)


# What a step that is not scheduled today hands back, where later code reads its result.
_SKIPPED = {"checking for new pitch data": {"rows_inserted": 0, "failures": 0}}


def _email_problems(pull_succeeded, failed, audit_problems):
    """Tells Josh by email when the night's pull or the source audit found something wrong (same sender as
    the visit email; nothing is sent when all is well or email is not set up)."""
    lines = ([] if pull_succeeded else ["The pitch data check failed."]) \
        + [f"Step failed and kept its previous data: {label}" for label in failed] \
        + [f"Audit: {line}" for line in audit_problems]
    email_problem(lines)


def email_problem(lines):
    if not lines or not visits.ENABLED:
        return
    try:
        visits._send("The Whole Nine: tonight's checks found a problem", "\n".join(lines))
    except Exception:
        log.exception("could not send the problem email")


def _step(label, fn, failed, due=False):
    """Runs one refresh step. A step that raises is logged and recorded, and the rest still run: each
    step refreshes its own tables from its own source, so one source being down costs only that
    step, which keeps the data it already had. Returns the step's result, or None if it failed.
    `due` runs it even on a day it is not scheduled."""
    if not (due or pull_schedule.runs(label)):
        log.info("%s: not scheduled today in this part of the year", label)
        return _SKIPPED.get(label)
    log.info("%s...", label)
    _status["detail"] = f"{label[0].upper()}{label[1:]}..."
    try:
        return fn()
    except Exception:
        log.exception("refresh step failed (the rest continue): %s", label)
        failed.append(label)
        return None


def _pull_steps(full_warmup, season, failed=None):
    """Runs every refresh step and returns (pull_succeeded, new_pitches, summary). The labels of the steps that
    failed go into `failed`, so the caller still has them if something outside a step raises."""
    end = date.today()
    failed = [] if failed is None else failed
    arrived = {"pitches": 0}  # kept even when the step fails: what did arrive is saved

    def pitches():
        # Checks the full history every time (see module docstring); the ingested_dates skip-list
        # makes that cheap. Imported here because it pulls in pybaseball (see the note above).
        from pulls.daily import pull_statcast
        window = transitions.reread_days() or (pull_statcast.WEEKLY_WINDOW_DAYS if weekly or pull_schedule.in_season()
                                               else pull_statcast.RECENT_WINDOW_DAYS)
        result = pull_statcast.run(EARLIEST_SEASON_START.isoformat(), end.isoformat(), window)
        arrived["pitches"] = result["rows_inserted"]
        if result["failures"]:  # what did arrive is saved; the dates that did not are tried again next time
            raise RuntimeError(f"{result['failures']} date range(s) of pitch data could not be read")
        if result["missing_columns"]:  # the rest is saved, so the night carries on, but it is reported
            failed.append(f"checking for new pitch data (Savant did not send {', '.join(result['missing_columns'])})")
        return result

    def players_games():
        days = 14 if pull_schedule.in_season() else PLAYERS_GAMES_RECENT_WINDOW_DAYS
        recent_cutoff = (end - timedelta(days=days)).isoformat()
        return pull_players_games.run(since_date=recent_cutoff)

    def search_list():
        conn = sqlite3.connect(DB_PATH)
        try:
            _refresh_search_list(conn, season)
        finally:
            conn.close()

    def upcoming_schedule():
        from data.mlb_stats_api import schedule as _mlb_schedule
        _mlb_schedule(end.isoformat(), (end + timedelta(days=14)).isoformat(), db_path=str(DB_PATH))

    def rosters():
        from pulls.daily.refresh_mlb_stats import run as _refresh_mlb_stats
        _refresh_mlb_stats(season=season, skip_news=False,
                           postseason=season_calendar.phase() == season_calendar.POSTSEASON)

    # Weekly jobs: skipped on manual refresh clicks.
    weekly = full_warmup and _prospects_due(season)
    in_season = pull_schedule.in_season()

    def season_dates():
        conn = sqlite3.connect(DB_PATH)
        try:
            season_calendar.refresh(conn)
        finally:
            conn.close()

    _step("refreshing the season calendar", season_dates, failed)
    # The final re-check of a finished season must read the pitches even on a day they are not scheduled.
    pitches_result = _step("checking for new pitch data", pitches, failed, due=bool(transitions.reread_days()))
    # The pitch check is what makes this a successful pull: it decides whether the caches are rebuilt
    # and whether the next boot may skip pulling. The other steps only refresh their own tables.
    pull_succeeded = pitches_result is not None
    new_pitches = arrived["pitches"]
    season_calendar.forget_data_season()  # tonight's pitches may be the first of a new season
    # The night after Opening Day: the first pitches make this the new season, so the steps below fill it now
    # and not a day later, when the restarted app would show it empty.
    latest = season_calendar.latest_season_on_record()
    if latest > season:
        season = latest
        weekly = full_warmup and _prospects_due(season)
    games_result = (_step("updating players/games reference data", players_games, failed)
                    or {"games_updated": 0, "players_updated": 0})
    _step("updating the player search list", search_list, failed)
    _step("updating team stats", lambda: pull_team_stats.run(season), failed)
    _step("updating upcoming schedule / probable pitchers", upcoming_schedule, failed)
    _step("updating remaining schedule (SOS/playoffs)", lambda: pull_remaining_schedule.run(season), failed)
    _step("updating WAR and season stats", lambda: pull_season_stats.run(season, str(DB_PATH)), failed)
    _step("updating the injured list", lambda: pull_injuries.run(season), failed)
    _step("updating awards", lambda: pull_awards.run([season]), failed)
    _step("updating rosters + schedule via MLB Stats API", rosters, failed)
    if weekly:
        _step("updating prospect rankings + scouting", lambda: _refresh_prospects(season), failed, due=True)
    _step("updating birth dates", lambda: pull_birth_dates.run(str(DB_PATH)), failed)
    _step("updating heights and weights", lambda: pull_player_body.run(str(DB_PATH), refresh=weekly), failed)
    _step("updating team moves", lambda: pull_team_moves.run(str(DB_PATH)), failed)
    audit_problems = []
    if weekly or (full_warmup and in_season):
        audit_problems = _step("auditing for stale numbers", lambda: _audit_stale_numbers(season if in_season else None),
                               failed, due=True) or []

    if full_warmup:  # the nightly and boot runs, not a manual refresh click
        _email_problems(pull_succeeded, failed, audit_problems)
    transitions.run_due(pull_succeeded)
    if pull_succeeded:
        _record_pull_finished()
    # These pages read tables the steps above refresh (schedule, rosters, team stats) and do not depend
    # on new pitches, so the "only clear when pitches arrived" rule below would leave them stale. They
    # are cheap to rebuild.
    cache.clear_modules(DATA_TABLE_CACHE_MODULES)
    if not pull_succeeded:
        summary = "Pitch data check failed."
    elif new_pitches == 0:
        summary = f"No new pitches found - already up to date through {end.isoformat()}."
    else:
        summary = (
            f"Up to date through {end.isoformat()}: {new_pitches:,} new pitches, "
            f"{games_result['games_updated']} game(s) updated, "
            f"{games_result['players_updated']} player(s) checked."
        )
    if failed:
        summary += f" Failed and kept their previous data: {', '.join(failed)}."
    log.info("pull done - %s", summary)
    return pull_succeeded, new_pitches, summary


def _run(full_warmup, restart_after=False):
    """The whole refresh: pull new data, then either restart the app and rebuild there (the 4 AM run) or clear
    what changed and warm up in place (the Refresh button)."""
    season = CURRENT_SEASON
    failed = []
    try:
        pull_succeeded, new_pitches, summary = _pull_steps(full_warmup, season, failed)
    except Exception as e:
        # The steps guard themselves; this covers the bookkeeping around them, so the warm-up below
        # and the lock release always happen.
        log.exception("pull failed outside its steps")
        pull_succeeded, new_pitches, summary = False, 0, f"Refresh failed: {e}"
        if full_warmup:
            email_problem([f"The refresh stopped outside its steps: {type(e).__name__}: {e}"]
                          + [f"Step failed and kept its previous data: {label}" for label in failed])

    # The scheduled run: everything is saved, so hand the rebuild to a fresh process (see
    # _REBUILD_PENDING_FILE). Every night in every phase, also when the pull failed: cached entries last a
    # day, so a night without a rebuild would leave the player pages cold until the next restart.
    if restart_after:
        _restart_for_rebuild(new_pitches, pull_succeeded)

    # Warm-up runs in its OWN try/except, regardless of whether the pull
    # above succeeded - a network blip from Savant/the MLB Stats API used
    # to mean warm_cache_sync() never ran at all (it was the last step
    # inside the pull's own try block), so the site served nothing warmed
    # until the NEXT scheduled cycle. Now a pull failure just means this
    # cycle doesn't learn about new data; whatever's already in the DB
    # still gets (re)warmed.
    try:
        log.info("refreshing computed stats...")
        _status["detail"] = "Refreshing computed stats..."
        # Every full refresh (the daily 4 AM run, and a boot that pulls) empties
        # the CURRENT season's caches - with or without new pitches, in every season phase - and the
        # warm-up below rebuilds them, so the player pages are rebuilt from the data every single day.
        # Finished seasons are untouched (unchanged, and slow to rebuild on the small machine), as are
        # the percentile pools persisted on disk.
        if full_warmup:
            cache.clear_current_season(CURRENT_SEASON)
            score_parquet_cache.clear(CURRENT_SEASON)
            boxscore.clear_cache()
        elif not full_warmup and new_pitches > 0:
            # Manual refresh button, and something actually changed: only
            # clear the daily-data caches. Model scoring caches (Stuff+,
            # Tunneling+, Deception+, Location+) don't meaningfully change
            # because of one day's new pitches — clearing and recomputing
            # them cold costs ~25-35s of LightGBM scoring that the user's
            # already paid for today. Keep them warm. Only clear what
            # actually needs to reflect new data: box scores (completed
            # games), leaderboards (daily top performers), standings.
            from api.routers.top_performers import _leaderboard
            from api.routers.standings import _standings
            boxscore.clear_cache()
            _leaderboard.clear()
            _standings.clear()
        # else: manual refresh with nothing new - skip clearing, just warm what is cold.
        # Only when this pull injected new pitches: the precompute loads a
        # full season of pitches, which is memory-heavy, and the readers use
        # the committed parquet whenever it exists.
        if new_pitches > 0:
            _precompute_tunneling_pairs(season)
        warm_cache_sync(full=full_warmup)
        _status["state"] = "done" if pull_succeeded else "error"
        _status["detail"] = summary if pull_succeeded else summary + " (warmed from existing data)"
        log.info("warm-up done")
        if full_warmup and pull_succeeded:  # a boot that made up a missed night
            _ping_heartbeat()
    except Exception as e:
        _status["state"] = "error"
        _status["detail"] = f"Warm-up failed: {e}"
        log.error("warm_cache_sync failed (%s): %s", type(e).__name__, e)
        traceback.print_exc()
    finally:
        _status["finished_at"] = date.today().isoformat()
        refresh_window.end()
        _lock.release()


def start_pull(full_warmup=False, restart_after=False):
    """Returns True if a pull was started, False if one was already
    running. `full_warmup=True` (used by the scheduled/startup triggers,
    where nobody's waiting) also rewarms the L/R percentile splits, not
    just the default ALL view - see warmup.py. `restart_after=True` (the
    scheduled 4 AM run only) restarts the app after a successful pull
    instead of rebuilding in this process - see _REBUILD_PENDING_FILE."""
    if not _lock.acquire(blocking=False):
        return False
    _status["state"] = "running"
    _status["detail"] = "Starting..."
    _status["started_at"] = date.today().isoformat()
    _status["finished_at"] = None
    threading.Thread(target=_run, args=(full_warmup, restart_after), daemon=True).start()
    return True
