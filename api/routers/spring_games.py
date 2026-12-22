"""/api/spring-games/* - spring training scores and schedule for the Games tab.

Read live from the MLB Stats API, like the winter leagues, and shown only in the spring window of the season
clock (config/season_calendar.py): a week before spring training starts until two weeks before Opening Day,
when the regular schedule takes over. Nothing is stored. To unplug: remove this router's include line in
api/main.py and js/spring-games.js's call in js/probable-pitchers.js.
"""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException

from api.routers import winter_leagues as wl
from api.cache import ttl_cache_all_args
from api.db import get_conn
from config import season_calendar

router = APIRouter(prefix="/api/spring-games")

_SCHEDULE = {"sportId": 1, "gameType": "S"}
_NAME = "Spring Training"


def _active_window():
    today = wl._today()
    window = season_calendar.spring_window(today)
    return window if season_calendar.in_window(today, window) else None


@ttl_cache_all_args(3600)
def _game_days(start, end):
    data = wl._get("schedule", **_SCHEDULE, startDate=start, endDate=end, fields="dates,date")
    return [d["date"] for d in data.get("dates", [])]


@ttl_cache_all_args(60, max_entries=40)
def _games(day):
    data = wl._get("schedule", **_SCHEDULE, date=day, hydrate="team,linescore", fields=wl._GAME_FIELDS)
    games = []
    for game in (g for d in data.get("dates", []) for g in d["games"]):
        state, text = wl._status(game)
        games.append({
            "game_pk": game["gamePk"], "league": _NAME, "state": state, "status": text, "round": None,
            "game_number": game.get("gameNumber") if game.get("doubleHeader", "N") != "N" else None,
            "venue": game.get("venue", {}).get("name"),
            "away": wl._game_team(game, "away"), "home": wl._game_team(game, "home"),
        })
    return games


@router.get("")
def spring_status():
    """Whether the Games tab shows spring training today, and which dates have games."""
    window = _active_window()
    if not window:
        return {"active": False}
    first, last = window[0].isoformat(), window[1].isoformat()
    try:
        game_days = _game_days(first, last)
    except wl.StatsApiDown:
        game_days = []
    return {"active": True, "today": wl._today().isoformat(), "first_date": first, "last_date": last,
            "game_days": game_days, "leagues": [{"abbr": _NAME, "country": "MLB"}]}


@router.get("/games")
def spring_games(date: date):
    window = _active_window()
    if not window or not window[0] <= date <= window[1]:
        raise HTTPException(404, "No spring training games for this date.")
    try:
        return {"date": date.isoformat(), "games": _games(date.isoformat())}
    except wl.StatsApiDown:
        raise wl._unavailable()


@router.get("/games/{game_pk}")
def spring_box_score(game_pk: int, date: date, conn=Depends(get_conn)):
    window = _active_window()
    if not window or not window[0] <= date <= window[1]:
        raise HTTPException(404, "No spring training games for this date.")
    try:
        # Must be one of that day's games, so arbitrary ids are never sent to MLB.
        if not any(g["game_pk"] == game_pk and g["state"] in ("live", "final") for g in _games(date.isoformat())):
            raise HTTPException(404, "No box score for this game.")
        return wl._box_score(conn, game_pk)
    except wl.StatsApiDown:
        raise wl._unavailable()
