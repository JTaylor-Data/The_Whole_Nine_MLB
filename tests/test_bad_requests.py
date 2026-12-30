"""Requests with made-up values are turned away before they cost anything."""
import threading
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from api import cache
from api.db import get_conn
from api.main import app
from api.routers import trends

client = TestClient(app)  # no context manager, so no startup refresh


@pytest.fixture
def no_database(monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_conn, lambda: None)
    monkeypatch.setattr(trends, "available_seasons", lambda conn: [2026, 2025])


@pytest.mark.parametrize("query", ["role=anything&season=2026", "role=pitcher&season=1900", "role=batter&season=abc"])
@pytest.mark.parametrize("path", ["/api/trends/league-averages", "/api/players/1/trends"])
def test_trends_takes_only_real_roles_and_seasons(no_database, path, query):
    assert client.get(f"{path}?{query}").status_code == 422


def test_an_id_too_long_for_the_database_is_not_found(monkeypatch):
    def overflow():
        raise OverflowError("Python int too large to convert to SQLite INTEGER")
    monkeypatch.setitem(app.dependency_overrides, get_conn, overflow)
    assert client.get("/api/trends/league-averages").status_code == 404


def test_one_build_per_key_and_no_locks_left_over():
    calls, inside, release = [], threading.Event(), threading.Event()

    @cache.ttl_cache_all_args()
    def build(key):
        calls.append(key)
        inside.set()
        release.wait(5)
        return key

    threads = [threading.Thread(target=build, args=(1,)) for _ in range(8)]
    for t in threads:
        t.start()
    inside.wait(5)
    release.set()
    for t in threads:
        t.join(5)
    locks = dict(zip(build.__code__.co_freevars, (c.cell_contents for c in build.__closure__)))["locks"]
    assert calls == [1] and not locks
    cache._registry.remove(build)


DATE_ROUTES = ["/api/top-performers", "/api/prospects/top-performers", "/api/probable-pitchers"]


@pytest.mark.parametrize("day", ["junk", "", "2026-13-40", "1999-01-01",
                                 (date.today() + timedelta(days=15)).isoformat()])
@pytest.mark.parametrize("path", DATE_ROUTES)
def test_day_pages_take_only_real_dates(no_database, path, day):
    assert client.get(f"{path}?date={day}").status_code == 422
