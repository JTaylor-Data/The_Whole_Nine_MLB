"""/api/home/* - the two homepage blocks no other page already has: last night's clips and the
league's latest roster moves. Every other block reads an existing endpoint.

Clips are never copied: each one is the address of MLB's or YouTube's own embed player.

To unplug the homepage: delete this file, tests/test_home.py, frontend/home.html, frontend/css/home.css,
frontend/js/home.js, frontend/js/lidom-english.js, frontend/content/season-clips.json,
tools/maintenance/build_season_clips.py and the lines marked "homepage" in api/main.py. "/" then opens the Articles page.
"""
import sqlite3
from datetime import date, timedelta
from itertools import zip_longest

from fastapi import APIRouter, Depends, Query

from api.cache import ttl_cache
from api.db import get_conn
from api.routers import winter_leagues as wl
from api.routers.top_performers import _leaderboard

router = APIRouter(prefix="/api/home")

MAX_CLIPS = 5
LOOKBACK_DAYS = 5  # long enough to bridge the All-Star break
MLB_PLAYER = "https://streamable.com/m/"
MLB_PAGE = "https://www.mlb.com/video/"
# The Dominican league's uploads, newest first, in YouTube's player. enablejsapi lets home.js list the videos.
LIDOM_PLAYER = "https://www.youtube-nocookie.com/embed/videoseries?list=UUEqhcOIa_Z1uhbQmMb0lM2g&enablejsapi=1"

_GAME_TYPES = "R,F,D,L,W"  # regular season and every playoff round
_CLIP_FIELDS = ("dates,games,gamePk,teams,away,home,score,team,id,abbreviation,"
                "content,highlights,items,slug,headline,keywordsAll,type,value")


def _last_game_day(first, last):
    data = wl._get("schedule", sportId=1, gameType=_GAME_TYPES, startDate=first.isoformat(),
                   endDate=last.isoformat(), fields="dates,date,games,status,codedGameState")
    return max((d["date"] for d in data.get("dates", [])
                if any(g["status"]["codedGameState"] == "F" for g in d["games"])), default=None)


def day_games(day):
    """{gamePk: game} for one day, each with its teams, score and highlights."""
    data = wl._get("schedule", sportId=1, gameType=_GAME_TYPES, date=day, fields=_CLIP_FIELDS,
                   hydrate="team,game(content(highlights(highlights)))")
    return {g["gamePk"]: g for d in data.get("dates", []) for g in d["games"]}


def find_clip(game, player_id=None, skip=()):
    """The game's first highlight, or this player's first one; None if there is none."""
    for item in ((game.get("content", {}).get("highlights") or {}).get("highlights") or {}).get("items", []):
        tags = {(k["type"], k["value"]) for k in item.get("keywordsAll", [])}
        if (MLB_PLAYER + item["slug"] not in skip and ("taxonomy", "in-game-highlight") in tags
                and (player_id is None or ("player_id", str(player_id)) in tags)):
            sides = {side: {"team_id": t["team"]["id"], "abbr": t["team"]["abbreviation"], "runs": t.get("score")}
                     for side, t in game["teams"].items()}
            return {"title": " ".join(item["headline"].split()), "embed": MLB_PLAYER + item["slug"],
                    "page": MLB_PAGE + item["slug"], **sides}
    return None


def _mlb_clips(conn, day):
    """One clip for each of the day's top performers: walk-offs first, then hitters and pitchers in turn.
    If that leaves fewer than MAX_CLIPS, the rest come in MLB's own order."""
    games = day_games(day)
    entries = _leaderboard(conn, day)["entries"]  # best first within each role
    turns = zip_longest(*([e for e in entries if e["role"] == role] for role in ("batter", "pitcher")))
    leaders = sorted((e for turn in turns for e in turn if e), key=lambda e: not e["walkoff"])
    wanted = [(e["game_id"], e["player_id"]) for e in leaders] + [(pk, None) for pk in games] * MAX_CLIPS
    clips = {}
    for pk, player_id in wanted:
        clip = find_clip(games.get(pk, {}), player_id, skip=clips)
        if clip:
            clips[clip["embed"]] = clip
        if len(clips) == MAX_CLIPS:
            break
    return list(clips.values())


@ttl_cache(ttl_seconds=1800)
def _clips(conn, today):
    winter = any(today - timedelta(days=3) <= date.fromisoformat(d) < today
                 for d in wl.winter_status().get("game_days", []))
    # In winter only the morning after the World Series still shows MLB.
    day = _last_game_day(today - timedelta(days=1 if winter else LOOKBACK_DAYS), today - timedelta(days=1))
    clips = _mlb_clips(conn, day) if day else []
    if clips:
        return {"date": day, "clips": clips, "playlist": None}
    if winter:
        return {"date": None, "clips": [], "playlist": LIDOM_PLAYER}
    return {"date": None, "clips": [], "playlist": None}


@router.get("/clips")
def home_clips(conn=Depends(get_conn)):
    """Last night's clips. In winter a playlist takes their place; with neither, the page picks some of the season's
    best (frontend/content/season-clips.json, made by tools/maintenance/build_season_clips.py)."""
    try:
        return _clips(conn, wl._today())
    except wl.StatsApiDown:
        return {"date": None, "clips": [], "playlist": None}


@router.get("/moves")
def home_moves(n: int = Query(5, ge=1, le=20), conn=Depends(get_conn)):
    """The league's latest trades and signings, trades first within a day. A trade is stored once per team."""
    try:
        rows = conn.execute(
            "SELECT move_date, type_code, description, GROUP_CONCAT(team_id) FROM team_moves "
            "WHERE type_code IN ('TR', 'SFA') GROUP BY move_date, type_code, description "
            "ORDER BY move_date DESC, type_code DESC, description LIMIT ?", (n,)).fetchall()
    except sqlite3.OperationalError:  # table not created until the first pull
        return []
    return [{"date": d, "type": t, "text": x, "team_ids": [int(i) for i in ids.split(",")]} for d, t, x, ids in rows]
