"""
Pulls the team-card snapshot (season + trailing-30-day OPS/ERA/bullpen ERA/
FIP for all 30 teams) into team_stats_snapshot, for the "click any team
logo" popup card.

FanGraphs was the original plan (per direct request) but is unreachable -
confirmed directly, both a plain `requests` call (even with a real browser
User-Agent) and a real headless-Playwright page load both get stuck on a
Cloudflare "Just a moment..." bot challenge page, not real data. Sourced
from the MLB Stats API instead: OPS and ERA are official numbers straight
from the team stats endpoint; FIP is self-computed with the standard
formula from official HR/BB/HBP/K/IP, with the constant set each run so the
league's FIP equals its ERA over the same games (the standard definition).

Bullpen ERA (sitCodes=rp) is season-only. Confirmed directly: the Stats
API's byDateRange stat type silently ignores sitCodes (returns identical
numbers with and without it - checked side by side, not assumed), and our
own pitch data has no earned/unearned distinction to self-compute ERA
from at all (documented dead end elsewhere in this project - see wpa.py).
No fabricated 30-day bullpen number; the card should show "season only"
for that one metric rather than guess.

Usage:
    python pulls/daily/pull_team_stats.py [SEASON]   # defaults to 2026
"""
import csv
import io
import json
import os
import re
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from pathlib import Path

import requests

DB_PATH = os.environ.get("DB_PATH") or str(Path(__file__).resolve().parent.parent.parent / "mlb_data.db")
STATSAPI_BASE = "https://statsapi.mlb.com/api/v1"
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent.parent))
from config.model_policy import CURRENT_SEASON as DEFAULT_SEASON  # noqa: E402  (bump CURRENT_SEASON, not this)
from pulls.checks import require  # noqa: E402
ROLLING_WINDOW_DAYS = 30


def _stat_block(team_id, season, group, stats_type, **params):
    url = f"{STATSAPI_BASE}/teams/{team_id}/stats"
    q = {"stats": stats_type, "group": group, "season": season, "sportId": 1, **params}
    resp = requests.get(url, params=q, timeout=20)
    resp.raise_for_status()
    data = resp.json()
    splits = data.get("stats", [{}])[0].get("splits") or []
    return splits[0]["stat"] if splits else {}


def _league_fips(stats):
    """FIP for each team's pitching stat block (None where a team has no innings)."""
    def components(s):
        return 13 * s["homeRuns"] + 3 * (s["baseOnBalls"] + s["hitByPitch"]) - 2 * s["strikeOuts"]

    played = [s for s in stats if s.get("outs")]
    if not played:
        return [None] * len(stats)
    constant = sum(9 * s["earnedRuns"] - components(s) for s in played) * 3 / sum(s["outs"] for s in played)
    return [round(components(s) * 3 / s["outs"] + constant, 2) if s.get("outs") else None for s in stats]


SAVANT = "https://baseballsavant.mlb.com/leaderboard"
SAVANT_HEADERS = {"User-Agent": "Mozilla/5.0"}


def _team_war(team_id, season):
    """fWAR earned for this team only (MLB's sabermetrics feed, per team stint), batting + pitching."""
    total = 0.0
    for group in ("hitting", "pitching"):
        resp = requests.get(f"{STATSAPI_BASE}/stats", params={
            "stats": "sabermetrics", "group": group, "season": season, "sportId": 1,
            "teamId": team_id, "limit": 500, "playerPool": "all"}, timeout=20)
        resp.raise_for_status()
        total += sum(s["stat"].get("war") or 0 for s in (resp.json().get("stats") or [{}])[0].get("splits", []))
    return round(total, 1)


def _park_factors(season):
    """{team_id: Savant runs park factor}, 3-year rolling; 1-year for a park too new for three."""
    out = {}
    for rolling in ("1", "3"):
        resp = requests.get(f"{SAVANT}/statcast-park-factors", params={
            "type": "year", "year": season, "batSide": "", "stat": "index_wOBA", "condition": "All",
            "rolling": rolling, "parks": "mlb"}, headers=SAVANT_HEADERS, timeout=60)
        resp.raise_for_status()
        block = re.search(r"var data = (\[.*?\]);", resp.text, re.S)
        if not block:  # no park factors published for the season yet
            continue
        data = json.loads(block.group(1))
        out.update({int(d["main_team_id"]): float(d["index_runs"]) for d in data})
    return out


def _baserunning_runs(season):
    """{team abbreviation: Savant baserunning run value}, summed over the team's runners."""
    resp = requests.get(f"{SAVANT}/baserunning-run-value", params={
        "game_type": "Regular", "n": "0", "season_end": season, "season_start": season, "split": "no",
        "team": "", "type": "Team", "with_team_only": "1", "csv": "true"}, headers=SAVANT_HEADERS, timeout=60)
    resp.raise_for_status()
    totals = {}
    for row in csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig"))):
        totals[row["team_name"]] = totals.get(row["team_name"], 0) + float(row["runner_runs_tot"])
    return {team: round(runs, 1) for team, runs in totals.items()}


def fetch_one_team(team_id, season, start_date, end_date):
    hitting = _stat_block(team_id, season, "hitting", "season")
    pitching = _stat_block(team_id, season, "pitching", "season")
    bullpen = _stat_block(team_id, season, "pitching", "statSplits", sitCodes="rp")
    hitting_30d = _stat_block(team_id, season, "hitting", "byDateRange", startDate=start_date, endDate=end_date)
    pitching_30d = _stat_block(team_id, season, "pitching", "byDateRange", startDate=start_date, endDate=end_date)

    def f(stat, key):
        v = stat.get(key)
        return float(v) if v not in (None, "-.--") else None

    return dict(
        team_id=team_id, season=season,
        ops=f(hitting, "ops"), era=f(pitching, "era"), bullpen_era=f(bullpen, "era"), pitching=pitching,
        ops_30d=f(hitting_30d, "ops"), era_30d=f(pitching_30d, "era"), pitching_30d=pitching_30d,
        war=_team_war(team_id, season),
    )


def run(season: int):
    """Rebuilds every team's card numbers: season and last-30-day stats, FIP, baserunning, WAR and park factor."""
    conn = sqlite3.connect(DB_PATH)
    team_ids = [r[0] for r in conn.execute("SELECT team_id FROM teams").fetchall()]
    if not team_ids:
        print("No teams in the `teams` table - run pull_teams.py first.")
        conn.close()
        return

    # The trailing window ends at the season's last game once it is over, not at an empty winter month.
    last_game = conn.execute("SELECT MAX(game_date) FROM games WHERE season = ?", (season,)).fetchone()[0]
    end = min(date.today(), date.fromisoformat(last_game)) if last_game else date.today()
    end_date = end.isoformat()
    start_date = (end - timedelta(days=ROLLING_WINDOW_DAYS)).isoformat()
    print(f"Pulling team stats for {len(team_ids)} teams (season {season}, "
          f"trailing {ROLLING_WINDOW_DAYS}d {start_date} to {end_date})...", flush=True)

    rows = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(fetch_one_team, tid, season, start_date, end_date): tid for tid in team_ids}
        for i, fut in enumerate(as_completed(futures), 1):
            rows.append(fut.result())
            if i % 10 == 0:
                print(f"  ...{i}/{len(team_ids)}")

    park_factors, baserunning = _park_factors(season), _baserunning_runs(season)
    abbreviations = dict(conn.execute("SELECT team_id, abbreviation FROM teams"))
    for row in rows:
        row["park_factor"] = park_factors.get(row["team_id"])
        row["baserunning_value"] = baserunning.get(abbreviations[row["team_id"]])
    existing = {r[1] for r in conn.execute("PRAGMA table_info(team_stats_snapshot)")}
    for column in {"war", "park_factor"} - existing:
        conn.execute(f"ALTER TABLE team_stats_snapshot ADD COLUMN {column} REAL")

    for column, block in (("fip", "pitching"), ("fip_30d", "pitching_30d")):
        for row, fip in zip(rows, _league_fips([r.pop(block) for r in rows])):
            row[column] = fip

    # A number this season already has must not come back blank for every team.
    stored = [c for c in ("ops", "era", "bullpen_era", "fip", "ops_30d", "era_30d", "fip_30d", "baserunning_value",
                          "war", "park_factor")
              if conn.execute(f"SELECT COUNT({c}) FROM team_stats_snapshot WHERE season = ?", (season,)).fetchone()[0]]
    require(rows, stored, "team stats")

    now = __import__("datetime").datetime.now().isoformat()
    conn.executemany(
        "INSERT INTO team_stats_snapshot (team_id, season, pulled_at, ops, era, bullpen_era, fip, "
        "ops_30d, era_30d, fip_30d, baserunning_value, war, park_factor) VALUES (:team_id, :season, :pulled_at, "
        ":ops, :era, :bullpen_era, :fip, :ops_30d, :era_30d, :fip_30d, :baserunning_value, :war, :park_factor) "
        "ON CONFLICT(team_id) DO UPDATE SET season=excluded.season, pulled_at=excluded.pulled_at, "
        "ops=excluded.ops, era=excluded.era, bullpen_era=excluded.bullpen_era, fip=excluded.fip, "
        "ops_30d=excluded.ops_30d, era_30d=excluded.era_30d, fip_30d=excluded.fip_30d, "
        "baserunning_value=excluded.baserunning_value, war=excluded.war, park_factor=excluded.park_factor",
        [dict(r, pulled_at=now) for r in rows],
    )
    conn.commit()
    conn.close()
    print(f"\nUpserted {len(rows)} teams into team_stats_snapshot.")


if __name__ == "__main__":
    season = int(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SEASON
    run(season)
