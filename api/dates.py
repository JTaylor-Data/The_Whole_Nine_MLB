"""The ?date= values the day pages accept. Each new date costs MLB requests and a cache entry."""
from datetime import date, timedelta
from typing import Annotated

from pydantic import AfterValidator

FIRST_DAY = date(2015, 1, 1)  # the first season on the site
DAYS_AHEAD = 14  # as far ahead as the nightly pull stores the schedule


def _in_range(day: date) -> date:
    if not FIRST_DAY <= day <= date.today() + timedelta(days=DAYS_AHEAD):
        raise ValueError(f"date must be from {FIRST_DAY} to {DAYS_AHEAD} days from today")
    return day


# A real day in that range; anything else is a 422.
SiteDate = Annotated[date, AfterValidator(_in_range)]
