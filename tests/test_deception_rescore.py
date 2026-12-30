"""The Deception+ rescore must reproduce the scores the model shipped with."""
import sqlite3

import pandas as pd
import pytest

from api.db import DB_PATH
from api.routers.deception_report import _SCORES_PATHS
from tools.maintenance.rescore_models import score_deception


@pytest.mark.needs_data
def test_rescore_reproduces_the_original_2025_scores():
    conn = sqlite3.connect(DB_PATH)
    try:
        new = score_deception(conn, 2025).set_index("pitcher_id")["deception_plus_v2b"]
    finally:
        conn.close()
    stored = pd.read_parquet(_SCORES_PATHS["v2b"]).query("season == '2025'").set_index("pitcher_id")["deception_plus_v2b"]
    assert set(new.index) == set(stored.index)
    assert (new - stored).abs().max() < 1e-6
