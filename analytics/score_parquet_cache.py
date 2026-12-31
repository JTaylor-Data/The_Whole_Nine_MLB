"""
The score files of Stuff+ and Location+, and the small tables the site reads.

`<model>_<season>.parquet` holds one prediction per pitch (written by tools/maintenance/rescore_models.py).
Beside it, `<model>_scores_<season>.parquet` holds what the site shows of it: one row per pitcher (and pitch type
and batter side for Stuff+). A season of per-pitch rows takes tens of MB in memory, too much for the 1 GB server
to keep for every season; a small table takes well under 1 MB.

A small table records which per-pitch file it was made from. When it is missing or was made from another file
(the server's own weekly scores can be newer than the deployed tables), it is made again from the per-pitch file.
"""
import hashlib
import logging
import os
import tempfile
from pathlib import Path

import pandas as pd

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


def write_parquet(df, dest: Path, **options):
    """Writes to a temp file first, then renames, so a reader never sees a half-written file."""
    dest.parent.mkdir(exist_ok=True)
    handle, tmp = tempfile.mkstemp(dir=dest.parent, suffix=".tmp.parquet")
    os.close(handle)
    try:
        df.to_parquet(tmp, index=False, **options)
        os.replace(tmp, dest)
    finally:
        Path(tmp).unlink(missing_ok=True)


_tables = {}  # (model, season) -> small table, kept: all seasons of a model are a few MB


def season_table(model, season, summarise, score=None):
    """The small table of one model and season, where `model` is the file stem with its version ("stuff_plus_v5")
    and `summarise` makes the table from per-pitch predictions. With no per-pitch file, `score()` makes the
    predictions (the next rescore saves them); without `score`, the answer is None."""
    table = _tables.get((model, season))
    if table is not None:
        return table
    pitches = score_path(f"{model}_{season}.parquet")
    if pitches.exists():
        table = _saved_table(model, season, pitches, summarise)
    elif score is not None:
        table = summarise(score())
    else:
        return None
    _tables[(model, season)] = table
    return table


def _saved_table(model, season, pitches, summarise):
    name = f"{model}_scores_{season}.parquet"
    with open(pitches, "rb") as f:
        source = hashlib.file_digest(f, "md5").hexdigest()
    try:
        table = pd.read_parquet(score_path(name))
        if (table.pop("source") == source).all():
            return table
    except FileNotFoundError:
        pass
    except Exception as e:
        log.warning("score table %s unreadable, making it again: %s", name, e)
    table = summarise(pd.read_parquet(pitches))
    try:
        write_parquet(table.assign(source=source), LIVE_DIR / name, compression="zstd")
    except OSError as e:
        log.warning("score table %s not saved: %s", name, e)
    return table


def clear(season):
    """Forgets a season's tables, after a pull lands new pitches. Finished seasons never change."""
    for key in [k for k in _tables if k[1] == season]:
        _tables.pop(key, None)
