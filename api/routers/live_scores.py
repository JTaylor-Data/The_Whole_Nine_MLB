"""/api/live-scores - scores and status of a day's MLB games, for the Games page.

Read from the MLB Stats API and kept for a minute; nothing is stored. To unplug: delete this file with its two
lines in api/main.py, and js/live-scores.js with its script tag in probable-pitchers.html.
"""
from fastapi import APIRouter

from api.cache import ttl_cache_all_args
from api.dates import SiteDate
from api.routers import winter_leagues as wl

router = APIRouter(prefix="/api")


@ttl_cache_all_args(60, max_entries=40)
def _scores(day):
    data = wl._get("schedule", sportId=1, date=day, hydrate="linescore", fields=(
        "dates,games,gamePk,gameDate,status,detailedState,abstractGameState,reason,startTimeTBD,"
        "teams,away,home,score,linescore,currentInning,inningState"))
    scores = {}
    for game in (g for d in data.get("dates", []) for g in d["games"]):
        state, text = wl._status(game)
        scores[game["gamePk"]] = {"state": state, "status": text,
                                  **{side: game["teams"][side].get("score") for side in ("away", "home")}}
    return scores


@router.get("/live-scores")
def live_scores(date: SiteDate):
    try:
        return {"games": _scores(date.isoformat())}
    except wl.StatsApiDown:
        raise wl._unavailable()
