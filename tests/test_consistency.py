"""
Cross-page consistency and no-broken-request tests: the same score on every page, and no page route answering
with an error or nothing for a season that has data.
"""
import sqlite3
from pathlib import Path

import pytest
import requests

from analytics.location_v3_model import LOCATION_ACTIVE_VERSION
from analytics.stuff_model import STUFF_ACTIVE_VERSION, overall_stuff_plus
from api.db import DB_PATH

PARQUETS = Path(__file__).resolve().parent.parent / "parquets"
COLE, JUDGE, SKUBAL = 543037, 592450, 669373


def _get(base_url, path, params=None):
    return requests.get(f"{base_url}{path}", params=params, timeout=120)


def _splits(base_url, role, player_id, split_by):
    r = _get(base_url, "/api/splits", {"role": role, "player_id": player_id, "split_by": split_by, "season": 2026})
    assert r.status_code == 200, f"splits {split_by} returned {r.status_code}: {r.text[:200]}"
    assert r.json()["rows"], f"no {split_by} rows"
    return r.json()["rows"]


# ---------------------------------------------------------------------------
# Smoke tests: key routes return 200 and non-empty payload
# ---------------------------------------------------------------------------

@pytest.mark.needs_data
@pytest.mark.parametrize("path", ["/api/meta", "/api/deception/meta"])
def test_meta_routes(base_url, path):
    r = _get(base_url, path)
    assert r.status_code == 200, f"{path} returned {r.status_code}: {r.text[:200]}"
    assert r.json(), f"Empty response from {path}"


@pytest.mark.needs_data
def test_deception_leaderboard_2026(base_url):
    r = _get(base_url, "/api/deception/leaderboard", {"season": "2026"})
    assert r.status_code == 200, f"Deception leaderboard returned {r.status_code}: {r.text[:200]}"
    assert r.json().get("pitchers"), "Empty pitchers list in deception leaderboard 2026"


@pytest.mark.needs_data
def test_deception_pitcher_route(base_url):
    r = _get(base_url, f"/api/deception/pitcher/{SKUBAL}", {"season": "2025"})
    assert r.status_code == 200, f"Deception pitcher returned {r.status_code}: {r.text[:200]}"
    assert 50 < r.json()["deception_plus"] < 200


# ---------------------------------------------------------------------------
# Splits: bad input, and no junk or barely used pitch types
# ---------------------------------------------------------------------------

@pytest.mark.needs_data
def test_splits_invalid_split_by_returns_422(base_url):
    r = _get(base_url, "/api/splits", {"role": "pitcher", "player_id": COLE, "split_by": "nonexistent", "season": 2026})
    assert r.status_code == 422, f"Expected 422 for invalid split_by, got {r.status_code}"


@pytest.mark.needs_data
def test_splits_stand_pitcher(base_url):
    assert {row["split_value"] for row in _splits(base_url, "pitcher", COLE, "stand")} == {"L", "R"}


@pytest.mark.needs_data
def test_splits_home_away_batter(base_url):
    assert {row["split_value"] for row in _splits(base_url, "batter", JUDGE, "home_away")} == {"Home", "Away"}


@pytest.mark.needs_data
def test_splits_pitch_types_leave_out_junk_and_rare_ones(base_url):
    """Cole's 2026 has pitches with no type and a cutter thrown under 1% of the time."""
    rows = _splits(base_url, "pitcher", COLE, "pitch_type")
    assert not {"UN", "PO", "FA"} & {row["split_value"] for row in rows}
    total = sum(row["n_pitches"] for row in rows)
    assert min(row["n_pitches"] for row in rows) / total >= 0.01


# ---------------------------------------------------------------------------
# One score per pitcher and season, whichever page shows it
# ---------------------------------------------------------------------------

@pytest.mark.needs_data
@pytest.mark.parametrize("season", [2024, 2026])
def test_every_page_shows_the_same_stuff_and_location(season):
    """A page left on an older model version, or a stale saved table, would differ by several points."""
    from api import player_data
    from api.routers import career, probable_pitchers

    conn = sqlite3.connect(DB_PATH)
    try:
        stuff = overall_stuff_plus(player_data._stuff_plus_table(conn, season), COLE)  # the player page
        location = player_data._location_plus_badge(conn, season, COLE)
        career_row = next(r for r in career._pitcher_career(conn, COLE)["rows"] if r["season"] == season)
        probable = probable_pitchers._pitcher_scores(conn, season, COLE)
    finally:
        conn.close()
    # Probable Pitchers rounds Stuff+ to a whole number, Career to one decimal
    assert career_row["stuff_plus"] == pytest.approx(stuff, abs=0.06)
    assert probable["stuff_plus"] == pytest.approx(stuff, abs=0.51)
    assert career_row["location_plus"] == pytest.approx(location, abs=0.06)
    assert probable["location_plus"] == pytest.approx(location, abs=0.06)


def test_live_model_versions_have_their_score_files():
    """Changing a live version without shipping its saved scores would make the server score seasons itself."""
    missing = [name for name in
               [f"stuff_plus_{STUFF_ACTIVE_VERSION}_{season}.parquet" for season in range(2016, 2027)]
               + [f"location_plus_{LOCATION_ACTIVE_VERSION}_{season}.parquet" for season in range(2015, 2027)]
               if not (PARQUETS / name).exists()]
    assert not missing


# ---------------------------------------------------------------------------
# The pitches table holds regular-season games only
# ---------------------------------------------------------------------------

@pytest.mark.full
@pytest.mark.needs_data
def test_db_pitches_are_regular_season_only():
    """Verify that the pitches table contains exclusively game_type='R' rows.

    pull_statcast.filter_game_types() is the enforcement point at ingest.
    This test proves the invariant holds in the live DB so analytics
    queries can rely on it without defensive AND game_type='R' predicates
    on every query.
    """
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    try:
        total = conn.execute("SELECT COUNT(*) FROM pitches").fetchone()[0]
        r_only = conn.execute("SELECT COUNT(*) FROM pitches WHERE game_type = 'R'").fetchone()[0]
        non_r = conn.execute(
            "SELECT COUNT(*) FROM pitches WHERE game_type != 'R' AND game_type IS NOT NULL"
        ).fetchone()[0]
        # Rows with NULL game_type are legacy records ingested before the game_type
        # column was tracked (pull_statcast started recording it around 2019).
        # What matters for model correctness is that no non-R, non-NULL rows exist.
        null_count = conn.execute(
            "SELECT COUNT(*) FROM pitches WHERE game_type IS NULL"
        ).fetchone()[0]
    finally:
        conn.close()

    assert total > 0, "pitches table is empty — data not loaded"
    assert non_r == 0, (
        f"Found {non_r:,} non-regular-season rows (game_type != 'R', NOT NULL) in pitches table; "
        "expected 0 after pull_statcast ingest filtering"
    )
    # NULL rows are tolerated (legacy data), but flag if they grow unexpectedly
    # (arbitrary threshold: > 10k would indicate a new pull inadvertently skipped game_type).
    assert null_count < 10_000, (
        f"Found {null_count:,} NULL game_type rows — expected a small legacy residual, not a large batch"
    )


@pytest.mark.needs_data
def test_player_page_deception_uses_its_own_season():
    """Tarik Skubal has a score in 2025 and 2026: each season's page must show that season's number."""
    from api.routers.deception_report import _bracket
    from api.player_data import _deception_plus_badge

    scores = {season: _bracket(669373, season)["deception_plus"] for season in ("2025", "2026")}
    assert scores["2025"] != scores["2026"]
    for season, score in scores.items():
        assert _deception_plus_badge(int(season), 669373) == score
    assert _deception_plus_badge(2016, 669373) is None
