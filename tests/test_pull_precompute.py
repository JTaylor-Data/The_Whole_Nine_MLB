from pathlib import Path
import subprocess

import pytest

from api import pull
from api.db import DB_PATH

PAIRS_2026 = pull.LIVE_DIR / "tunneling_pairs_v2_2026.parquet"  # next to the database, as on the server


@pytest.fixture
def keep_parquets():
    """With the database in the project folder these are the committed files; put them back afterwards."""
    before = {p: p.read_bytes() for p in pull.LIVE_DIR.glob("tunneling_*_2026.parquet")}
    yield
    for path, data in before.items():
        path.write_bytes(data)


@pytest.mark.full
def test_precompute_writes_parquet_newer_than_db(keep_parquets):
    db = Path(DB_PATH)
    if not db.exists():
        pytest.skip("mlb_data.db not present")
    pull._precompute_tunneling_pairs(2026)
    assert PAIRS_2026.exists()
    assert PAIRS_2026.stat().st_mtime >= db.stat().st_mtime


def test_precompute_failure_does_not_raise(monkeypatch):
    def boom(*a, **kw):
        raise subprocess.TimeoutExpired(cmd="precompute", timeout=1)
    monkeypatch.setattr(pull.subprocess, "run", boom)
    pull._precompute_tunneling_pairs(2026)
