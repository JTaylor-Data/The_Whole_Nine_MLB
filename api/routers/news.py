"""
/api/news — serves MLB news items from the news_items table (populated by
data/news_fetcher.py, triggered by pulls/daily/refresh_mlb_stats.py daily).
"""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from fastapi import APIRouter, Depends, Query


from api.db import get_conn

router = APIRouter(prefix="/api")


BREAKING_WINDOW = timedelta(hours=48)


def _published(pub_date):
    """The feed's date text ("Sat, 19 Dec 2026 22:22:32 GMT") as a UTC time, or None if missing or unreadable."""
    try:
        when = parsedate_to_datetime(pub_date)
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _is_breaking(priority, published, now):
    """High priority and published in the last 48 hours."""
    return priority == 2 and published is not None and now - published <= BREAKING_WINDOW


def _ensure_table(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS news_items (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            headline    TEXT,
            source_url  TEXT UNIQUE,
            pub_date    TEXT,
            summary     TEXT,
            summarized  INTEGER DEFAULT 0,
            fetched_at  TEXT
        )
    """)
    conn.commit()


@router.get("/news")
def get_news(limit: int = Query(10, ge=1, le=50), conn=Depends(get_conn)):
    """Latest MLB news, newest-first. Populated by pulls/daily/refresh_mlb_stats.py."""
    _ensure_table(conn)
    rows = conn.execute(
        """SELECT id, headline, source_url, pub_date, summary,
                  COALESCE(description, '') as description,
                  COALESCE(priority, 1) as priority,
                  summarized, fetched_at
           FROM news_items
           ORDER BY id DESC"""
    ).fetchall()
    # Newest first by publication date; stories with no readable date go last.
    oldest = datetime.min.replace(tzinfo=timezone.utc)
    dated = [(_published(r[3]), r) for r in rows]
    dated.sort(key=lambda d: d[0] or oldest, reverse=True)
    now = datetime.now(timezone.utc)
    return {
        "items": [
            {
                "id": r[0],
                "headline": r[1],
                "source_url": r[2],
                "pub_date": r[3],
                "summary": r[4],
                "description": r[5],
                "priority": r[6],
                "breaking": _is_breaking(r[6], published, now),
                "summarized": bool(r[7]),
                "fetched_at": r[8],
            }
            for published, r in dated[:limit]
        ]
    }
