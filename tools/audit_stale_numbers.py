"""Compares the stored numbers with their official sources, season by season. Read-only.

    python tools/audit_stale_numbers.py            # every season, 2015 to now
    python tools/audit_stale_numbers.py 2026       # one season
    python tools/audit_stale_numbers.py --weekly   # what api/pull.py runs each Monday: every season, but
                                                   # only the current one gets the slow pitch-data checks

Covers every rostered player's height and weight, the season stats (WAR, wRC+, xFIP, ERA, innings, position, Barrel%, exit velocity, arm strength, sprint
speed, OAA, holding runners), the rates worked out from the pitch data (K%, BB%, Whiff%, Chase%, Zone%), awards, when each daily table was last refreshed, pitch totals (HR, K, batters faced),
every hitter's hits (catches changed rulings), game counts, the saved percentile pools, and how much of
each season the model score files cover. Prints one line per mismatch, so a
clean season prints only its heading. Exits 1 if anything is out of date.
"""
import io
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from config import pull_schedule  # noqa: E402
from config.model_policy import CURRENT_SEASON, EARLIEST_SEASON  # noqa: E402
from analytics.percentile_cache import _pool_path, _pool_version  # noqa: E402
from analytics.score_parquet_cache import score_path  # noqa: E402
from pulls.daily import pull_awards, pull_player_body, pull_season_stats  # noqa: E402
from pulls.daily.pull_players_games import PEOPLE_BATCH_SIZE, chunked  # noqa: E402

DB_PATH = os.environ.get("DB_PATH", "mlb_data.db")
API = "https://statsapi.mlb.com/api/v1"
TOLERANCE = {"wrc_plus": 0.75, "oaa": 1, "war_batting": 0.15, "war_pitching": 0.15}  # sources keep making tiny revisions
POOL_COLUMNS = {  # saved percentile pool column -> player_advanced_stats column (all-batters view)
    "pitcher": {"xfip": "xfip", "barrel_pct": "barrel_pct_pitching",
                "avg_exit_velo": "avg_ev_pitching", "holding_runners": "running_game_runs_prevented"},
    "batter": {"barrel_pct": "barrel_pct_batting", "avg_exit_velo": "avg_ev_batting", "sprint_speed": "sprint_speed", "oaa": "oaa",
               "arm_strength": "arm_strength"},
}
# saved percentile pool column -> the same rate on Savant's custom leaderboard
SAVANT_RATES = {"k_pct": "k_percent", "bb_pct": "bb_percent", "whiff_pct": "whiff_percent",
                "chase_pct": "oz_swing_percent", "zone_pct": "in_zone_percent"}
MODEL_FILES = {"Stuff+": "stuff_plus_v5", "Location+": "location_plus_v3"}
# table -> (timestamp column, the pull step that writes it). il_status is left out: it is empty all winter.
REFRESHED_BY = {
    "ingested_dates": ("ingested_at", "checking for new pitch data"),
    "rosters": ("pulled_at", "updating rosters + schedule via MLB Stats API"),
    "team_stats_snapshot": ("pulled_at", "updating team stats"),
    "prospects": ("updated_at", "updating prospect rankings + scouting"),
    "prospect_scouting": ("updated_at", "updating prospect rankings + scouting"),
}
DAYS_ALLOWED = {pull_schedule.DAILY: 2, pull_schedule.MONDAYS: 8}  # a step that is off for the season is not checked


def check_tables(conn):
    problems = 0
    for table, (column, step) in REFRESHED_BY.items():
        days = DAYS_ALLOWED.get(pull_schedule.cadence(step))
        if days is None:
            continue
        last = conn.execute(f"SELECT MAX({column}) FROM {table}").fetchone()[0]
        when = datetime.fromisoformat(last) if last else None
        if when is not None and when.tzinfo is None:
            when = when.astimezone()
        if when is None or datetime.now(timezone.utc) - when > timedelta(days=days):
            problems += 1
            print(f"  {table}: last refreshed {last}, expected within {days} days")
    return problems


def compare(label, live, stored, tolerance=0.005):
    missing, extra = set(live) - set(stored), set(stored) - set(live)
    both = set(live) & set(stored)
    if live and isinstance(next(iter(live.values())), str):
        off, worst = [i for i in both if live[i] != stored[i]], ""
    else:
        gaps = {i: abs(live[i] - stored[i]) for i in both}
        off = [i for i, gap in gaps.items() if gap > tolerance]
        worst = f", largest gap {max(gaps.values()):.3g}" if off else ""
    if not (missing or extra or off):
        return 0
    print(f"  {label}: {len(off)} of {len(live)} differ{worst}; {len(missing)} missing; {len(extra)} no longer listed")
    return 1


def check_body(conn):
    """Stored heights and weights of everyone on a roster against the Stats API, which is where
    Savant's player pages get them too."""
    ids = sorted(r[0] for r in conn.execute("SELECT DISTINCT player_id FROM rosters").fetchall())
    live = {i: (h, w) for batch in chunked(ids, PEOPLE_BATCH_SIZE) for i, h, w, _ in pull_player_body._fetch_batch(batch)}
    stored = {i: (h, w) for i, h, w in conn.execute("SELECT player_id, height_in, weight_lb FROM player_body")}
    problems = 0
    for label, n in (("height", 0), ("weight", 1)):
        problems += compare(f"player_body {label}", {i: v[n] for i, v in live.items() if v[n]},
                            {i: stored[i][n] for i in live if i in stored and stored[i][n]}, 0)
    return problems


def official_splits(group, season):
    resp = requests.get(f"{API}/stats", params={"stats": "season", "group": group, "season": season, "sportId": 1,
                                                "limit": 3000, "playerPool": "all"}, timeout=60)
    resp.raise_for_status()
    return resp.json()["stats"][0]["splits"]


def audit(conn, season, pitch_checks=True):
    """Compares one season with its official sources and prints what differs. Returns the number of problems."""
    print(season)
    problems = 0
    for column, live in pull_season_stats._columns(season).items():
        stored = dict(conn.execute(
            f"SELECT player_id, {column} FROM player_advanced_stats WHERE season = ? AND {column} IS NOT NULL", (season,)))
        if live:
            problems += compare(column, live, stored, TOLERANCE.get(column, 0.005))
        elif stored and column != "running_game_runs_prevented":  # that source serves only the live season
            print(f"  {column}: {len(stored)} stored, source returned nothing")

    live = set()
    for award_id, name in pull_awards.AWARD_IDS.items():
        resp = requests.get(pull_awards.BASE_URL.format(award_id=award_id), params={"season": season}, timeout=30)
        if resp.ok:
            live |= {(a["player"]["id"], name) for a in resp.json().get("awards", []) if a.get("player", {}).get("id")}
    stored = set(conn.execute("SELECT player_id, award FROM player_awards WHERE season = ?", (season,)))
    if live != stored:
        problems += 1
        print(f"  awards: {len(live - stored)} missing, {len(stored - live)} no longer listed")

    problems += audit_pools(conn, season)
    return problems + (audit_pitches(conn, season) if pitch_checks else 0)


def audit_pitches(conn, season):
    """Checks the pitch table against official season totals, and that the model scores cover the pitches."""
    problems = 0
    ours = conn.execute("SELECT SUM(events = 'home_run'), SUM(events LIKE 'strikeout%'), "
                        "SUM(events IS NOT NULL AND events NOT IN ('truncated_pa', '')), COUNT(DISTINCT game_id) "
                        "FROM pitches WHERE season = ?", (season,)).fetchone()
    pitching = official_splits("pitching", season)
    official = [sum(s["stat"].get(k) or 0 for s in pitching) for k in ("homeRuns", "strikeOuts", "battersFaced")]
    for label, a, b in zip(("home runs", "strikeouts", "batters faced"), official, ours):
        if a != b:
            problems += abs(a - b) > 0.001 * a
            print(f"  {label}: official {a:,}, stored {b:,}")
    hits = {s["player"]["id"]: s["stat"]["hits"] for s in official_splits("hitting", season) if s["stat"].get("hits")}
    problems += compare("hits by hitter", hits, dict(conn.execute(
        "SELECT batter_id, COUNT(*) FROM pitches WHERE season = ? "
        "AND events IN ('single', 'double', 'triple', 'home_run') GROUP BY 1", (season,))))
    no_angle = conn.execute("SELECT AVG(arm_angle IS NULL) FROM pitches WHERE season = ? "
                            "AND game_date < date('now', '-14 days')", (season,)).fetchone()[0]
    if season >= 2021 and no_angle and no_angle > 0.05:
        problems += 1
        print(f"  arm angle: missing on {no_angle:.0%} of pitches")
    unscored = conn.execute("SELECT COUNT(DISTINCT p.game_id) FROM pitches p LEFT JOIN games g ON g.game_id = p.game_id "
                            "WHERE p.season = ? AND g.final_score IS NULL", (season,)).fetchone()[0]
    if unscored:
        problems += 1
        print(f"  games: {unscored} of {ours[3]} have no final score")

    thrown = pd.read_sql("SELECT pitcher_id, COUNT(*) AS n FROM pitches WHERE season = ? GROUP BY 1 HAVING n >= 300",
                         conn, params=(season,)).set_index("pitcher_id")["n"]
    scored = {}
    for name, stem in MODEL_FILES.items():
        path = score_path(f"{stem}_{season}.parquet")
        if path.exists():
            scored[name] = pd.read_parquet(path, columns=["pitcher_id"]).groupby("pitcher_id").size()
    deception = pd.read_parquet(ROOT / "diagnostics" / "deception_v2" / "deception_v2b_scores.parquet")
    deception = deception[deception["season"].astype(int) == season]
    if len(deception):
        scored["Deception+"] = deception.set_index("pitcher_id")["n_pitches"]
    for name, counts in scored.items():
        covered = counts.reindex(thrown.index).fillna(0).sum() / thrown.sum()
        if covered < 0.95:
            problems += 1
            print(f"  {name}: scores cover {covered:.0%} of pitches")
    return problems


def audit_pools(conn, season):
    """Checks the saved percentile pools against the database and Savant's own rates."""
    problems = 0
    version = _pool_version(conn, season)
    for kind, columns in POOL_COLUMNS.items():
        path = _pool_path(season, kind, None, version)
        if path.exists():  # absent while new pitches wait for tonight's rebuild
            pool = pd.read_parquet(path)
            for pool_column, column in columns.items():
                stored = dict(conn.execute(
                    f"SELECT player_id, {column} FROM player_advanced_stats WHERE season = ? AND {column} IS NOT NULL", (season,)))
                stored = {i: v for i, v in stored.items() if i in pool.index}
                kept = pool[pool_column].dropna().to_dict()
                problems += compare(f"percentile pool {kind} {pool_column}", stored,
                                    {i: v for i, v in kept.items() if i in stored})
            resp = requests.get("https://baseballsavant.mlb.com/leaderboard/custom", headers={"User-Agent": "Mozilla/5.0"},
                                params={"year": season, "type": kind, "min": 50, "csv": "true",
                                        "selections": ",".join(SAVANT_RATES.values())}, timeout=120)
            resp.raise_for_status()
            official = pd.read_csv(io.BytesIO(resp.content)).set_index("player_id")
            for pool_column, rate in SAVANT_RATES.items():
                live = official[rate].reindex(pool.index).dropna()
                problems += compare(f"{kind} {pool_column} vs Savant", live.to_dict(),
                                    (pool[pool_column] * 100).loc[live.index].to_dict(), 0.25)
    return problems


def main():
    weekly = "--weekly" in sys.argv
    seasons = [int(a) for a in sys.argv[1:] if a.isdigit()] or range(EARLIEST_SEASON, CURRENT_SEASON + 1)
    conn = sqlite3.connect(f"file:{Path(DB_PATH).resolve().as_posix()}?mode=ro", uri=True)
    print("tables")
    problems = check_tables(conn) + check_body(conn)
    for season in seasons:
        try:
            problems += audit(conn, season, pitch_checks=not weekly or season == CURRENT_SEASON)
        except requests.RequestException as e:  # one source being down must not hide the other seasons
            problems += 1
            print(f"  could not be checked: {e}")
    print(f"\n{problems} thing(s) out of date." if problems else "\nEverything matches its source.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
