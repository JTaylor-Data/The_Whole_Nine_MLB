"""
Stores the headline, link and date of new stories in the MLB.com RSS feed, for the News page.

Only those three: the feed's descriptions are MLB's writing, so the page sends readers to MLB.com for them.
"""
import re
import sqlite3
import xml.etree.ElementTree as ET
from datetime import datetime
import requests

from pulls.checks import require

RSS_URL = "https://www.mlb.com/feeds/news/rss.xml"
TIMEOUT = 15


def _ensure_table(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS news_items (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            headline    TEXT,
            source_url  TEXT UNIQUE,
            pub_date    TEXT,
            priority    INTEGER DEFAULT 1,
            fetched_at  TEXT
        )
    """)
    conn.commit()


_HIGH_PRIORITY_TERMS = [
    "called up", "call-up", "callup", "promoted", "recalled",
    "walk-off", "walkoff", "no-hitter", "no hitter", "perfect game",
    "cycle", "injured list", "il", "placed on", "optioned",
    "traded", "trade", "released", "designated for assignment", "dfa",
    "contract", "extension", "suspended", "ejected", "brawl",
    "marte", "ohtani", "judge", "acuna", "acuña",
]
_LOW_PRIORITY_TERMS = [
    "dog", "cat", "pet", "hug", "funny", "viral", "challenge", "dance",
    "prank", "mascot", "food", "giveaway", "bobblehead", "fireworks night",
]

def _whole_words(terms):
    """Matches any term as a whole word or phrase, so "il" is not found in "April" nor "cat" in "catcher"."""
    return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, terms)) + r")(?!\w)", re.IGNORECASE)


_HIGH_PRIORITY = _whole_words(_HIGH_PRIORITY_TERMS)
_LOW_PRIORITY = _whole_words(_LOW_PRIORITY_TERMS)


def _priority(headline: str) -> int:
    if _LOW_PRIORITY.search(headline):
        return 0
    if _HIGH_PRIORITY.search(headline):
        return 2
    return 1

def _parse_rss(text: str) -> list[dict]:
    root = ET.fromstring(text)
    channel = root.find("channel")
    items = []
    for item in channel.findall("item"):
        title = item.findtext("title") or ""
        link = item.findtext("link") or ""
        pub_date = item.findtext("pubDate") or ""
        items.append({
            "headline": title.strip(),
            "source_url": link.strip(),
            "pub_date": pub_date,
            "priority": _priority(title),
        })
    # Sort: high priority first, then by position in feed (most recent)
    items.sort(key=lambda x: x["priority"], reverse=True)
    return items


def fetch_and_store(db_path: str = "mlb_data.db", max_items: int = 10) -> int:
    """Stores the feed's top stories that are not stored yet (source_url is unique). Returns how many were new."""
    resp = requests.get(RSS_URL, timeout=TIMEOUT)
    resp.raise_for_status()
    fetched_at = datetime.utcnow().isoformat()
    items = _parse_rss(resp.text)
    require(items, ("headline", "source_url"), "MLB news feed")
    rows = [(i["headline"], i["source_url"], i["pub_date"], i["priority"], fetched_at) for i in items[:max_items]]

    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    _ensure_table(conn)
    before = conn.total_changes
    conn.executemany("INSERT OR IGNORE INTO news_items (headline, source_url, pub_date, priority, fetched_at) "
                     "VALUES (?, ?, ?, ?, ?)", rows)
    new_count = conn.total_changes - before
    conn.commit()
    conn.close()
    return new_count
