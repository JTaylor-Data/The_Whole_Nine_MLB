"""Which nightly pull steps run in which part of the year (the table in docs/architecture/season_calendar_plan.md).

Every step api/pull.py runs is listed here under its log label; a step missing from the table raises, and
tests/test_season_calendar.py fails, so a new pull cannot be added without deciding when it runs.
"""
from datetime import date

from config import season_calendar as cal

DAILY, MONDAYS, OFF = "daily", "mondays", "off"
_IN_SEASON = (cal.REGULAR_SEASON, cal.POSTSEASON)

# label: (winter, spring, regular season, postseason)
_TABLE = {
    "refreshing the season calendar": (MONDAYS, MONDAYS, MONDAYS, MONDAYS),
    "checking for new pitch data": (MONDAYS, MONDAYS, DAILY, DAILY),
    "updating players/games reference data": (MONDAYS, MONDAYS, DAILY, DAILY),
    "updating the player search list": (MONDAYS, MONDAYS, DAILY, DAILY),
    "updating team stats": (OFF, OFF, DAILY, DAILY),
    "updating upcoming schedule / probable pitchers": (OFF, DAILY, DAILY, DAILY),
    "updating remaining schedule (SOS/playoffs)": (OFF, OFF, DAILY, DAILY),
    "updating WAR and season stats": (MONDAYS, OFF, DAILY, DAILY),
    "updating the injured list": (MONDAYS, DAILY, DAILY, OFF),
    "updating awards": (DAILY, MONDAYS, DAILY, DAILY),  # winter: daily until mid-December, then Mondays
    "updating rosters + schedule via MLB Stats API": (DAILY, DAILY, DAILY, DAILY),
    "updating prospect rankings + scouting": (MONDAYS, MONDAYS, MONDAYS, MONDAYS),
    "updating birth dates": (DAILY, DAILY, DAILY, DAILY),
    "updating heights and weights": (DAILY, DAILY, DAILY, DAILY),
    "updating team moves": (DAILY, DAILY, DAILY, DAILY),
    "auditing for stale numbers": (MONDAYS, MONDAYS, DAILY, DAILY),
}
LABELS = frozenset(_TABLE)
_COLUMN = {cal.WINTER: 0, cal.SPRING: 1, cal.REGULAR_SEASON: 2, cal.POSTSEASON: 3}


def cadence(label, today=None):
    today = today or date.today()
    phase = cal.phase(today)
    when = _TABLE[label][_COLUMN[phase]]
    # Awards are decided in the fall: daily until mid-December, then Mondays.
    if label == "updating awards" and phase == cal.WINTER and (today.month, today.day) > (12, 15) or \
            label == "updating awards" and phase == cal.WINTER and today.month < 10:
        return MONDAYS
    return when


def runs(label, today=None):
    today = today or date.today()
    when = cadence(label, today)
    return when == DAILY or (when == MONDAYS and today.weekday() == 0)


def in_season(today=None):
    """Regular season or postseason (once the season has really started): pulls re-read 14 days and the audit is daily."""
    today = today or date.today()
    return cal.phase(today) in _IN_SEASON and cal.season_started(today)


def rebuild_needed(new_pitches, today=None):
    """Whether the nightly run restarts the app and rebuilds the computed stats: always in season, otherwise only
    when new pitches arrived."""
    return in_season(today) or new_pitches > 0
