"""News: whole-word priorities, the 48-hour Breaking label, and newest-first order."""
import sqlite3
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import pytest

from api.routers import news
from data.news_fetcher import _priority

NOW = datetime.now(timezone.utc)


@pytest.mark.parametrize("headline, priority", [
    ("Mets trade for a starter", 2),
    ("Ace placed on 15-day IL", 2),
    ("Shohei Ohtani's two-homer night", 2),
    ("The best moments of April", 1),            # "il " inside "April "
    ("Pitchers wait until spring", 1),           # "il " inside "until "
    ("Trademark dispute settled", 1),
    ("Catcher market takes shape", 1),           # "cat" inside "Catcher"
    ("Dog steals the show at the ballpark", 0),
])
def test_priority_matches_whole_words(headline, priority):
    assert _priority(headline) == priority


def _news(*stories):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE news_items (id INTEGER PRIMARY KEY, headline, source_url, pub_date, summary,"
                 " description, priority, summarized, fetched_at)")
    conn.executemany("INSERT INTO news_items (headline, pub_date, priority) VALUES (?, ?, ?)", stories)
    return news.get_news(limit=10, conn=conn)["items"]


def _ago(hours):
    return format_datetime(NOW - timedelta(hours=hours), usegmt=True)


def test_breaking_needs_high_priority_and_a_recent_readable_date():
    items = _news(("recent trade", _ago(3), 2), ("recent feature", _ago(4), 1), ("Smoltz trade, 20 years on", _ago(60), 2),
                  ("no date", None, 2), ("bad date", "yesterday", 2))
    assert [i["headline"] for i in items if i["breaking"]] == ["recent trade"]


def test_newest_first_by_date_not_by_text_or_priority():
    items = _news(("oldest", "Wed, 30 Sep 2026 10:00:00 GMT", 2), ("newest", "Fri, 02 Oct 2026 10:00:00 GMT", 1),
                  ("undated", None, 2), ("middle", "Thu, 01 Oct 2026 10:00:00 GMT", 0))
    assert [i["headline"] for i in items] == ["newest", "middle", "oldest", "undated"]
