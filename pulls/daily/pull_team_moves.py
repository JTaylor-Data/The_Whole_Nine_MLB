"""Stores each team's roster moves (trades, signings, waiver claims, DFAs...) in team_moves,
for the Moves tab on the Rosters page.

Source: the MLB Stats API transactions feed, one request for the whole league. Each run re-reads
the last two weeks and replaces them, because MLB adds and corrects entries after the fact. The
first run goes back FIRST_RUN_DAYS.

    python pulls/daily/pull_team_moves.py
"""
import os
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from pulls.daily.pull_players_games import STATSAPI_BASE  # noqa: E402
from pulls.checks import require  # noqa: E402

DB_PATH = os.environ.get("DB_PATH", "mlb_data.db")
FIRST_RUN_DAYS = 120
REFRESH_DAYS = 14

# Moves that change a major league roster. Left out: status and number changes, spring invites,
# options/recalls, the Rule 5 minor league phase, and (below) minor league contracts.
TYPES = {"TR", "SFA", "CLW", "DES", "DFA", "REL", "OUT", "SE", "RTN", "R5"}

CREATE_SQL = """CREATE TABLE IF NOT EXISTS team_moves (
    team_id     INTEGER NOT NULL,
    move_date   TEXT NOT NULL,
    type_code   TEXT NOT NULL,
    description TEXT NOT NULL,
    PRIMARY KEY (team_id, move_date, description)
)"""


def _rows(transactions, mlb_teams):
    """One row per move per major league team involved. The feed repeats a trade once per player
    with the same sentence; the set collapses those."""
    rows = set()
    for t in transactions:
        text = " ".join((t.get("description") or "").split()).replace("..", ".")
        if t.get("typeCode") not in TYPES or not t.get("date") or not text or "minor league contract" in text:
            continue
        for side in ("fromTeam", "toTeam"):
            team_id = (t.get(side) or {}).get("id")
            if team_id in mlb_teams:
                rows.add((team_id, t["date"], t["typeCode"], text))
    return rows


def run(db_path=DB_PATH):
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(CREATE_SQL)
        first_run = conn.execute("SELECT 1 FROM team_moves LIMIT 1").fetchone() is None
        end = date.today()
        start = (end - timedelta(days=FIRST_RUN_DAYS if first_run else REFRESH_DAYS)).isoformat()
        resp = requests.get(f"{STATSAPI_BASE}/transactions", timeout=60,
                            params={"sportId": 1, "startDate": start, "endDate": end.isoformat()})
        resp.raise_for_status()
        mlb_teams = {r[0] for r in conn.execute("SELECT team_id FROM teams")}
        transactions = resp.json().get("transactions", [])
        require(transactions, ("typeCode", "date", "description", "toTeam"), "MLB transactions")
        rows = {r for r in _rows(transactions, mlb_teams) if r[1] >= start}
        if rows:  # an empty answer keeps what is stored
            conn.execute("DELETE FROM team_moves WHERE move_date >= ?", (start,))
            conn.executemany("INSERT OR REPLACE INTO team_moves VALUES (?, ?, ?, ?)", sorted(rows))
        conn.commit()
    finally:
        conn.close()
    print(f"Team moves: {len(rows)} stored since {start}.")
    return {"stored": len(rows), "since": start}


if __name__ == "__main__":
    run()
