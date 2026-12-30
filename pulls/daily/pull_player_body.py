"""Stores each player's height, weight and MLB debut year in player_body, for the player card header
and the search results (read through analytics/player_body.py).

Like birth dates, each run looks up only players with nothing stored yet, plus anyone in the search
list who has no debut year. Weights drift over a career, so the weekly run (`refresh=True`) re-reads
everyone on a stored roster too.

    python pulls/daily/pull_player_body.py
"""
import os
import re
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from pulls.daily.pull_players_games import STATSAPI_BASE, PEOPLE_BATCH_SIZE, chunked  # noqa: E402

DB_PATH = os.environ.get("DB_PATH", "mlb_data.db")

CREATE_SQL = """CREATE TABLE IF NOT EXISTS player_body (
    player_id INTEGER PRIMARY KEY,
    height_in INTEGER,   -- total inches, from the Stats API's "6' 7\\"" text
    weight_lb INTEGER,
    debut_year INTEGER   -- NULL until the player's first MLB game
)"""

_HEIGHT = re.compile(r"(\d+)'\s*(\d+)")


def parse_height(text):
    """Total inches from the Stats API's height text ("6' 7\\""), or None if it isn't in that form."""
    m = _HEIGHT.match(text or "")
    return int(m.group(1)) * 12 + int(m.group(2)) if m else None


def _ids_to_fetch(conn, refresh):
    stored = "SELECT player_id FROM player_body"
    everyone = "SELECT player_id FROM players UNION SELECT player_id FROM rosters"
    no_debut = ("SELECT player_id FROM qualified_players JOIN player_body USING (player_id) "
                "WHERE debut_year IS NULL")
    sql = f"{everyone} EXCEPT {stored} UNION {no_debut}"
    if refresh:
        sql += " UNION SELECT player_id FROM rosters"
    return sorted(r[0] for r in conn.execute(sql).fetchall() if r[0] is not None)


def _fetch_batch(batch):
    url = f"{STATSAPI_BASE}/people?personIds={','.join(map(str, batch))}"
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    rows = []
    for p in resp.json().get("people", []):
        h, w, debut = parse_height(p.get("height")), p.get("weight"), p.get("mlbDebutDate")
        if h or w or debut:
            rows.append((p["id"], h, w, int(debut[:4]) if debut else None))
    return rows


def run(db_path=DB_PATH, refresh=False):
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(CREATE_SQL)
        if "debut_year" not in {c[1] for c in conn.execute("PRAGMA table_info(player_body)")}:
            conn.execute("ALTER TABLE player_body ADD COLUMN debut_year INTEGER")
        ids = _ids_to_fetch(conn, refresh)
        with ThreadPoolExecutor(max_workers=8) as pool:
            rows = [r for batch in pool.map(_fetch_batch, chunked(ids, PEOPLE_BATCH_SIZE)) for r in batch]
        conn.executemany("INSERT OR REPLACE INTO player_body VALUES (?, ?, ?, ?)", rows)
        conn.commit()
    finally:
        conn.close()
    print(f"Height/weight: {len(ids)} looked up, {len(rows)} stored.")
    return {"looked_up": len(ids), "stored": len(rows)}


if __name__ == "__main__":
    run()
