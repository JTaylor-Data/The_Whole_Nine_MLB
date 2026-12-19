"""/api/winter-leagues/* - winter league scores and box scores for the Games tab,
the day's best lines for Top Performers, and the winter tabs of Standings.

Self-contained: everything is read live from the MLB Stats API and held in
small short-lived caches, nothing is stored. To unplug, see
docs/architecture/winter_leagues.md.
"""
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from fastapi import APIRouter, Depends, HTTPException

from api.cache import ttl_cache, ttl_cache_all_args
from api.db import get_conn
from api.routers.top_performers import _batter_score, _pitcher_score

router = APIRouter(prefix="/api/winter-leagues")

API = "https://statsapi.mlb.com/api/v1"
TIMEOUT = 6  # seconds
TZ = ZoneInfo("America/Toronto")

# League ids from /api/v1/leagues?sportId=17, in display order.
LEAGUES = {
    131: {"abbr": "LIDOM", "country": "Dominican Republic"},
    135: {"abbr": "LVBP", "country": "Venezuela"},
    132: {"abbr": "LMP", "country": "Mexico"},
}
_SCHEDULE = {"sportId": 17, "leagueId": ",".join(map(str, LEAGUES))}

_GAME_FIELDS = (
    "dates,date,games,gamePk,gameDate,gameType,seriesDescription,doubleHeader,gameNumber,"
    "status,abstractGameState,detailedState,reason,startTimeTBD,venue,name,"
    "teams,away,home,score,team,id,abbreviation,league,"
    "linescore,currentInning,inningState,innings,num,runs,hits,errors")
_BOX_FIELDS = (
    "teams,away,home,batters,pitchers,players,person,id,fullName,position,allPositions,abbreviation,"
    "battingOrder,stats,seasonStats,batting,pitching,note,atBats,runs,hits,rbi,baseOnBalls,strikeOuts,"
    "homeRuns,stolenBases,ops,era,inningsPitched,earnedRuns")


# --- Stats API access ---

class StatsApiDown(Exception):
    pass


# After a failed call, fail fast for a while: otherwise every visitor during an
# MLB outage would hold a server thread for the full timeout.
_COOLDOWN = 30
_down_until = 0.0

# One shared session keeps connections to MLB open: a new secure connection per
# box score was most of the CPU cost of a page view.
_session = requests.Session()


def _get(path, **params):
    global _down_until
    if time.monotonic() < _down_until:
        raise StatsApiDown
    try:
        resp = _session.get(f"{API}/{path}", params=params, timeout=TIMEOUT)
        resp.raise_for_status()
        return resp.json()
    except (requests.RequestException, ValueError) as err:
        _down_until = time.monotonic() + _COOLDOWN
        raise StatsApiDown from err


# --- When the Games tab shows winter leagues ---

def _today():
    return datetime.now(TZ).date()


@ttl_cache_all_args(6 * 3600)
def _season_dates(year):
    seasons = _get("seasons", sportId=1, season=year).get("seasons")
    return seasons[0] if seasons else {}


def _season_date(year, field, fallback):
    try:
        return date.fromisoformat(_season_dates(year)[field])
    except (StatsApiDown, KeyError, ValueError):
        return fallback


@ttl_cache_all_args(600)
def _window(today):
    """(first day, last day) of the winter view for the offseason around `today`:
    the day after the World Series ends to two weeks before Opening Day.
    None from April to September, without asking the API."""
    if 4 <= today.month <= 9:
        return None
    year = today.year if today.month >= 10 else today.year - 1
    series_end = _season_date(year, "postSeasonEndDate", date(year, 11, 4))
    opening_day = _season_date(year + 1, "regularSeasonStartDate", date(year + 1, 3, 25))
    return series_end + timedelta(days=1), opening_day - timedelta(days=15)


def _active_window():
    today = _today()
    window = _window(today)
    return window if window and window[0] <= today <= window[1] else None


# --- Games ---

@ttl_cache_all_args(3600)
def _game_days(start, end):
    """Dates with at least one game; a couple of KB for a whole winter."""
    data = _get("schedule", **_SCHEDULE, startDate=start, endDate=end, fields="dates,date")
    return [d["date"] for d in data.get("dates", [])]


def _start_time(game):
    if game["status"].get("startTimeTBD"):
        return "Time TBD"
    start = datetime.fromisoformat(game["gameDate"].replace("Z", "+00:00")).astimezone(TZ)
    return start.strftime("%I:%M %p").lstrip("0") + " ET"


def _status(game):
    """(state, text), state being scheduled, live, final or off (postponed/cancelled)."""
    status, line = game["status"], game.get("linescore", {})
    detail, reason = status["detailedState"], status.get("reason")
    if detail.startswith(("Postponed", "Cancelled")):
        return "off", f"{detail.split(':')[0]} ({reason})" if reason else detail
    if status["abstractGameState"] == "Final":
        inning = line.get("currentInning", 9)
        text = "Final" if inning == 9 else f"Final/{inning}"
        return "final", f"{text} ({reason})" if reason else text
    if status["abstractGameState"] == "Live":
        if detail == "In Progress" and line.get("currentInning"):
            return "live", f"{line.get('inningState', '')} {line['currentInning']}".strip()
        return "live", detail
    time_text = _start_time(game)
    return "scheduled", f"{time_text} ({detail})" if detail.startswith("Delayed") else time_text


def _game_team(game, side):
    entry = game["teams"][side]
    team, line = entry["team"], game.get("linescore", {})
    totals = line.get("teams", {}).get(side, {})
    return {
        "team_id": team["id"], "name": team["name"], "abbr": team.get("abbreviation", ""),
        "runs": entry.get("score"), "hits": totals.get("hits"), "errors": totals.get("errors"),
        "innings": [inning.get(side, {}).get("runs") for inning in line.get("innings", [])],
    }


@ttl_cache_all_args(60, max_entries=40)
def _games(day):
    data = _get("schedule", **_SCHEDULE, date=day, hydrate="team,linescore", fields=_GAME_FIELDS)
    games = []
    for game in (g for d in data.get("dates", []) for g in d["games"]):
        league_id = game["teams"]["home"]["team"].get("league", {}).get("id")
        if league_id not in LEAGUES:  # e.g. an all-star game hosted by another league
            continue
        state, text = _status(game)
        games.append({
            "game_pk": game["gamePk"], "league": LEAGUES[league_id]["abbr"], "state": state, "status": text,
            "round": game.get("seriesDescription") if game["gameType"] != "R" else None,
            "game_number": game.get("gameNumber") if game.get("doubleHeader", "N") != "N" else None,
            "venue": game.get("venue", {}).get("name"),
            "away": _game_team(game, "away"), "home": _game_team(game, "home"),
        })
    return games


# --- Box score ---

def _box_team(team, known):
    def rows(ids, group, keys, season_key):
        out = []
        for pid in ids:
            player = team["players"].get(f"ID{pid}", {})
            stats = player.get("stats", {}).get(group)
            if not stats:
                continue
            row = {key: stats.get(key) for key in keys}
            row.update(
                player_id=pid if pid in known else None,
                name=player["person"]["fullName"], note=stats.get("note"),
                season=player.get("seasonStats", {}).get(group, {}).get(season_key))
            if group == "batting":
                row["position"] = "-".join(p["abbreviation"] for p in player.get("allPositions", []))
                # "300" started in the 3 spot, "301" replaced him
                row["substitute"] = not player["battingOrder"].endswith("00")
            out.append(row)
        return out

    hitters = [pid for pid in team["batters"] if team["players"].get(f"ID{pid}", {}).get("battingOrder")]
    return {
        "batting": rows(hitters, "batting",
                        ("atBats", "runs", "hits", "rbi", "baseOnBalls", "strikeOuts", "homeRuns",
                         "stolenBases"), "ops"),
        "pitching": rows(team["pitchers"], "pitching",
                         ("inningsPitched", "hits", "runs", "earnedRuns", "baseOnBalls", "strikeOuts", "homeRuns"),
                         "era"),
    }


def _fetch_box(game_pk):
    return _get(f"game/{game_pk}/boxscore", fields=_BOX_FIELDS)["teams"]


def _shape_box(conn, teams):
    ids = [pid for side in teams.values() for pid in {*side["batters"], *side["pitchers"]}]
    marks = ",".join("?" * len(ids))
    known = {r[0] for r in conn.execute(f"SELECT player_id FROM players WHERE player_id IN ({marks})", ids)}
    return {side: _box_team(teams[side], known) for side in ("away", "home")}


@ttl_cache(60, max_entries=40)
def _box_score(conn, game_pk):
    return _shape_box(conn, _fetch_box(game_pk))


# --- Top performers ---

TOP_N = 10


def _performer(player, role, game, side):
    """One leaderboard row, with the stat names the MLB Top Performers page uses."""
    team, opponent = game[side], game["home" if side == "away" else "away"]
    if role == "batter":
        stats = {"ab": player["atBats"], "h": player["hits"], "hr": player["homeRuns"], "rbi": player["rbi"],
                 "sb": player["stolenBases"]}
    else:
        stats = {"ip": player["inningsPitched"], "h": player["hits"], "k": player["strikeOuts"],
                 "r": player["runs"], "er": player["earnedRuns"]}
    stats = {key: value or 0 for key, value in stats.items()}
    score = _batter_score(stats) if role == "batter" else _pitcher_score(stats)
    stats["season_ops" if role == "batter" else "season_era"] = player["season"]
    return {"player_id": player["player_id"], "name": player["name"], "role": role, "team_id": team["team_id"],
            "league": game["league"], "opponent": f"{'vs' if side == 'home' else '@'} {opponent['abbr'] or opponent['name']}",
            "stats": stats, "score": round(score, 1)}


# The finished games are part of the key, so the list is rebuilt when another game ends.
@ttl_cache(6 * 3600, max_entries=20)
def _leaders(conn, day, finished):
    """Top 10 of hitters and pitchers together, overall and per league, by the
    same score as the MLB page."""
    games = [g for g in _games(day) if g["game_pk"] in finished]
    with ThreadPoolExecutor(max_workers=4) as pool:
        boxes = list(pool.map(_fetch_box, [g["game_pk"] for g in games]))
    rows = []
    for game, teams in zip(games, boxes):
        for side, team in _shape_box(conn, teams).items():
            rows += [_performer(p, "batter", game, side) for p in team["batting"]]
            rows += [_performer(p, "pitcher", game, side) for p in team["pitching"]]
    rows.sort(key=lambda r: -r["score"])
    return {"ALL": rows[:TOP_N], **{league["abbr"]: [r for r in rows if r["league"] == league["abbr"]][:TOP_N]
                                    for league in LEAGUES.values()}}


# --- Routes ---

def _unavailable():
    return HTTPException(503, "MLB's stats service isn't responding.")


def _checked_day(day):
    """Only dates in the current winter are looked up (October on, so the weeks
    of winter ball played during the MLB playoffs can be browsed too)."""
    window = _active_window()
    if not window or not date(window[0].year, 10, 1) <= day <= window[1]:
        raise HTTPException(404, "No winter league games for this date.")
    return day.isoformat()


# --- Standings ---

# Puerto Rico and the Caribbean Series are on the Standings page only.
STANDINGS_LEAGUES = {
    **LEAGUES,
    133: {"abbr": "LBPRC", "country": "Puerto Rico"},
    162: {"abbr": "Caribbean Series", "country": None},
}
# These two play a second stage in January as a round robin. (The others use game
# type "L" for semifinal series, which have no table.)
ROUND_ROBIN_LEAGUES = (131, 135)
_STANDINGS_FIELDS = (
    "records,league,id,teamRecords,team,name,wins,losses,runDifferential,streak,streakCode,splitRecords,type")
_ROUND_ROBIN_FIELDS = "dates,date,games,teams,home,away,team,id,name,league,score,isWinner"


def _standings_table(rows):
    """Best record first, with games back from first place (MLB's own gamesBack is
    measured from the last playoff spot in these leagues)."""
    for row in rows:
        played = row["wins"] + row["losses"]
        row["win_pct"] = round(row["wins"] / played, 3) if played else 0.0
    rows.sort(key=lambda r: (-r["win_pct"], -r["wins"]))
    for row in rows:
        row["games_back"] = (rows[0]["wins"] - row["wins"] + row["losses"] - rows[0]["losses"]) / 2
    return rows


def _regular_season(records):
    rows = []
    for rec in records:
        splits = {s["type"]: f"{s['wins']}-{s['losses']}" for s in rec.get("records", {}).get("splitRecords", [])}
        rows.append({
            "team_id": rec["team"]["id"], "name": rec["team"]["name"], "wins": rec["wins"], "losses": rec["losses"],
            "run_diff": rec.get("runDifferential", 0), "one_run": splits.get("oneRun"), "last_10": splits.get("lastTen"),
            "streak": rec.get("streak", {}).get("streakCode"),
        })
    return _standings_table(rows)


def _round_robins(year):
    """{league id: table} built from game results; a league is missing until its games are scheduled."""
    data = _get("schedule", sportId=17, leagueId=",".join(map(str, ROUND_ROBIN_LEAGUES)), gameType="L",
                startDate=f"{year}-12-15", endDate=f"{year + 1}-02-15", hydrate="team", fields=_ROUND_ROBIN_FIELDS)
    results = {}  # league id -> team id -> {"name", "games": [(won, run difference)]}
    for game in (g for d in data.get("dates", []) for g in d["games"]):
        home, away = game["teams"]["home"], game["teams"]["away"]
        league = results.setdefault(home["team"].get("league", {}).get("id"), {})
        for side, other in ((home, away), (away, home)):
            team = league.setdefault(side["team"]["id"], {"name": side["team"]["name"], "games": []})
            if home.get("isWinner") or away.get("isWinner"):  # played to a result
                team["games"].append((bool(side.get("isWinner")), side["score"] - other["score"]))
    tables = {}
    for league_id in ROUND_ROBIN_LEAGUES:
        rows = []
        for team_id, team in results.get(league_id, {}).items():
            games = team["games"]
            wins = [won for won, _ in games]
            run = next((i for i, won in enumerate(reversed(wins)) if won != wins[-1]), len(wins))
            count = lambda won_list: f"{sum(won_list)}-{len(won_list) - sum(won_list)}"
            rows.append({
                "team_id": team_id, "name": team["name"], "wins": sum(wins), "losses": len(wins) - sum(wins),
                "run_diff": sum(diff for _, diff in games), "one_run": count([won for won, diff in games if abs(diff) == 1]),
                "last_10": count(wins[-10:]), "streak": f"{'W' if wins[-1] else 'L'}{run}" if wins else None,
            })
        if rows:
            tables[league_id] = _standings_table(rows)
    return tables


@ttl_cache_all_args(600)
def _winter_standings(year):
    data = _get("standings", leagueId=",".join(map(str, STANDINGS_LEAGUES)), season=year, hydrate="team",
                fields=_STANDINGS_FIELDS + ",records")
    regular = {r["league"]["id"]: _regular_season(r["teamRecords"]) for r in data.get("records", [])}
    second_stage = _round_robins(year)
    leagues = []
    for league_id, league in STANDINGS_LEAGUES.items():
        tables = []
        if second_stage.get(league_id):
            tables.append({"name": "Round robin", "teams": second_stage[league_id]})
        if regular.get(league_id):
            tables.append({"name": "Regular season" if league["country"] else "Standings", "teams": regular[league_id]})
        if tables:  # the Caribbean Series has none until it starts in February
            leagues.append({**league, "tables": tables})
    return leagues


@router.get("/standings")
def winter_standings():
    window = _active_window()
    if not window:
        return {"active": False}
    try:
        return {"active": True, "leagues": _winter_standings(window[0].year)}
    except StatsApiDown:
        raise _unavailable()


# --- Pages ---

@router.get("")
def winter_status():
    """Whether the Games tab should show winter leagues today, and which dates have games."""
    window = _active_window()
    if not window:
        return {"active": False}
    first, last = date(window[0].year, 10, 1).isoformat(), window[1].isoformat()
    try:
        game_days = _game_days(first, last)
    except StatsApiDown:
        game_days = []  # the page still works, without jumps to the next game day
    return {"active": True, "today": _today().isoformat(), "first_date": first, "last_date": last,
            "game_days": game_days, "leagues": list(LEAGUES.values())}


@router.get("/games")
def winter_games(date: date):
    day = _checked_day(date)
    try:
        return {"date": day, "games": _games(day)}
    except StatsApiDown:
        raise _unavailable()


@router.get("/top-performers")
def winter_top_performers(date: date, conn=Depends(get_conn)):
    day = _checked_day(date)
    try:
        games = _games(day)
        finished = tuple(sorted(g["game_pk"] for g in games if g["state"] == "final"))
        return {"date": day, "finished": len(finished), "games": sum(g["state"] != "off" for g in games),
                "leaders": _leaders(conn, day, finished)}
    except StatsApiDown:
        raise _unavailable()


@router.get("/games/{game_pk}")
def winter_box_score(game_pk: int, date: date, conn=Depends(get_conn)):
    day = _checked_day(date)
    try:
        # Must be one of that day's games, so arbitrary ids are never sent to MLB.
        if not any(g["game_pk"] == game_pk and g["state"] in ("live", "final") for g in _games(day)):
            raise HTTPException(404, "No box score for this game.")
        return _box_score(conn, game_pk)
    except StatsApiDown:
        raise _unavailable()
