"""The season clock, the pull schedule and the year-turn jobs (config/season_calendar.py, config/pull_schedule.py,
api/transitions.py). No network."""
import re
from datetime import date
from pathlib import Path

import pytest

from config import pull_schedule, season_calendar as cal


@pytest.fixture(autouse=True)
def fixed_calendar(monkeypatch):
    monkeypatch.delenv("FORCE_SEASON_PHASE", raising=False)
    monkeypatch.setattr(cal, "_read_data_season", lambda: 2026)
    cal._cache.clear()
    yield
    cal._cache.clear()


@pytest.mark.parametrize("day, phase", [
    (date(2026, 10, 28), cal.POSTSEASON), (date(2026, 10, 29), cal.WINTER), (date(2027, 2, 18), cal.WINTER),
    (date(2027, 2, 19), cal.SPRING), (date(2027, 3, 23), cal.SPRING), (date(2027, 3, 24), cal.REGULAR_SEASON),
    (date(2027, 9, 26), cal.REGULAR_SEASON), (date(2027, 9, 27), cal.POSTSEASON),
])
def test_phase(day, phase):
    assert cal.phase(day) == phase


def test_override_for_tests(monkeypatch):
    monkeypatch.setenv("FORCE_SEASON_PHASE", "spring")
    assert cal.phase(date(2027, 7, 1)) == cal.SPRING


@pytest.mark.parametrize("day, winter, spring", [
    (date(2026, 10, 29), True, False), (date(2027, 2, 11), True, False),
    (date(2027, 2, 12), False, True), (date(2027, 3, 9), False, True), (date(2027, 3, 10), False, False),
])
def test_games_view_windows(day, winter, spring):
    assert cal.in_window(day, cal.winter_window(day)) is winter
    assert cal.in_window(day, cal.spring_window(day)) is spring


@pytest.mark.parametrize("day, race, winter_page", [
    (date(2027, 7, 31), False, False), (date(2027, 8, 1), True, False),
    (date(2027, 11, 14), True, True),   # two weeks after the 2027 postseason (Oct 31)
    (date(2027, 11, 15), False, True),
])
def test_page_windows(day, race, winter_page):
    pages = cal.pages(day)
    assert pages["playoffs.html"] is race and pages["playoffs-roster.html"] is race
    assert pages["winter-playoffs.html"] is winter_page
    assert pages["playoffs-bracket.html"] is True
    assert pages["playoffs_default"] == ("winter-playoffs.html" if winter_page else "playoffs-bracket.html")


def test_top_performers_hidden_between_winter_and_opening_day():
    assert cal.pages(date(2027, 3, 1))["top-performers.html"] is False
    assert cal.pages(date(2027, 1, 10))["top-performers.html"] is True


def test_season_not_started_when_no_games_for_the_new_year():
    assert cal.season_started(date(2027, 4, 5)) is False  # the data is still 2026
    assert cal.season_started(date(2026, 9, 1)) is True
    assert cal.pages(date(2027, 4, 5))["top-performers.html"] is False


@pytest.mark.parametrize("day, name", [
    (date(2027, 2, 19), "spring_start"), (date(2027, 3, 24), "opening_day"),
    (date(2027, 9, 27), "playoffs_start"), (date(2027, 11, 1), "winter_start"), (date(2027, 5, 5), None),
])
def test_special_days(day, name):
    assert cal.special_day(day) == name


def test_injury_badge_rule():
    winter = date(2026, 12, 22)  # next Opening Day: 2027-03-24
    assert cal.il_shows("2027-05-01", winter) is True
    assert cal.il_shows("2027-02-01", winter) is False
    assert cal.il_shows(None, winter) is False
    assert cal.il_shows("2026-09-01", date(2026, 10, 1)) is False  # postseason: never


def test_every_pull_step_has_a_schedule():
    steps = set(re.findall(r'_step\(\s*"([^"]+)"', (Path(__file__).parent.parent / "api" / "pull.py").read_text(encoding="utf-8")))
    assert steps and steps == pull_schedule.LABELS


def test_pull_cadences():
    monday, tuesday = date(2026, 12, 21), date(2026, 12, 22)
    assert pull_schedule.runs("checking for new pitch data", monday)
    assert not pull_schedule.runs("checking for new pitch data", tuesday)
    assert pull_schedule.runs("updating rosters + schedule via MLB Stats API", tuesday)
    assert not pull_schedule.runs("updating team stats", monday)
    assert pull_schedule.runs("checking for new pitch data", date(2027, 6, 2))  # regular season: every day
    assert pull_schedule.runs("updating awards", date(2026, 12, 15)) and not pull_schedule.runs("updating awards", date(2026, 12, 22))


def test_rebuild_only_when_something_changed_outside_the_season(monkeypatch):
    monkeypatch.setattr(cal, "_read_data_season", lambda: 2027)  # 2027 games are on record
    cal._cache.clear()
    assert pull_schedule.rebuild_needed(0, date(2027, 6, 2)) is True
    assert pull_schedule.rebuild_needed(0, date(2026, 12, 22)) is False
    assert pull_schedule.rebuild_needed(5, date(2026, 12, 22)) is True


def test_transitions(monkeypatch, tmp_path):
    from api import transitions
    monkeypatch.setattr(transitions, "STATE_FILE", tmp_path / "t.json")
    assert [k for _, k, _ in transitions.pending(date(2026, 10, 30))] == ["winter-start"]
    assert transitions.reread_days(date(2026, 10, 30)) is None
    assert transitions.reread_days(date(2026, 11, 19)) == 60  # three weeks after Oct 28
    assert "savant-reread" in [k for _, k, _ in transitions.pending(date(2026, 11, 20))]
    monkeypatch.setattr(transitions.visits, "ENABLED", False)
    transitions.run_due(False, date(2026, 11, 20))
    assert transitions.pending(date(2026, 11, 20))
    transitions.run_due(True, date(2026, 11, 20))
    assert transitions.pending(date(2026, 11, 20)) == []
    assert transitions.pending(date(2026, 4, 5)) == []


def test_problem_email_only_when_something_is_wrong(monkeypatch):
    from api import pull
    sent = []
    monkeypatch.setattr(pull.visits, "ENABLED", True)
    monkeypatch.setattr(pull.visits, "_send", lambda subject, text: sent.append(text))
    pull._email_problems(True, [], [])
    assert sent == []
    pull._email_problems(False, ["updating team stats"], ["2026: oops: 3"])
    assert "pitch data check failed" in sent[0] and "updating team stats" in sent[0] and "2026: oops" in sent[0]


def test_audit_lines_that_are_accepted_gaps_are_not_problems():
    from tools.audit_known import unexpected
    out = "tables\n2016\n  batters faced: official 184,580, stored 184,548\n  oops: 3\n\n1 thing(s) out of date."
    assert unexpected(out) == ["2016: oops: 3"]
