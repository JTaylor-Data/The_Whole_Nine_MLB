"""/api/roster-board/* - data for the offseason roster board page.

Self-contained so the page can be unplugged: remove this router's
include line in api/main.py, its line in api/warmup.py and the nav link,
and nothing else changes.
Reads only tables the nightly pull already fills (ages come from the shared
analytics/ages.py).
"""
import sqlite3

from fastapi import APIRouter, Depends, HTTPException

from analytics.ages import ages_for
from config.season_calendar import il_shows
from api.cache import ttl_cache
from api.db import get_conn
from api.routers.players import _pitcher_roles, _stuff_plus_table

router = APIRouter(prefix="/api/roster-board")

LINEUP_SLOTS = ["C", "1B", "2B", "3B", "SS", "LF", "CF", "RF"]
ROTATION, BULLPEN, BENCH = 5, 8, 4

# The rosters table keeps rows for players who have left (upserts never
# delete), so "current" = rows from each team's latest pull date.
_CURRENT_40 = """
    SELECT r.team_id, r.player_id, r.player_name AS name, r.position, r.status_code,
           p.bats, p.throws
    FROM rosters r LEFT JOIN players p ON p.player_id = r.player_id
    WHERE r.roster_type = '40Man'
      AND substr(r.pulled_at, 1, 10) = (SELECT substr(MAX(pulled_at), 1, 10) FROM rosters x
                                        WHERE x.roster_type = '40Man' AND x.team_id = r.team_id)
"""


def _season(conn):
    return conn.execute("SELECT MAX(season) FROM pitches").fetchone()[0]


def _metrics(conn, season):
    """player_id -> ((batting WAR, pitching WAR), stuff_plus, plate appearances)."""
    war = {pid: (wb, wp) for pid, wb, wp in conn.execute(
        "SELECT player_id, war_batting, war_pitching FROM player_advanced_stats WHERE season = ?", (season,))}
    table = _stuff_plus_table(conn, season).reset_index()  # the player page's own Stuff+ table
    table["weighted"] = table["stuff_plus"] * table["n_pitches"]
    sums = table.groupby("pitcher_id")[["weighted", "n_pitches"]].sum()
    stuff = (sums["weighted"] / sums["n_pitches"]).to_dict()
    pa = dict(conn.execute(
        "SELECT batter_id, COUNT(DISTINCT game_id || '-' || at_bat_number) FROM pitches "
        "WHERE season = ? GROUP BY batter_id", (season,)).fetchall())
    return war, stuff, pa


def _war(row, war):
    """Batting WAR for a hitter (even one who mopped up an inning), pitching WAR for a pitcher, both for a
    two-way player. None when he has none."""
    batting, pitching = war.get(row["player_id"], (None, None))
    if row["position"] == "TWP":
        parts = [w for w in (batting, pitching) if w is not None]
        return sum(parts) if parts else None
    return pitching if row["position"] == "P" else batting


def _player(row, war, stuff, ages):
    pid = row["player_id"]
    w = _war(row, war)
    return {
        "player_id": pid, "name": row["name"], "position": row["position"], "age": ages.get(pid),
        "bats": row["bats"], "throws": row["throws"], "status_code": row["status_code"],
        "war": round(w, 1) if w is not None else None,
        "stuff_plus": round(stuff[pid]) if stuff.get(pid) is not None else None,
    }


@ttl_cache()
def _boards(conn):
    """Every team's projected roster (lineup, rotation, bullpen, bench, depth, injured) and the free agents, in one call."""
    season = _season(conn)
    war, stuff, pa = _metrics(conn, season)
    ages = ages_for(conn)
    roles = _pitcher_roles(conn, season)
    teams = {tid: {"team_id": tid, "name": name, "abbr": abbr, "division": div}
             for tid, name, abbr, div in conn.execute("SELECT team_id, name, abbreviation, division FROM teams")}
    rows_cur = conn.cursor()
    rows_cur.row_factory = sqlite3.Row
    by_team = {}
    for row in rows_cur.execute(_CURRENT_40).fetchall():
        by_team.setdefault(row["team_id"], []).append(row)

    def starts(r):
        pid = r["player_id"]
        return roles.at[pid, "games_started"] if pid in roles.index else 0

    def games(r):
        pid = r["player_id"]
        return roles.at[pid, "games_pitched"] if pid in roles.index else 0

    # The injured list lane follows the same rule as the player-page badge: in winter and spring only an
    # injury that outlasts the next Opening Day counts.
    returns = dict(conn.execute("SELECT player_id, min_return_date FROM il_status"))

    def injured(r):
        return (r["status_code"] or "").startswith("D") and il_shows(returns.get(r["player_id"]))

    out = {}
    for tid, rows in by_team.items():
        il = [r for r in rows if injured(r)]
        healthy = [r for r in rows if r not in il]
        hitters = sorted((r for r in healthy if r["position"] != "P"), key=lambda r: -pa.get(r["player_id"], 0))
        pitchers = [r for r in healthy if r["position"] == "P"]

        lineup, used = [], set()
        for slot in LINEUP_SLOTS:
            pick = next((r for r in hitters if r["position"] == slot and r["player_id"] not in used), None)
            if pick is None and slot in ("LF", "CF", "RF"):
                pick = next((r for r in hitters if r["position"] == "OF" and r["player_id"] not in used), None)
            if pick:
                used.add(pick["player_id"])
                lineup.append({**_player(pick, war, stuff, ages), "slot": slot})
        dh = next((r for r in hitters if r["player_id"] not in used), None)
        if dh:
            used.add(dh["player_id"])
            lineup.append({**_player(dh, war, stuff, ages), "slot": "DH"})
        rest_hitters = [r for r in hitters if r["player_id"] not in used]

        # Starters are pitchers who mostly started last season; both groups are then ordered by
        # last season's pitching WAR (Stuff+ breaks ties / ranks those with no WAR), so the ace
        # leads the rotation and the best reliever (usually the closer) leads the bullpen.
        def quality(r):
            w = _war(r, war)
            return (w if w is not None else -9, stuff.get(r["player_id"]) or 0)
        starters = [r for r in pitchers if starts(r) > 0 and starts(r) >= games(r) / 2]
        rotation = sorted(starters, key=quality, reverse=True)[:ROTATION]
        rp = sorted((r for r in pitchers if r not in rotation and games(r) > 0), key=quality, reverse=True)
        rp += [r for r in pitchers if r not in rotation and games(r) == 0]
        bullpen = rp[:BULLPEN]

        out[tid] = {
            **teams.get(tid, {"team_id": tid}),
            "lineup": lineup,
            "rotation": [_player(r, war, stuff, ages) for r in rotation],
            "bullpen": [_player(r, war, stuff, ages) for r in bullpen],
            "bench": [_player(r, war, stuff, ages) for r in rest_hitters[:BENCH]],
            "depth": [_player(r, war, stuff, ages) for r in rest_hitters[BENCH:] + rp[BULLPEN:]],
            "il": [_player(r, war, stuff, ages) for r in il],
        }

    # Free agents: played this season, on no current 40-man. ex-team = last team in players.
    on_40 = {r["player_id"] for rows in by_team.values() for r in rows}
    active = set(pa) | set(roles.index)
    fa_rows = rows_cur.execute(
        "SELECT p.player_id, p.name, p.position, p.bats, p.throws, NULL AS status_code, "
        "CAST(p.team_id AS INTEGER) AS ex_team_id FROM players p").fetchall()
    free_agents = []
    for r in fa_rows:
        pid = r["player_id"]
        if pid in active and pid not in on_40 and (pa.get(pid, 0) >= 100 or games(r) >= 15):
            free_agents.append({**_player(r, war, stuff, ages), "ex_team_id": r["ex_team_id"]})
    free_agents.sort(key=lambda p: -(p["war"] or 0))
    return {"season": season, "teams": out, "free_agents": free_agents,
            "team_list": sorted((t for t in teams.values() if t["team_id"] in out), key=lambda t: t["name"])}


@router.get("/teams")
def team_list(conn=Depends(get_conn)):
    return _boards(conn)["team_list"]


@router.get("/teams/{team_id}")
def team_board(team_id: int, conn=Depends(get_conn)):
    board = _boards(conn)["teams"].get(team_id)
    if board is None:
        raise HTTPException(404, "unknown team")
    return board


@router.get("/teams/{team_id}/moves")
def team_moves(team_id: int, conn=Depends(get_conn)):
    try:
        rows = conn.execute(
            "SELECT move_date, type_code, description FROM team_moves WHERE team_id = ? "
            "ORDER BY move_date DESC, description LIMIT 60", (team_id,)).fetchall()
    except sqlite3.OperationalError:  # table not created until the first pull
        return []
    return [{"date": d, "type": t, "text": x} for d, t, x in rows]


@router.get("/free-agents")
def free_agents(conn=Depends(get_conn)):
    return _boards(conn)["free_agents"]
