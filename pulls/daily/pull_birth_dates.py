"""Stores each player's birth date in player_birth_dates, for ages anywhere on the site
(read through analytics/ages.py).

Birth dates never change, so each run looks up only players who have none stored yet:
everyone in `players` plus everyone on a stored roster. After the first run that is a
handful of new call-ups, one or two API calls.

    python pulls/daily/pull_birth_dates.py
"""
import os
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from pulls.daily.pull_players_games import STATSAPI_BASE, PEOPLE_BATCH_SIZE, chunked  # noqa: E402

DB_PATH = os.environ.get("DB_PATH", "mlb_data.db")

CREATE_SQL = """CREATE TABLE IF NOT EXISTS player_birth_dates (
    player_id  INTEGER PRIMARY KEY,
    birth_date TEXT NOT NULL   -- ISO date from the Stats API
)"""


def _missing_ids(conn):
    rows = conn.execute(
        "SELECT player_id FROM players UNION SELECT player_id FROM rosters "
        "EXCEPT SELECT player_id FROM player_birth_dates"
    ).fetchall()
    return sorted(r[0] for r in rows if r[0] is not None)


def _fetch_batch(batch):
    url = f"{STATSAPI_BASE}/people?personIds={','.join(map(str, batch))}"
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    return [(p["id"], p["birthDate"]) for p in resp.json().get("people", []) if p.get("birthDate")]


def run(db_path=DB_PATH):
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(CREATE_SQL)
        ids = _missing_ids(conn)
        with ThreadPoolExecutor(max_workers=8) as pool:
            rows = [r for batch in pool.map(_fetch_batch, chunked(ids, PEOPLE_BATCH_SIZE)) for r in batch]
        conn.executemany("INSERT OR REPLACE INTO player_birth_dates VALUES (?, ?)", rows)
        conn.commit()
    finally:
        conn.close()
    print(f"Birth dates: {len(ids)} missing, {len(rows)} stored.")
    return {"missing": len(ids), "stored": len(rows)}


if __name__ == "__main__":
    run()
