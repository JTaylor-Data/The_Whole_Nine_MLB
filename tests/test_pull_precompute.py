from pathlib import Path
import subprocess

import pytest

from api import pull
from api.db import DB_PATH

REPO = Path(__file__).resolve().parent.parent
PAIRS_2026 = REPO / "parquets" / "tunneling_pairs_2026.parquet"


@pytest.fixture
def keep_parquets():
    """The precompute writes into the repo's parquets; put the committed files back afterwards."""
    before = {p: p.read_bytes() for p in (REPO / "parquets").glob("tunneling_*_2026.parquet")}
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
