"""Season-total stats that are not in the pitch data, into player_advanced_stats:

    wRC+, xFIP, WAR     MLB Stats API, "sabermetrics" stat group (playerPool=all lifts the
                        qualification bar). The WAR is FanGraphs' version (fWAR), not
                        Baseball-Reference's: Corbin Burnes' 2021 is 7.5 here and on
                        FanGraphs, 5.3 on Baseball-Reference. FanGraphs itself blocks scripts.
    ERA, position       MLB Stats API season stats (same code as the past-season backfill)
    Innings             MLB Stats API season stats, stored as outs
    Games batting       MLB Stats API season stats, hitting line only (a pitcher's games are not in it)
    Barrel%             Baseball Savant, stored 0-1 (the source is 0-100)
    Avg EV, Hard-Hit%   Baseball Savant (its average leaves out bunts, which the pitch data cannot)
    Arm strength        Baseball Savant, average throw velocity across positions
    Sprint speed, OAA   Baseball Savant
    Holding runners     Baseball Savant runs prevented via the running game. This leaderboard
                        ignores any season filter and serves only the live season, so rows
                        from another year are dropped.

Runs in every data refresh (api/pull.py): nightly at 4 AM, and at startup.

    python pulls/daily/pull_season_stats.py [SEASON]

Each column is replaced as a whole, so a revised or withdrawn number never lingers. A source that
comes back empty leaves its column as it was. Players a source does not list stay NULL: the API
falls back to a pitch-level approximation (wRC+/xFIP/Barrel%) or shows "-".
"""
import csv
import io
import os
import sqlite3
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from config.model_policy import CURRENT_SEASON  # noqa: E402
from pulls.annual.backfill_career_stats import _fetch_era, _fetch_positions  # noqa: E402

DB_PATH = os.environ.get("DB_PATH", "mlb_data.db")
STATS_URL = "https://statsapi.mlb.com/api/v1/stats"
SAVANT_URL = "https://baseballsavant.mlb.com/leaderboard"


def _sabermetrics(season, group):
    """{player_id: stat dict} for every player in the group."""
    resp = requests.get(STATS_URL, params={
        "stats": "sabermetrics", "group": group, "season": season,
        "sportId": 1, "limit": 2000, "playerPool": "all",
    }, timeout=30)
    resp.raise_for_status()
    stats = resp.json().get("stats") or [{}]
    return {s["player"]["id"]: s["stat"] for s in stats[0].get("splits", [])}


def _savant(board, column, scale=1, only_year=None, **params):
    """{player_id: value} from one column of a Baseball Savant leaderboard CSV."""
    resp = requests.get(f"{SAVANT_URL}/{board}", params={**params, "csv": "true"},
                        headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
    resp.raise_for_status()
    rows = csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig")))
    return {int(r["player_id"]): float(r[column]) * scale for r in rows
            if r.get(column) and (only_year is None or r["end_year"] == str(only_year))}


# Rates Savant computes from the same pitches; the percentile pools use these
# official values instead of their own counts (analytics/percentiles.py).
SAVANT_RATES = {"k_pct": "k_percent", "bb_pct": "bb_percent", "whiff_pct": "whiff_percent",
                "chase_pct": "oz_swing_percent", "zone_pct": "in_zone_percent"}


def _savant_rates(season, kind):
    """{"k_pct_<kind>": {player_id: rate}, ...} from one custom-leaderboard request."""
    resp = requests.get(f"{SAVANT_URL}/custom", params={
        "year": season, "type": kind, "min": 1, "csv": "true", "selections": ",".join(SAVANT_RATES.values()),
    }, headers={"User-Agent": "Mozilla/5.0"}, timeout=120)
    resp.raise_for_status()
    rows = list(csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig"))))
    suffix = "batting" if kind == "batter" else "pitching"
    return {f"{ours}_{suffix}": {int(r["player_id"]): float(r[theirs]) / 100 for r in rows if r.get(theirs)}
            for ours, theirs in SAVANT_RATES.items()}


def _season_stat(season, group, key):
    """{player_id: value} from the official season line, one row per player with all his teams together."""
    resp = requests.get(STATS_URL, params={
        "stats": "season", "group": group, "season": season,
        "sportId": 1, "limit": 3000, "playerPool": "all",
    }, timeout=30)
    resp.raise_for_status()
    stats = resp.json().get("stats") or [{}]
    return {s["player"]["id"]: s["stat"][key] for s in stats[0].get("splits", [])}


def _columns(season):
    """Every season stat from its official source, as {column in player_advanced_stats: {player_id: value}}."""
    hitting, pitching = _sabermetrics(season, "hitting"), _sabermetrics(season, "pitching")

    def pick(stats, key):
        return {pid: s[key] for pid, s in stats.items() if s.get(key) is not None}

    return {
        "wrc_plus": pick(hitting, "wRcPlus"),
        "war_batting": pick(hitting, "war"),
        "xfip": pick(pitching, "xfip"),
        "war_pitching": pick(pitching, "war"),
        "era": {pid: float(s["era"]) for pid, s in _fetch_era(season).items()},
        "outs_pitched": _season_stat(season, "pitching", "outs"),
        "games_batting": _season_stat(season, "hitting", "gamesPlayed"),
        "primary_position": _fetch_positions(season),
        "barrel_pct_batting": _savant("statcast", "brl_percent", 0.01, type="batter", year=season, min=1),
        "barrel_pct_pitching": _savant("statcast", "brl_percent", 0.01, type="pitcher", year=season, min=1),
        "avg_ev_batting": _savant("statcast", "avg_hit_speed", type="batter", year=season, min=1),
        "avg_ev_pitching": _savant("statcast", "avg_hit_speed", type="pitcher", year=season, min=1),
        "hard_hit_pct_batting": _savant("statcast", "ev95percent", type="batter", year=season, min=1),
        "arm_strength": _savant("arm-strength", "arm_overall", year=season),
        "sprint_speed": _savant("sprint_speed", "sprint_speed", year=season, position="", team="", min=1),
        "oaa": _savant("outs_above_average", "outs_above_average", type="Fielder", startYear=season,
                       endYear=season, split="no", team="", range="year", min=1, pos="", roles="", viz="hide"),
        "running_game_runs_prevented": _savant("pitcher-running-game", "runs_prevented_on_running_attr",
                                               only_year=season),
        **_savant_rates(season, "batter"),
        **_savant_rates(season, "pitcher"),
    }


def run(season=CURRENT_SEASON, db_path=DB_PATH):
    save(season, _columns(season), db_path)


def save(season, columns, db_path=DB_PATH):
    """Replaces each column whole, so a player who dropped off a source loses the old value. A column that comes
    back with less than half of what is stored is kept as it was, and reported at the end as an error."""
    conn = sqlite3.connect(db_path)
    try:
        existing = {row[1] for row in conn.execute("PRAGMA table_info(player_advanced_stats)")}
        for column in columns.keys() - existing:
            conn.execute(f"ALTER TABLE player_advanced_stats ADD COLUMN {column} REAL")
        short = []
        for column, values in columns.items():
            stored = conn.execute(f"SELECT COUNT({column}) FROM player_advanced_stats WHERE season = ?", (season,)).fetchone()[0]
            if len(values) < stored / 2:  # a season only gains players, so the source answered with part of it
                short.append(f"{column} ({len(values)} players, {stored} stored)")
                continue
            if not values:
                continue
            conn.execute(f"UPDATE player_advanced_stats SET {column} = NULL WHERE season = ?", (season,))
            conn.executemany(
                f"INSERT INTO player_advanced_stats (player_id, season, {column}) VALUES (?, ?, ?) "
                f"ON CONFLICT(player_id, season) DO UPDATE SET {column} = excluded.{column}",
                [(pid, season, value) for pid, value in values.items()])
        conn.commit()
    finally:
        conn.close()
    print(f"Season stats {season}: " + ", ".join(f"{c} {len(v)}" for c, v in columns.items()))
    if short:
        raise RuntimeError("incomplete answers, stored values kept: " + ", ".join(short))


if __name__ == "__main__":
    run(int(sys.argv[1]) if len(sys.argv) > 1 else CURRENT_SEASON)
