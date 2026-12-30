"""Morning email listing the times people opened the site the day before.

Off unless RESEND_API_KEY and VISITS_EMAIL_TO are set (Fly secrets). To unplug, delete this file
and its two lines in api/main.py; the site_visits table can be dropped or left alone.

- A visit is a real browser opening a page (not an API call, image or script). Bots are skipped by
  their user agent, and one visitor's page views within 30 minutes count once.
- Stored: the time and the first page of each visit. No IP address or user agent is stored; a
  short-lived in-memory hash of them is used only to merge repeat page views.
- The owner opens /api/visits/me?key=<VISITS_ME_KEY> once on each of their devices; that sets a
  cookie so their own visits are never counted.
- At 7:00 AM Toronto the visits before today are emailed, then deleted, so a restart can't send twice.
"""
import hashlib
import hmac
import json
import logging
import os
import sqlite3
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse

from api.db import DB_PATH

log = logging.getLogger("visits")

TZ = ZoneInfo("America/Toronto")
SEND_HOUR = 7
REPEAT_WINDOW = 30 * 60
OWNER_COOKIE = "tw9_owner"
BOT_WORDS = ("bot", "crawl", "spider", "slurp", "preview", "fetch", "curl", "wget", "python",
             "httpx", "headless", "monitor", "scan", "facebookexternalhit", "lighthouse", "checkly")

API_KEY = os.environ.get("RESEND_API_KEY", "")
EMAIL_TO = os.environ.get("VISITS_EMAIL_TO", "")
EMAIL_FROM = os.environ.get("VISITS_EMAIL_FROM", "The Whole Nine <onboarding@resend.dev>")
OWNER_KEY = os.environ.get("VISITS_ME_KEY", "")
ENABLED = bool(API_KEY and EMAIL_TO)

_recent: dict[str, float] = {}
_lock = threading.Lock()

router = APIRouter(prefix="/api/visits")


def _hide_key(record):
    """uvicorn's access log prints the query string, which for /api/visits/me holds the owner's key."""
    args = record.args
    if isinstance(args, tuple) and len(args) > 2 and str(args[2]).startswith("/api/visits/me"):
        record.args = (*args[:2], str(args[2]).split("?")[0], *args[3:])
    return True


logging.getLogger("uvicorn.access").addFilter(_hide_key)


def _connect():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("CREATE TABLE IF NOT EXISTS site_visits (visited_at TEXT, page TEXT)")
    return conn


def is_page(path: str) -> bool:
    return path == "/" or path.endswith(".html") or (
        not path.startswith("/api/") and "." not in path.rsplit("/", 1)[-1])


def is_person(user_agent: str) -> bool:
    ua = user_agent.lower()
    return ua.startswith("mozilla/") and not any(w in ua for w in BOT_WORDS)


def new_visit(visitor: str, now: float) -> bool:
    """True if this visitor hasn't opened a page in the last 30 minutes."""
    with _lock:
        for k in [k for k, t in _recent.items() if now - t > REPEAT_WINDOW]:
            del _recent[k]
        fresh = visitor not in _recent
        _recent[visitor] = now
    return fresh


def record(request, status: int, client_ip: str) -> None:
    """Called after each response; stores a row for a new visit by someone other than the owner."""
    if (request.method != "GET" or status != 200 or not is_page(request.url.path)
            or request.cookies.get(OWNER_COOKIE)):
        return
    ua = request.headers.get("user-agent", "")
    if not is_person(ua):
        return
    now = time.time()
    if not new_visit(hashlib.sha256(f"{client_ip}|{ua}".encode()).hexdigest(), now):
        return
    with _connect() as conn:
        conn.execute("INSERT INTO site_visits VALUES (?, ?)",
                     (datetime.fromtimestamp(now, timezone.utc).isoformat(), request.url.path))


@router.get("/me", include_in_schema=False)
def mark_owner(key: str = ""):
    """Sets the cookie that leaves this device out of the visit email."""
    if not OWNER_KEY or not hmac.compare_digest(key, OWNER_KEY):
        raise HTTPException(status_code=404)
    resp = RedirectResponse("/")
    resp.set_cookie(OWNER_COOKIE, "1", max_age=10 * 365 * 24 * 3600, httponly=True,
                    secure=True, samesite="lax")
    return resp


def summary(rows: list[tuple[str, str]]) -> str:
    """Plain-text body: one line per visit, grouped by day, in Toronto time."""
    lines, day = [], None
    for visited_at, page in rows:
        t = datetime.fromisoformat(visited_at).astimezone(TZ)
        if t.date() != day:
            day = t.date()
            lines.append(f"{t:%A, %B} {t.day}")
        lines.append(f"  {t.strftime('%I:%M %p').lstrip('0')}  {page}")
    return "\n".join(lines)


def _send(subject: str, text: str) -> None:
    req = urllib.request.Request(
        "https://api.resend.com/emails", method="POST",
        data=json.dumps({"from": EMAIL_FROM, "to": [EMAIL_TO], "subject": subject, "text": text}).encode(),
        headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json",
                 "User-Agent": "the-whole-nine"})
    with urllib.request.urlopen(req, timeout=30):
        pass


def send_digest() -> int:
    """Emails every visit from before today, then deletes them. Returns how many were sent."""
    today = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    cutoff = today.astimezone(timezone.utc).isoformat()
    with _connect() as conn:
        rows = conn.execute("SELECT visited_at, page FROM site_visits WHERE visited_at < ? "
                            "ORDER BY visited_at", (cutoff,)).fetchall()
        if not rows:
            return 0
        n = len(rows)
        _send(f"The Whole Nine: {n} visit{'s' if n != 1 else ''} yesterday", summary(rows))
        conn.execute("DELETE FROM site_visits WHERE visited_at < ?", (cutoff,))
    return n


def _loop():
    while True:
        now = datetime.now(TZ)
        target = now.replace(hour=SEND_HOUR, minute=0, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        time.sleep((target.astimezone(timezone.utc) - now.astimezone(timezone.utc)).total_seconds())
        try:
            log.info("emailed %d visit(s)", send_digest())
        except Exception as e:  # a failed send keeps the rows for tomorrow's email
            log.warning("email failed: %s", e)


def start() -> None:
    if ENABLED:
        threading.Thread(target=_loop, daemon=True).start()
        log.info("morning email on")
