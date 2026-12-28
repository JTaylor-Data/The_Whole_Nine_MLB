"""Emails when the app has trouble starting, whatever started it (a deploy, a crash, the 4 AM rebuild).

Off unless the visit email is set up (same sender, see api/visits.py). To unplug, delete this file and
the lines marked "boot watch" in api/main.py, api/warmup.py and api/pull.py.

Three things send an email, at most one every 30 minutes:
- the last run stopped without shutting down cleanly (a crash, or being killed for running out of memory);
- the warm-up that fills the caches had a step fail, so some pages stay slow;
- the warm-up has not finished 30 minutes after the app started, or 2 hours on the Sundays the models
  are rescored first (pages are slow until it does).
A small file next to the database remembers whether the last run shut down cleanly.
"""
import json
import logging
import os
import threading
import time
from pathlib import Path

from api import refresh_window, visits
from api.db import DB_PATH

log = logging.getLogger("boot_watch")

STATE_FILE = Path(DB_PATH).resolve().parent / "boot_watch.json"
SLOW_START_SECONDS = 30 * 60
SLOW_RESCORE_START_SECONDS = 2 * 3600
EMAIL_GAP_SECONDS = 30 * 60
SUBJECT = "The Whole Nine: the site had trouble starting"

_warm_finished = threading.Event()


def _read():
    try:
        return json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        return {}


def _write(**changes):
    try:
        STATE_FILE.write_text(json.dumps({**_read(), **changes}))
    except OSError:
        log.exception("could not write %s", STATE_FILE)


def _alert(lines):
    log.warning("boot watch: %s", "; ".join(lines))
    if not visits.ENABLED or time.time() - _read().get("last_email", 0) < EMAIL_GAP_SECONDS:
        return
    try:
        visits._send(SUBJECT, "\n".join(lines))
        _write(last_email=time.time())
    except Exception:
        log.exception("could not send the boot problem email")


def _slow_start(limit):
    if not _warm_finished.is_set():
        _alert([f"The app started {limit // 60} minutes ago and is still warming up, "
                "so player pages are slow until it finishes."])


def start():
    """Called once at startup."""
    if os.environ.get("SKIP_WARMUP") == "1":
        return
    if _read().get("clean") is False:
        _alert(["The app stopped without shutting down cleanly last time (a crash, or it ran out of memory)."])
    _write(clean=False)
    limit = SLOW_RESCORE_START_SECONDS if refresh_window.rescoring() else SLOW_START_SECONDS
    timer = threading.Timer(limit, _slow_start, args=(limit,))
    timer.daemon = True
    timer.start()


def clean_exit():
    """Called when the app shuts down on purpose (a deploy, or the nightly restart for the rebuild)."""
    _write(clean=True)


def warm_finished(failed_steps):
    _warm_finished.set()
    if failed_steps:
        _alert(["The warm-up finished but these steps failed, so some pages will be slow:"]
               + [f"  {step}" for step in failed_steps])


def warm_failed(error):
    _warm_finished.set()
    _alert([f"The warm-up failed: {type(error).__name__}: {error}", "Pages are slow until it succeeds."])
