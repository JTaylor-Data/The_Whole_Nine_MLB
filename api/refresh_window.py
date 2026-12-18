"""The "refreshing, back at ..." screen shown while the nightly refresh runs.

The 4 AM run pulls, restarts the app and rebuilds its caches in a fresh process. Visitors in
that window would add their own requests on top of the heaviest work of the day, so every page
gets a small static screen instead, with an estimated return time.

State lives in two small files next to the database, so it survives the restart in the middle:
  refresh_window.json   {"started": <unix time>} while a refresh is running
  refresh_history.json  the last few run lengths in seconds, for the estimate

Safety: a window older than MAX_WINDOW_SECONDS is ignored, so a crash can never leave the
site stuck on this screen. Only the scheduled nightly run opens a window; manual refreshes
and boots do not.
"""
import json
import logging
import statistics
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from api.db import DB_PATH

log = logging.getLogger("refresh_window")

_DIR = Path(DB_PATH).resolve().parent
_WINDOW_FILE = _DIR / "refresh_window.json"
_HISTORY_FILE = _DIR / "refresh_history.json"
DEFAULT_SECONDS = 30 * 60      # estimate before any run has been timed
MAX_WINDOW_SECONDS = 3 * 3600  # past this, assume something went wrong and show the site
HISTORY_KEEP = 7
TZ = ZoneInfo("America/Toronto")


def _read(path, default):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def begin():
    """Opens the window (scheduled run only)."""
    try:
        _WINDOW_FILE.write_text(json.dumps({"started": time.time()}))
    except Exception as e:
        log.warning("could not open refresh window (non-fatal): %s", e)


def end():
    """Closes the window and records how long it took. A no-op when none is open."""
    started = _read(_WINDOW_FILE, {}).get("started")
    if started is None:
        return
    try:
        history = _read(_HISTORY_FILE, [])
        history = (history + [round(time.time() - started)])[-HISTORY_KEEP:]
        _HISTORY_FILE.write_text(json.dumps(history))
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
    """Returns the estimated finish time (unix) if a refresh window is open, else None."""
    started = _read(_WINDOW_FILE, {}).get("started")
    if started is None or time.time() - started > MAX_WINDOW_SECONDS:
        return None
    history = _read(_HISTORY_FILE, [])
    typical = statistics.median(history) if history else DEFAULT_SECONDS
    # Never promise a time that has already passed.
    return max(started + typical, time.time() + 120)


def screen_html(eta):
    back = datetime.fromtimestamp(eta, TZ).strftime("%I:%M %p").lstrip("0")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="120"><title>Refreshing - The Whole Nine</title>
<style>
body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#f7f1e6;
font-family:"Segoe UI",system-ui,sans-serif;color:#1a1f1c}}
.box{{text-align:center;padding:40px 48px;background:#fff;border:1px solid #ddceac;border-top:5px solid #1b4332;border-radius:16px;max-width:420px}}
h1{{margin:0 0 8px;font-size:24px;color:#123023}}
p{{margin:6px 0;color:#6b6153;line-height:1.5}}
b{{color:#3f2712}}
</style></head><body><div class="box">
<h1>Refreshing today's data</h1>
<p>The Whole Nine is loading last night's games.</p>
<p>Back by about <b>{back}</b> Eastern.</p>
<p style="font-size:13px">This page checks again every two minutes.</p>
</div></body></html>"""
