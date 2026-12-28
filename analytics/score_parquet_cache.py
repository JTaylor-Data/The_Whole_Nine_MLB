"""
Shared helper for reading a model's pre-scored parquet file directly,
on demand, instead of requiring api/warmup.py to have eagerly injected it
into the model's in-process cache first.

Why this exists: warmup.py used to eagerly load Stuff+/Tunneling+/
Location+ raw predictions for the current season AND every prior season
(2021-current) into memory at boot - about 230MB retained for the rest of
the process's life, every single boot, even for seasons nobody looks at
that session. Each model's own _raw_predictions() only ever checked its
in-process cache and fell back to live LightGBM scoring on a miss - it had
no way to read the parquet itself. This function gives it that fallback,
so a cold cache for ANY season (not just ones warmup pre-injected) is
still fast - read a file, not re-run the model - and past seasons can be
loaded lazily, on whichever request actually needs them, instead of all
at once at boot.
"""
import logging
import os
from pathlib import Path

log = logging.getLogger("score_parquet_cache")

SCORES_DIR = Path(__file__).resolve().parent.parent / "parquets"
# Scores written while the app runs (the Sunday rescore, the nightly tunneling pairs) go here. On the server
# that is the folder next to the database: the app's own files are reset to the deployed ones at every
# restart, and it restarts every night. With the database in the project folder it is parquets/ itself.
_DB_DIR = Path(os.environ.get("DB_PATH", "mlb_data.db")).resolve().parent
LIVE_DIR = SCORES_DIR if _DB_DIR == SCORES_DIR.parent else _DB_DIR / "parquets"


def score_path(filename: str) -> Path:
    """The file to read: the one written by the running app if there is one, else the deployed one."""
    live = LIVE_DIR / filename
    return live if live.exists() else SCORES_DIR / filename


def pitcher_batches(conn, season, size=100):
    """The season's pitcher ids in groups. A season read in one go needs more memory than the 1 GB server
    has free."""
    ids = [r[0] for r in conn.execute(
        "SELECT DISTINCT pitcher_id FROM pitches WHERE season = ? ORDER BY pitcher_id", (season,))]
    return [ids[i:i + size] for i in range(0, len(ids), size)]


def try_load_parquet(filename: str):
    """Returns a DataFrame if the score file exists and loads cleanly, else None (missing file, or any
    read error - never raises, callers should treat None exactly like a cache miss)."""
    path = score_path(filename)
    if not path.exists():
        return None
    try:
        import pandas as pd
        return pd.read_parquet(path)
    except Exception as e:
        log.warning("parquet load failed for %s: %s", filename, e)
        return None
