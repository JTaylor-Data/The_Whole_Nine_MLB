"""Jobs that run once when the baseball year turns over, each logged and emailed (the Resend sender in
api/visits.py; no email if that is not set up). The nightly pull calls run_due() after its steps.

  final-reread   3 weeks after the postseason ends: the pitch re-read looks back 60 days instead of 14,
                 to catch Savant's late corrections to the finished season.
  winter-start   the day after the postseason: the season is final.
  savant-reread  mid-November: reminder to do the full Savant re-read by hand (done locally, applied as a file).
  new-season     the first game of a new year is on record: pages move to the new season.

State is a small file next to the database, so a job never repeats.
"""
import json
import logging
from datetime import date, timedelta
from pathlib import Path

from api import visits
from api.db import DB_PATH
from config import season_calendar as cal

log = logging.getLogger("transitions")
STATE_FILE = Path(DB_PATH).resolve().parent / "transitions.json"
FINAL_REREAD_AFTER_DAYS = 21
FINAL_REREAD_WINDOW_DAYS = 60

_MESSAGES = {
    "winter-start": ("The {year} season is final",
                     "The postseason is over. The site now shows winter league games, and the Monday audit "
                     "keeps checking the {year} numbers against Savant and MLB."),
    "final-reread": ("{year}: final re-check of the season",
                     "Three weeks after the postseason, tonight's pull re-reads the last {days} days of pitches "
                     "to catch late corrections."),
    "savant-reread": ("Time for the full Savant re-read",
                      "It is mid-November: Savant has finished revising {year}. Run the full re-read locally "
                      "and apply it as a file, as before."),
    "new-season": ("{year} games have started",
                   "The first {year} game is on record, so the pages now default to {year}."),
}


def _state():
    try:
        return json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        return {}


def _done(key):
    state = _state()
    state[key] = date.today().isoformat()
    STATE_FILE.write_text(json.dumps(state))


def _year(today):
    """The season a winter job is about: this year once it has ended, else last year's."""
    return today.year if today > cal.calendar(today.year)["post_end"] else today.year - 1


def pending(today=None):
    """Job keys due today that have not run, as (key, year)."""
    today = today or date.today()
    state, year = _state(), _year(today)
    end = cal.calendar(year)["post_end"]
    due = []
    if today > end and today < cal.calendar(year + 1)["spring_start"]:
        due.append(("winter-start", year))
        if today >= end + timedelta(days=FINAL_REREAD_AFTER_DAYS):
            due.append(("final-reread", year))
        if today >= date(year, 11, 15):
            due.append(("savant-reread", year))
    if cal.season_started(today) and today.year > cal.FIRST_SEASON and cal.data_season() == today.year:
        due.append(("new-season", today.year))
    return [(f"{k}-{y}", k, y) for k, y in due if f"{k}-{y}" not in state]


def reread_days(today=None):
    """60 on the night the final re-check is due, else None."""
    return FINAL_REREAD_WINDOW_DAYS if any(k == "final-reread" for _, k, _ in pending(today)) else None


def run_due(pull_succeeded, today=None):
    """Logs and emails each due job and marks it done. Nothing is marked after a failed pull."""
    if not pull_succeeded:
        return
    for key, kind, year in pending(today):
        subject, text = _MESSAGES[kind]
        fill = {"year": year, "days": FINAL_REREAD_WINDOW_DAYS}
        log.info("season transition: %s", subject.format(**fill))
        if visits.ENABLED:
            try:
                visits._send(f"The Whole Nine: {subject.format(**fill)}", text.format(**fill))
            except Exception:
                log.exception("transition email failed: %s", key)
                continue
        _done(key)
