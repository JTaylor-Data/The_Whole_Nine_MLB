"""Morning visit email: what counts as a visit, the owner cookie, and the send-then-delete digest."""
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from api import visits

CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"


def _req(path="/", ua=CHROME, cookies=None, method="GET"):
    return SimpleNamespace(method=method, url=SimpleNamespace(path=path),
                           headers={"user-agent": ua}, cookies=cookies or {})


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(visits, "DB_PATH", str(tmp_path / "v.db"))
    visits._recent.clear()
    return lambda: visits._connect().execute("SELECT page FROM site_visits").fetchall()


def test_pages_and_people():
    assert visits.is_page("/") and visits.is_page("/player.html") and visits.is_page("/rosters")
    assert not visits.is_page("/api/players") and not visits.is_page("/js/app.js")
    assert visits.is_person(CHROME)
    assert not visits.is_person("Mozilla/5.0 (compatible; Googlebot/2.1)")
    assert not visits.is_person("curl/8.4")
    assert not visits.is_person("Checkly/1.0 (https://www.checklyhq.com)")        # the uptime monitor
    assert not visits.is_person(CHROME + " (Checkly, https://www.checklyhq.com)")  # browser-style variant


def test_record_counts_once_and_skips_owner(db):
    visits.record(_req("/"), 200, "1.2.3.4")
    visits.record(_req("/player.html"), 200, "1.2.3.4")          # same visit
    visits.record(_req("/"), 200, "5.6.7.8", )                    # someone else
    visits.record(_req("/", cookies={visits.OWNER_COOKIE: "1"}), 200, "9.9.9.9")
    visits.record(_req("/api/meta"), 200, "8.8.8.8")
    visits.record(_req("/"), 503, "7.7.7.7")
    visits.record(_req("/", ua="Googlebot"), 200, "6.6.6.6")
    assert db() == [("/",), ("/",)]


def test_repeat_window():
    visits._recent.clear()
    assert visits.new_visit("a", 0)
    assert not visits.new_visit("a", 60)
    assert visits.new_visit("a", 60 + visits.REPEAT_WINDOW + 1)


def test_digest_sends_before_today_then_deletes(db, monkeypatch):
    sent = []
    monkeypatch.setattr(visits, "_send", lambda subject, text: sent.append((subject, text)))
    old = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    now = datetime.now(timezone.utc).isoformat()
    with visits._connect() as c:
        c.executemany("INSERT INTO site_visits VALUES (?, ?)", [(old, "/"), (now, "/team.html")])
    assert visits.send_digest() == 1
    assert sent[0][0] == "The Whole Nine: 1 visit yesterday" and "  " in sent[0][1]
    assert db() == [("/team.html",)]
    assert visits.send_digest() == 0 and len(sent) == 1


def test_owner_link_needs_the_key(monkeypatch):
    from fastapi import HTTPException
    monkeypatch.setattr(visits, "OWNER_KEY", "s3cret")
    with pytest.raises(HTTPException):
        visits.mark_owner("wrong")
    resp = visits.mark_owner("s3cret")
    assert visits.OWNER_COOKIE in resp.headers["set-cookie"]
    monkeypatch.setattr(visits, "OWNER_KEY", "")
    with pytest.raises(HTTPException):
        visits.mark_owner("")


def test_the_owner_key_stays_out_of_the_access_log(caplog):
    with caplog.at_level(logging.INFO, logger="uvicorn.access"):
        logging.getLogger("uvicorn.access").info('%s - "%s %s HTTP/%s" %d', "1.2.3.4:5", "GET",
                                                 "/api/visits/me?key=s3cret", "1.1", 307)
    assert "s3cret" not in caplog.text and "/api/visits/me" in caplog.text
