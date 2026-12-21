"""Stored numbers against Savant and MLB, season by season, using tools/audit_stale_numbers.py.
Needs the network and an up-to-date database (DB_PATH). KNOWN holds the gaps already looked at and
accepted; any other line fails."""
import sqlite3
from pathlib import Path

import pytest

from api.db import DB_PATH
from config.model_policy import CURRENT_SEASON, EARLIEST_SEASON
from tools import audit_stale_numbers as audit

KNOWN = {
    2015: ["batters faced: official 183,628, stored 183,602"],
    2016: ["batters faced: official 184,580, stored 184,548", "Stuff+: scores cover 92% of pitches"],
    2017: ["oaa: 1 of 534 differ, largest gap 2; 0 missing; 0 no longer listed",
           "batters faced: official 185,295, stored 185,261"],
    2018: ["batters faced: official 185,139, stored 185,111"],
    2019: ["sprint_speed: 0 of 601 differ; 0 missing; 1 no longer listed"],
    2022: ["batters faced: official 182,052, stored 182,051"],
    2025: ["oaa: 1 of 568 differ, largest gap 2; 0 missing; 0 no longer listed"],
    2026: ["Deception+: scores cover 74% of pitches"],  # model to-do
}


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
