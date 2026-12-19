"""Window logic of the winter league view (api/routers/winter_leagues.py); no network."""
from datetime import date

import pytest

from api.routers import winter_leagues as wl

SEASONS = {
    2026: {"postSeasonEndDate": "2026-10-28", "regularSeasonStartDate": "2026-03-25"},
    2027: {"postSeasonEndDate": "2027-10-31", "regularSeasonStartDate": "2027-03-24"},
}


@pytest.fixture
def window_on(monkeypatch):
    """Returns f(day, seasons) -> is the winter view on that day?"""
    def check(day, seasons=SEASONS):
        def season_dates(year):
            if seasons is None:
                raise wl.StatsApiDown
            return seasons.get(year, {})
        monkeypatch.setattr(wl, "_season_dates", season_dates)
        monkeypatch.setattr(wl, "_today", lambda: day)
        wl._window.clear()
        return wl._active_window() is not None
    yield check
    wl._window.clear()


@pytest.mark.parametrize("day, on", [
    (date(2026, 10, 28), False),  # World Series ends
    (date(2026, 10, 29), True),
    (date(2026, 12, 31), True),
    (date(2027, 1, 1), True),     # same winter, new year
    (date(2027, 3, 9), True),
    (date(2027, 3, 10), False),   # two weeks before Opening Day
    (date(2027, 7, 1), False),
])
def test_window_from_api_dates(window_on, day, on):
    assert window_on(day) is on


@pytest.mark.parametrize("seasons", [None, {}])  # API down, or dates not published yet
@pytest.mark.parametrize("day, on", [
    (date(2026, 11, 4), False), (date(2026, 11, 5), True),
    (date(2027, 3, 10), True), (date(2027, 3, 11), False),
])
def test_window_fallback(window_on, seasons, day, on):
    assert window_on(day, seasons) is on


def test_in_season_never_asks_the_api(monkeypatch):
    monkeypatch.setattr(wl, "_season_dates", lambda year: pytest.fail("looked up in season"))
    wl._window.clear()
    assert wl._window(date(2027, 6, 1)) is None
