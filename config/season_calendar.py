"""The site's one clock: which part of the baseball year it is, which season the pages default to, and which
pages are showing.

Dates come from MLB's own season calendar (stored weekly in the season_calendar table, with fixed dates as a
fallback). The calendar is checked against the games: the default season moves to a new year only once that
year has real games on record, so a late or cancelled start keeps showing the finished season.

Nothing here writes anything except refresh().
"""
import os
import sqlite3
import time
from datetime import date, timedelta
from pathlib import Path

WINTER = "WINTER"
SPRING = "SPRING"
REGULAR_SEASON = "REGULAR_SEASON"
POSTSEASON = "POSTSEASON"
PHASES = (WINTER, SPRING, REGULAR_SEASON, POSTSEASON)

FIRST_SEASON = 2026  # shown when the database cannot be read
PLAYOFF_PAGES_FROM = (8, 1)  # August 1
PLAYOFF_PAGES_AFTER_DAYS = 14  # after the postseason ends
SPRING_GAMES_LEAD_DAYS = 7  # spring games show this long before spring training starts
REGULAR_GAMES_LEAD_DAYS = 14  # regular-season games show this long before Opening Day

# Used only until the first refresh has stored MLB's own dates.
_FALLBACK = {
    2026: ("2026-02-20", "2026-03-25", "2026-07-14", "2026-09-27", "2026-09-28", "2026-10-28"),
    2027: ("2027-02-19", "2027-03-24", "2027-07-13", "2027-09-26", "2027-09-27", "2027-10-31"),
}
_FIELDS = ("spring_start", "opening_day", "all_star", "regular_end", "post_start", "post_end")
_MLB_FIELDS = ("springStartDate", "regularSeasonStartDate", "allStarDate", "regularSeasonEndDate",
               "postSeasonStartDate", "postSeasonEndDate")


def _db_path():
    return os.environ.get("DB_PATH", "mlb_data.db")


def _connect():
    return sqlite3.connect(f"file:{Path(_db_path()).resolve().as_posix()}?mode=ro", uri=True, timeout=10)


_CACHE_SECONDS = 600
_cache = {}


def _cached(key, compute):
    """compute(), remembered for ten minutes, so a page view never opens the database for the clock."""
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < _CACHE_SECONDS:
        return hit[1]
    value = compute()
    _cache[key] = (time.monotonic(), value)
    return value


def calendar(year):
    """The year's dates as {spring_start, opening_day, all_star, regular_end, post_start, post_end} (date objects)."""
    return _cached(("calendar", year), lambda: _read_calendar(year))


def _read_calendar(year):
    row = None
    try:
        conn = _connect()
        try:
            row = conn.execute(f"SELECT {', '.join(_FIELDS)} FROM season_calendar WHERE year = ?", (year,)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        pass
    if row is None:
        row = _FALLBACK.get(year) or (f"{year}-02-20", f"{year}-03-25", f"{year}-07-14",
                                      f"{year}-09-28", f"{year}-09-29", f"{year}-10-31")
    return {k: date.fromisoformat(v) for k, v in zip(_FIELDS, row)}


def phase(today=None):
    """WINTER, SPRING, REGULAR_SEASON or POSTSEASON. FORCE_SEASON_PHASE in the environment overrides it (tests)."""
    forced = os.environ.get("FORCE_SEASON_PHASE", "").strip().upper()
    if forced in PHASES:
        return forced
    today = today or date.today()
    cal = calendar(today.year)
    if cal["opening_day"] <= today <= cal["regular_end"]:
        return REGULAR_SEASON
    if cal["regular_end"] < today <= cal["post_end"]:  # any days off before the first round belong to it
        return POSTSEASON
    if cal["spring_start"] <= today < cal["opening_day"]:
        return SPRING
    return WINTER


def data_season():
    """The season pages default to: the latest one with pitches on record."""
    return _cached("data_season", latest_season_on_record)


def forget_data_season():
    """Makes the next data_season() read the database again (the nightly pull calls it after adding pitches)."""
    _cache.pop("data_season", None)


def latest_season_on_record():
    """data_season() read from the database now, not remembered."""
    try:
        conn = _connect()
        try:
            latest = conn.execute("SELECT MAX(season) FROM pitches").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error:
        latest = None
    return latest or FIRST_SEASON


def season_started(today=None):
    """False from the calendar's Opening Day until the first game is on record (a delayed or cancelled start)."""
    return data_season() >= (today or date.today()).year


def winter_window(today=None):
    """(first, last) day of the winter that `today` falls in or follows: the day after the postseason to the
    day before the spring games view. `today` may be outside it (check with in_window)."""
    today = today or date.today()
    year = today.year if today > calendar(today.year)["regular_end"] else today.year - 1
    return (calendar(year)["post_end"] + timedelta(days=1),
            calendar(year + 1)["spring_start"] - timedelta(days=SPRING_GAMES_LEAD_DAYS + 1))


def spring_window(today=None):
    """(first, last) day of the spring training games view: a week before spring training to two weeks before Opening Day."""
    cal = calendar((today or date.today()).year)
    return (cal["spring_start"] - timedelta(days=SPRING_GAMES_LEAD_DAYS),
            cal["opening_day"] - timedelta(days=REGULAR_GAMES_LEAD_DAYS + 1))


def in_window(today, window):
    return bool(window) and window[0] <= today <= window[1]


def pages(today=None):
    """Which pages that come and go are showing today, by file name, plus where the Playoffs tab opens."""
    today = today or date.today()
    cal = calendar(today.year)
    playoff_start = date(today.year, *PLAYOFF_PAGES_FROM)
    playoff_end = cal["post_end"] + timedelta(days=PLAYOFF_PAGES_AFTER_DAYS)
    winter = in_window(today, winter_window(today))
    ph = phase(today)
    in_season = ph in (REGULAR_SEASON, POSTSEASON) and season_started(today)
    race = playoff_start <= today <= playoff_end
    return {
        "playoffs-roster.html": race,
        "playoffs.html": race,
        "playoffs-bracket.html": True,
        "winter-playoffs.html": winter,
        "top-performers.html": winter or in_season,
        "playoffs_default": "winter-playoffs.html" if winter else "playoffs-bracket.html",
    }


def special_day(today=None):
    """A name for the four days the Games tab gets its own header, else None."""
    today = today or date.today()
    cal = calendar(today.year)
    if today == cal["spring_start"]:
        return "spring_start"
    if today == cal["opening_day"]:
        return "opening_day"
    if today == cal["post_start"]:
        return "playoffs_start"
    if today == cal["post_end"] + timedelta(days=1):
        return "winter_start"
    return None


def next_opening_day(today=None):
    today = today or date.today()
    year = today.year if today <= calendar(today.year)["regular_end"] else today.year + 1
    return calendar(year)["opening_day"]


def il_shows(min_return_date, today=None):
    """Whether an injured-list entry gets a badge. In season, always; in the postseason, never; otherwise only
    an injury that will still keep the player out after the next Opening Day (min_return_date as YYYY-MM-DD)."""
    today = today or date.today()
    ph = phase(today)
    if ph == REGULAR_SEASON and season_started(today):
        return True
    if ph == POSTSEASON:
        return False
    return bool(min_return_date) and min_return_date > next_opening_day(today).isoformat()


def refresh(conn, today=None):
    """Stores MLB's season dates for last year, this year and next. Returns how many years were stored."""
    import requests

    year = (today or date.today()).year
    conn.execute(f"CREATE TABLE IF NOT EXISTS season_calendar (year INTEGER PRIMARY KEY, "
                 f"{', '.join(f + ' TEXT' for f in _FIELDS)}, pulled_at TEXT)")
    stored = 0
    _cache.clear()
    for y in (year - 1, year, year + 1):
        resp = requests.get("https://statsapi.mlb.com/api/v1/seasons", params={"sportId": 1, "season": y}, timeout=30)
        resp.raise_for_status()
        seasons = resp.json().get("seasons") or []
        if not seasons or not all(seasons[0].get(f) for f in _MLB_FIELDS):
            continue
        conn.execute(f"INSERT OR REPLACE INTO season_calendar VALUES (?, {', '.join('?' * len(_FIELDS))}, datetime('now'))",
                     (y, *[seasons[0][f] for f in _MLB_FIELDS]))
        stored += 1
    if not stored:
        raise RuntimeError("MLB sent no season dates; kept the stored calendar")
    conn.commit()
    return stored
