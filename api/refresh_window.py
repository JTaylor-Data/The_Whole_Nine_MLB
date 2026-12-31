"""The "refreshing, back at ..." screen shown while the nightly refresh runs.

The 4 AM run pulls, restarts the app and rebuilds its caches in a fresh process. Visitors in
that window would add their own requests on top of the heaviest work of the day, so every page
gets a small static screen instead, with an estimated return time.

On the live server any other restart (a deploy, a crash) gets a "scheduled maintenance" version
while the app pulls and warms up. Manual refreshes never show a screen.

State lives in small files next to the database, so it survives the restart in the middle:
  refresh_window.json     {"started": <unix time>, "kind": ...} while the site is closed
  refresh_history*.json   the last few run lengths in seconds per kind, for the estimate

Safety: a window older than its kind's limit is ignored, so a crash can never leave the site
stuck on this screen. A restart keeps a window that is already open, so a crash loop counts as
one closure and the site opens again once the limit passes.
"""
import json
import logging
import os
import statistics
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from api.db import DB_PATH

log = logging.getLogger("refresh_window")

_DIR = Path(DB_PATH).resolve().parent
_WINDOW_FILE = _DIR / "refresh_window.json"
# The kinds of closure, each timed separately:
NIGHTLY = "nightly"            # the scheduled 4 AM run
WEEKLY = "weekly"              # the Sunday 4 AM run in season, which also rescores the models
RESTART = "restart"            # a boot that only warms up
RESTART_PULL = "restart_pull"  # a boot that pulls first
_HISTORY_FILES = {
    NIGHTLY: _DIR / "refresh_history.json",
    WEEKLY: _DIR / "refresh_history_weekly.json",
    RESTART: _DIR / "refresh_history_restart.json",
    RESTART_PULL: _DIR / "refresh_history_restart_pull.json",
}
# Estimates before any run of that kind has been timed
DEFAULT_SECONDS = {NIGHTLY: 30 * 60, WEEKLY: 75 * 60, RESTART: 4 * 60, RESTART_PULL: 8 * 60}
# Past this, assume something went wrong and show the site
MAX_WINDOW_SECONDS = {NIGHTLY: 3 * 3600, WEEKLY: 3 * 3600, RESTART: 30 * 60, RESTART_PULL: 30 * 60}
HISTORY_KEEP = 7
LOGO_PATH = "/img/w9_linear.svg"  # stays reachable for the maintenance screen
TZ = ZoneInfo("America/Toronto")


def _read(path, default):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def _window():
    """(kind, start time) of the window on disk, or None."""
    window = _read(_WINDOW_FILE, {})
    if "started" not in window:
        return None
    return window.get("kind", NIGHTLY), window["started"]


def rescoring():
    """True on the Sunday closure, which is longer because the models are rescored in it."""
    window = _window()
    return window is not None and window[0] == WEEKLY


def begin(kind):
    try:
        _WINDOW_FILE.write_text(json.dumps({"started": time.time(), "kind": kind}))
    except Exception as e:
        log.warning("could not open refresh window (non-fatal): %s", e)


def begin_restart(pulls):
    """Opens the window for a boot. Live server only, so a local run is never closed."""
    if os.environ.get("FLY_APP_NAME") and _window() is None:
        begin(RESTART_PULL if pulls else RESTART)


def end():
    """Closes the window and records how long it took. A no-op when none is open."""
    window = _window()
    if window is None:
        return
    kind, started = window
    seconds = round(time.time() - started)
    try:
        if seconds <= MAX_WINDOW_SECONDS[kind]:
            _HISTORY_FILES[kind].write_text(json.dumps((_read(_HISTORY_FILES[kind], []) + [seconds])[-HISTORY_KEEP:]))
    except Exception as e:
        log.warning("could not record refresh length (non-fatal): %s", e)
    clear()


def clear():
    """Closes the window without recording a length."""
    try:
        _WINDOW_FILE.unlink(missing_ok=True)
    except Exception as e:
        log.warning("could not close refresh window: %s", e)


def active():
    """Returns (kind, estimated finish time in unix seconds) if the site is closed, else None."""
    window = _window()
    if window is None or time.time() - window[1] > MAX_WINDOW_SECONDS[window[0]]:
        return None
    kind, started = window
    history = _read(_HISTORY_FILES[kind], []) or [DEFAULT_SECONDS[kind]]
    typical = statistics.median(history) if kind in (NIGHTLY, WEEKLY) else statistics.mean(history) + 60
    # Never promise a time that has already passed.
    return kind, max(started + typical, time.time() + 120)


def screen_html(kind, eta):
    back = datetime.fromtimestamp(eta, TZ).strftime("%I:%M %p").lstrip("0")
    return _nightly_html(back) if kind in (NIGHTLY, WEEKLY) else _restart_html(back)


def _restart_html(back):
    # The script returns visitors by itself. Unlike a plain timed reload, it never lands on the
    # browser's error page while the app is down.
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Maintenance - The Whole Nine</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo:wght@400..900&display=swap">
<style>
body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#f7f1e6;
font-family:"Archivo",Arial,sans-serif;color:#1a1f1c}}
.box{{text-align:center;background:#fff;border:1px solid #ddceac;border-radius:16px;max-width:420px;margin:16px;overflow:hidden}}
.logo{{background:#1b4332;padding:24px 32px}}
.logo img{{display:block;width:300px;max-width:100%;margin:0 auto}}
.text{{padding:24px 32px 28px}}
p{{margin:6px 0;color:#6b6153;line-height:1.5;font-size:17px}}
b{{color:#3f2712;white-space:nowrap}}
</style></head><body><div class="box">
<div class="logo"><img src="{LOGO_PATH}" alt="The Whole Nine"></div>
<div class="text"><p>is restarting for regularly scheduled maintenance.</p>
<p>Please check back at <b>{back}</b> Eastern.</p></div>
</div><script>setInterval(() => fetch("/").then(() => location.reload(), () => {{}}), 60000)</script></body></html>"""


def _nightly_html(back):
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="120"><title>Refreshing - The Whole Nine</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo:wght@400..900&display=swap">
<style>
body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#f7f1e6;
font-family:"Archivo",Arial,sans-serif;color:#1a1f1c}}
.box{{text-align:center;padding:40px 48px;background:#fff;border:1px solid #ddceac;border-top:5px solid #1b4332;border-radius:16px;max-width:420px}}
h1{{margin:0 0 8px;font-size:24px;font-weight:900;color:#123023}}
p{{margin:6px 0;color:#6b6153;line-height:1.5}}
b{{color:#3f2712}}
</style></head><body><div class="box">
<h1>Refreshing today's data</h1>
<p>The Whole Nine is loading last night's games.</p>
<p>Back by about <b>{back}</b> Eastern.</p>
</div></body></html>"""
