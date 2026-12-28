"""
Offline rescore script — writes per-season raw-prediction parquets for Stuff+
v4, Tunneling+ v2 (v3 UI), Location+ v3 and Deception+ v2b.  The server warmup reads these
instead of running LightGBM live, cutting cold-start time from ~90s to <5s.

Usage
-----
    python tools/maintenance/rescore_models.py                  # all models, all seasons
    python tools/maintenance/rescore_models.py --season 2026    # current season only
    python tools/maintenance/rescore_models.py --model stuff    # one model, all seasons
    python tools/maintenance/rescore_models.py --season 2026 --model tunneling

Past seasons are skipped when a parquet already exists for them (they're
static; no new pitches ever land in a closed season).  The current season is
ALWAYS rescored so weekly cron runs pick up the latest pitches.

Each parquet stores the raw per-pitch predictions in the EXACT same column
shape that the model's _raw_predictions() function returns, so the warmup
path can inject it directly into the model's module-level cache.  A
score_meta.json records scored_at, model_version, pitcher_count, and the
season-wide normalization params (norm_mean / norm_std) used to standardize
scores, so new mid-season debutants can be scored individually without
recomputing the full-season distribution.
"""
import argparse
import json
import sqlite3
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
FIRST_SEASON = 2015

sys.path.insert(0, str(ROOT))

from analytics import score_parquet_cache
from analytics.score_parquet_cache import LIVE_DIR, score_path
from api.db import DB_PATH
from config.model_policy import CURRENT_SEASON
from config.qualifiers import DECEPTION_MIN_PITCHES_SCORING

LIVE_DIR.mkdir(exist_ok=True)
META_PATH = LIVE_DIR / "score_meta.json"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load_meta() -> dict:
    path = score_path(META_PATH.name)
    return json.loads(path.read_text()) if path.exists() else {}


def _save_meta(meta: dict):
    META_PATH.write_text(json.dumps(meta, indent=2))


def _atomic_write_parquet(df: "pd.DataFrame", dest: Path):
    """Write df to a temp file in the same directory, then rename — atomic on POSIX,
    near-atomic on Windows (rename fails if dest is open; retried once).
    Prevents a partial write from corrupting a parquet a concurrent reader is loading."""
    import tempfile, os
    tmp_fd, tmp_path = tempfile.mkstemp(dir=dest.parent, suffix=".tmp.parquet")
    os.close(tmp_fd)
    try:
        df.to_parquet(tmp_path, index=False)
        os.replace(tmp_path, dest)  # atomic on POSIX; overwrites dest on Windows
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _is_scored(meta: dict, model_key: str, season: int) -> bool:
    return str(season) in meta.get(model_key, {})


def _record_meta(meta: dict, model_key: str, season: int, model_version: str,
                 pitcher_count: int, norm_mean: float, norm_std: float):
    meta.setdefault(model_key, {})[str(season)] = {
        "scored_at": datetime.now(timezone.utc).isoformat(),
        "model_version": model_version,
        "pitcher_count": pitcher_count,
        "norm_mean": norm_mean,
        "norm_std": norm_std,
    }


# ---------------------------------------------------------------------------
# Stuff+ v4
# ---------------------------------------------------------------------------

def _stuff_parquet_path(season: int) -> Path:
    from analytics.stuff_model import STUFF_ACTIVE_VERSION
    return LIVE_DIR / f"stuff_plus_{STUFF_ACTIVE_VERSION}_{season}.parquet"


def rescore_stuff(conn, season: int, force: bool = False):
    from analytics.stuff_model import STUFF_ACTIVE_VERSION, _raw_predictions

    path = _stuff_parquet_path(season)
    meta = _load_meta()
    model_key = f"stuff_{STUFF_ACTIVE_VERSION}"

    if not force and season < CURRENT_SEASON and path.exists() and _is_scored(meta, model_key, season):
        print(f"  [stuff {STUFF_ACTIVE_VERSION}] {season}: already scored, skipping")
        return

    print(f"  [stuff {STUFF_ACTIVE_VERSION}] {season}: scoring...", end="", flush=True)
    t0 = time.monotonic()
    raw = _raw_predictions(conn, season)
    elapsed = time.monotonic() - t0
    print(f" {elapsed:.1f}s ({len(raw):,} rows)")

    if raw.empty:
        print(f"  [stuff {STUFF_ACTIVE_VERSION}] {season}: no data, skipping")
        return

    _atomic_write_parquet(raw, path)
    norm_mean = float(raw["pred"].mean())
    norm_std = float(raw["pred"].std())
    pitcher_count = raw["pitcher_id"].nunique()
    _record_meta(meta, model_key, season, STUFF_ACTIVE_VERSION, pitcher_count, norm_mean, norm_std)
    _save_meta(meta)
    print(f"  [stuff {STUFF_ACTIVE_VERSION}] {season}: saved {path.name} ({pitcher_count} pitchers, "
          f"mean={norm_mean:.5f}, std={norm_std:.5f})")


# ---------------------------------------------------------------------------
# Tunneling+ v2 (served as v3 in the UI)
# ---------------------------------------------------------------------------

def _tunneling_parquet_path(season: int) -> Path:
    return LIVE_DIR / f"tunneling_plus_v3_{season}.parquet"


def rescore_tunneling(conn, season: int, force: bool = False):
    from analytics.tunneling_v2_model import _raw_predictions

    path = _tunneling_parquet_path(season)
    meta = _load_meta()
    model_key = "tunneling_v3"

    if not force and season < CURRENT_SEASON and path.exists() and _is_scored(meta, model_key, season):
        print(f"  [tunneling v3] {season}: already scored, skipping")
        return

    print(f"  [tunneling v3] {season}: scoring...", end="", flush=True)
    t0 = time.monotonic()
    raw = _raw_predictions(conn, season)
    elapsed = time.monotonic() - t0
    print(f" {elapsed:.1f}s ({len(raw):,} rows)")

    if raw.empty:
        print(f"  [tunneling v3] {season}: no data, skipping")
        return

    _atomic_write_parquet(raw, path)

    g = raw.groupby("pitcher_id")["xrv"].mean()
    norm_mean = float(g.mean())
    norm_std = float(g.std()) if g.std() > 0 else 1.0
    pitcher_count = len(g)
    _record_meta(meta, model_key, season, "v3", pitcher_count, norm_mean, norm_std)
    _save_meta(meta)
    print(f"  [tunneling v3] {season}: saved {path.name} ({pitcher_count} pitchers, "
          f"mean={norm_mean:.5f}, std={norm_std:.5f})")


# ---------------------------------------------------------------------------
# Location+ v3
# ---------------------------------------------------------------------------

def _location_parquet_path(season: int) -> Path:
    return LIVE_DIR / f"location_plus_v3_{season}.parquet"


def rescore_location(conn, season: int, force: bool = False):
    from analytics.location_v3_model import _raw_predictions, LOCATION_ACTIVE_VERSION

    path = _location_parquet_path(season)
    meta = _load_meta()
    model_key = f"location_{LOCATION_ACTIVE_VERSION}"

    if not force and season < CURRENT_SEASON and path.exists() and _is_scored(meta, model_key, season):
        print(f"  [location {LOCATION_ACTIVE_VERSION}] {season}: already scored, skipping")
        return

    print(f"  [location {LOCATION_ACTIVE_VERSION}] {season}: scoring...", end="", flush=True)
    t0 = time.monotonic()
    raw = _raw_predictions(conn, season)
    elapsed = time.monotonic() - t0
    print(f" {elapsed:.1f}s ({len(raw):,} rows)")

    if raw.empty:
        print(f"  [location {LOCATION_ACTIVE_VERSION}] {season}: no data, skipping")
        return

    _atomic_write_parquet(raw, path)

    g = raw.groupby("pitcher_id")["xrv"].mean()
    norm_mean = float(g.mean())
    norm_std = float(g.std()) if g.std() > 0 else 1.0
    pitcher_count = len(g)
    _record_meta(meta, model_key, season, LOCATION_ACTIVE_VERSION, pitcher_count, norm_mean, norm_std)
    _save_meta(meta)
    print(f"  [location {LOCATION_ACTIVE_VERSION}] {season}: saved {path.name} ({pitcher_count} pitchers, "
          f"mean={norm_mean:.5f}, std={norm_std:.5f})")


# ---------------------------------------------------------------------------
# Deception+ v2b
# ---------------------------------------------------------------------------

DECEPTION_FEATURES = ["release_pos_x_as", "release_pos_z", "release_extension", "arm_angle"]
DECEPTION_SHRINKAGE = 300
# Mean raw prediction over 2021-2026 when the model was trained. Kept fixed so that adding pitches to this
# season never moves a past season's scores.
DECEPTION_GRAND_MEAN = 0.00029775054378136634


def score_deception(conn, season: int) -> pd.DataFrame:
    """One row per pitcher with 300+ usable pitches. The delivery is his season average; the prediction is the
    mean of the three models that never saw him in training (pitcher_id % 5 picks the fold)."""
    import lightgbm as lgb

    df = pd.read_sql("""
        SELECT pitcher_id, CAST(season AS TEXT) AS season, COUNT(*) * 1.0 AS n_pitches,
               AVG(CASE WHEN p_throws = 'R' THEN -release_pos_x ELSE release_pos_x END) AS release_pos_x_as,
               AVG(release_pos_z) AS release_pos_z, AVG(release_extension) AS release_extension,
               AVG(arm_angle) AS arm_angle
        FROM pitches
        WHERE season = ? AND pitch_type NOT IN ('PO', 'UN', 'EP')
          AND release_pos_x IS NOT NULL AND release_pos_z IS NOT NULL AND release_extension IS NOT NULL
          AND arm_angle IS NOT NULL AND delta_run_exp IS NOT NULL
        GROUP BY pitcher_id HAVING COUNT(*) >= ?
    """, conn, params=(season, DECEPTION_MIN_PITCHES_SCORING))
    if len(df) < 2:
        return df.iloc[:0]
    df["raw_pred"] = 0.0
    for fold, rows in df.groupby(df["pitcher_id"] % 5):
        models = [lgb.Booster(model_file=str(ROOT / "models" / f"deception_plus_v2b_fold{fold}_rep{rep}.txt"))
                  for rep in range(3)]
        df.loc[rows.index, "raw_pred"] = sum(m.predict(rows[DECEPTION_FEATURES]) for m in models) / 3
    df["eb_weight"] = df["n_pitches"] / (df["n_pitches"] + DECEPTION_SHRINKAGE)
    df["shrunk_pred"] = df["eb_weight"] * df["raw_pred"] + (1 - df["eb_weight"]) * DECEPTION_GRAND_MEAN
    df["season_mean"], df["season_std"] = df["shrunk_pred"].mean(), df["shrunk_pred"].std()
    df["deception_plus_v2b"] = 100 - 10 * (df["shrunk_pred"] - df["season_mean"]) / df["season_std"]
    return df.drop(columns=DECEPTION_FEATURES)


def rescore_deception(conn, season: int, force: bool = False):
    from api.routers.deception_report import _SCORES_PATHS

    stored = pd.read_parquet(_SCORES_PATHS["v2b"])
    if season < 2021 or (not force and (stored["season"] == str(season)).any()):
        print(f"  [deception v2b] {season}: nothing to do")
        return
    scored = score_deception(conn, season)
    if scored.empty:
        print(f"  [deception v2b] {season}: no data, skipping")
        return
    _atomic_write_parquet(scored[stored.columns], LIVE_DIR / f"deception_plus_v2b_{season}.parquet")
    print(f"  [deception v2b] {season}: saved {len(scored)} pitchers")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

RESCORE_FNS = {
    "stuff": rescore_stuff,
    "tunneling": rescore_tunneling,
    "location": rescore_location,
    "deception": rescore_deception,
}


def main():
    parser = argparse.ArgumentParser(description="Rescore Stuff+/Tunneling+/Location+/Deception+ and write parquet caches.")
    parser.add_argument("--season", type=int, default=None,
                        help="Single season to score (default: all 2015-current).")
    parser.add_argument("--model", choices=[*RESCORE_FNS, "all"], default="all",
                        help="Which model to score (default: all).")
    parser.add_argument("--force", action="store_true",
                        help="Rescore even if past-season parquet already exists.")
    args = parser.parse_args()

    # The models prefer a saved score file; here they must score the pitches, not reload the file being replaced.
    score_parquet_cache.try_load_parquet = lambda name: None

    seasons = [args.season] if args.season else list(range(FIRST_SEASON, CURRENT_SEASON + 1))
    models = list(RESCORE_FNS.keys()) if args.model == "all" else [args.model]

    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    failed = []
    try:
        for season in seasons:
            force = args.force or (season == CURRENT_SEASON)
            print(f"\nSeason {season}:")
            for model in models:
                try:
                    RESCORE_FNS[model](conn, season, force=force)
                except Exception as e:
                    traceback.print_exc()
                    failed.append(f"{model} {season}: {type(e).__name__}: {e}")
    finally:
        conn.close()

    if failed:
        sys.exit("FAILED (the other models were saved):\n" + "\n".join(failed))
    print("\nDone.")


if __name__ == "__main__":
    main()
