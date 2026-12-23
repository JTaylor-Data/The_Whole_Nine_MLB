"""Stored numbers against Savant and MLB, season by season, using tools/audit_stale_numbers.py.
Needs the network and an up-to-date database (DB_PATH). KNOWN holds the gaps already looked at and
accepted; any other line fails."""
import sqlite3
from pathlib import Path

import pytest

from api.db import DB_PATH
from config.model_policy import CURRENT_SEASON, EARLIEST_SEASON
from tools import audit_stale_numbers as audit
from tools.audit_known import KNOWN



@pytest.mark.full
@pytest.mark.parametrize("season", range(EARLIEST_SEASON, CURRENT_SEASON + 1))
def test_season_matches_sources(season, capsys):
    conn = sqlite3.connect(f"file:{Path(DB_PATH).resolve().as_posix()}?mode=ro", uri=True)
    try:
        audit.audit(conn, season)
    finally:
        conn.close()
    found = [line.strip() for line in capsys.readouterr().out.splitlines() if line.startswith("  ")]
    new = [line for line in found if line not in KNOWN.get(season, [])]
    assert not new, f"{season} does not match its sources: {new}"
