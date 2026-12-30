"""Keeps ONE local copy of the live database, replaced each run (never duplicated).

    py tools/maintenance/fetch_live_db.py

Reads the live files only; nothing on the Fly volume is changed or deleted. Steps:
1. Wait for a quiet moment: tonight's pull has finished and the database file stops changing.
2. Download the database and then its log into a staging folder, and check that both arrived whole and that the
   database file did not change meanwhile (otherwise start again, up to 3 times). The log may grow: each visit
   adds a row to it, and SQLite ignores a last entry that was cut short.
3. Open the staged copy here (which applies the log), run SQLite's integrity check, and compare its newest
   pitch date with the live one.
4. Only then replace the local copy. Any failure leaves the old copy untouched.
Needs about 10 GB free while it runs.
"""
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

APP = "thewholenine"
LOCAL = Path(__file__).resolve().parents[3] / "mlb_data_live_copy"  # Desktop, outside the repo
STAGE = LOCAL / "staging"
FINAL = LOCAL / "mlb_data.db"
QUIET_WAIT_HOURS = 3
ATTEMPTS = 3


def ssh(command):
    result = subprocess.run(["fly", "ssh", "console", "-a", APP, "-C", f"sh -c '{command}'"],
                            capture_output=True, text=True, env={**__import__("os").environ, "MSYS_NO_PATHCONV": "1"})
    if result.returncode:
        raise RuntimeError(f"fly ssh failed: {result.stderr.strip()[-300:]}")
    return result.stdout.strip()


def live_state():
    """Size and time of the live database, whether a rebuild is pending, when the last pull finished,
    and the newest pitch date (read-only)."""
    files = ssh("stat -c \"%n %s %Y\" /data/mlb_data.db; "
                "(test -e /data/rebuild_pending.json && echo 1 || echo 0); cat /data/pull_state.json")
    newest = ssh("python -c \"import sqlite3;print(sqlite3.connect(\\\"file:/data/mlb_data.db?mode=ro\\\",uri=True)"
                 ".execute(\\\"SELECT MAX(game_date) FROM pitches\\\").fetchone()[0])\"")
    return files, newest


def finished_today(state_text):
    import json
    import re
    finished = json.loads(re.search(r"\{.*\}", state_text).group(0))["finished_at"]
    return datetime.fromtimestamp(finished) > datetime.now() - timedelta(hours=12)


def wait_until_quiet():
    deadline = time.time() + QUIET_WAIT_HOURS * 3600
    while time.time() < deadline:
        first, _ = live_state()
        time.sleep(90)
        second, _ = live_state()
        pending = first.splitlines()[-2:-1] != ["0"]
        if first == second and not pending and finished_today(first):
            return second
        print("live database still busy, waiting...", flush=True)
    raise RuntimeError("the live database never went quiet; keeping the old copy")


def download(database_size):
    shutil.rmtree(STAGE, ignore_errors=True)
    STAGE.mkdir(parents=True)
    for name in ("mlb_data.db", "mlb_data.db-wal"):
        subprocess.run(["fly", "ssh", "sftp", "get", f"/data/{name}", str(STAGE / name), "-a", APP],
                       check=False, capture_output=True)
    arrived = (STAGE / "mlb_data.db").stat().st_size if (STAGE / "mlb_data.db").exists() else 0
    if arrived != database_size:
        raise RuntimeError(f"the download stopped at {arrived / 1e9:.2f} of {database_size / 1e9:.2f} GB")


def verify(newest_live):
    conn = sqlite3.connect(STAGE / "mlb_data.db")  # opening applies the downloaded log
    try:
        result = conn.execute("PRAGMA integrity_check").fetchall()
        if result != [("ok",)]:
            raise RuntimeError(f"integrity check failed: {result[:3]}")
        newest = conn.execute("SELECT MAX(game_date) FROM pitches").fetchone()[0]
        if newest != newest_live:
            raise RuntimeError(f"the copy ends {newest} but live ends {newest_live}")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # folds the log into the one file
    finally:
        conn.close()


def main():
    LOCAL.mkdir(exist_ok=True)
    for attempt in range(1, ATTEMPTS + 1):
        try:
            before = wait_until_quiet()
            _, newest = live_state()
            download(int(before.split()[1]))
            after, _ = live_state()
            if after != before:
                raise RuntimeError("the live database changed during the download")
            verify(newest)
            break
        except (RuntimeError, sqlite3.Error) as err:
            print(f"attempt {attempt}: {err}", flush=True)
            shutil.rmtree(STAGE, ignore_errors=True)
    else:
        sys.exit("gave up; the existing local copy is untouched")
    wal = STAGE / "mlb_data.db-wal"
    wal.unlink(missing_ok=True)
    (STAGE / "mlb_data.db-shm").unlink(missing_ok=True)
    for suffix in ("-wal", "-shm"):  # left by the old copy, a log would be applied to the new file
        Path(f"{FINAL}{suffix}").unlink(missing_ok=True)
    (STAGE / "mlb_data.db").replace(FINAL)
    shutil.rmtree(STAGE, ignore_errors=True)
    print(f"Updated {FINAL} (newest pitches {newest}, {FINAL.stat().st_size / 1e9:.2f} GB)")


if __name__ == "__main__":
    main()
