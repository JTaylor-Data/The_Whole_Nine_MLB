"""
Live per-game box score stats from the MLB Stats API - official,
scorer-verified stats (RBI, SB, ER) that aren't reliably derivable from
Statcast pitch data alone (Statcast has no earned/unearned run distinction
at all, and no stolen base events attached to pitch rows). Fetched on
demand for whichever players land in the top-performers list, not
bulk-ingested ahead of time - there's no need to store a box score for
every player on every day when only ~10 a day ever get looked at.
"""
import requests

from config.model_policy import CURRENT_SEASON

# The live feed has the box score and the game's status in one answer; the plain box score has no status.
FEED_URL = "https://statsapi.mlb.com/api/v1.1/game/{game_id}/feed/live"
PERSON_STATS_URL = "https://statsapi.mlb.com/api/v1/people/{player_id}/stats"

# A finished game's box score is immutable (MLB doesn't retroactively revise
# final stats), so this is a plain permanent dict, not a TTL cache - same
# module-level-dict pattern stuff_model.py already uses
# for its own internal caches, with the same clear_cache() hook wired
# into api/pull.py's refresh cycle for consistency. Only finished games are
# kept: a game still being played is read again every time. Before this,
# every caller independently re-fetched the same game's box score over the
# network - real, measured cost: a single day's Top Performers leaderboard
# alone fetches ~10-15 distinct games, and a player's Last 5 Games/Outings
# can overlap with games other players (or that same leaderboard) already
# fetched this session.
_boxscore_cache = {}
MAX_CACHED = 400  # about a month of games

_DAILY_FIELDS = {
    "atBats", "baseOnBalls", "doubles", "earnedRuns", "hitBatsmen", "hitByPitch", "hits", "holds", "homeRuns",
    "inningsPitched", "losses", "outs", "rbi", "runs", "saves", "stolenBases", "caughtStealing", "strikeOuts",
    "triples", "wins", "blownSaves", "plateAppearances",
}
# The names MLB is asked to keep, at any depth: without this the feed is every pitch of the game.
_FEED_FIELDS = ",".join(["gameData", "status", "abstractGameState", "liveData", "boxscore", "teams", "home", "away",
                         "team", "id", "players", "person", "fullName", "stats", "batting", "pitching", "seasonStats",
                         "ops", "era", *sorted(_DAILY_FIELDS)])


def fetch_boxscore(game_id):
    """The game's box score; "final" says whether MLB has the game as over. Only a final one is kept."""
    if game_id in _boxscore_cache:
        return _boxscore_cache[game_id]
    resp = requests.get(FEED_URL.format(game_id=game_id), params={"fields": _FEED_FIELDS}, timeout=30)
    resp.raise_for_status()
    feed = resp.json()
    final = feed["gameData"]["status"].get("abstractGameState") == "Final"
    data = {**_slim(feed["liveData"]["boxscore"]), "final": final}
    if final:
        if len(_boxscore_cache) >= MAX_CACHED:
            _boxscore_cache.pop(next(iter(_boxscore_cache)), None)  # the oldest
        _boxscore_cache[game_id] = data
    return data


def _slim(box):
    """Only what the site reads. A full box score takes about half a megabyte of memory, and the
    leaderboards keep more than a hundred of them on a 1 GB machine."""
    out = {"teams": {}}
    for side, team in box["teams"].items():
        out["teams"][side] = {"team": {"id": team["team"]["id"]}, "players": {
            key: {
                "person": {"id": p["person"]["id"], "fullName": p["person"].get("fullName", "")},
                "stats": {kind: {k: v for k, v in p["stats"].get(kind, {}).items() if k in _DAILY_FIELDS}
                          for kind in ("batting", "pitching")},
                "seasonStats": {kind: {field: p["seasonStats"][kind][field]}
                                for kind, field in (("batting", "ops"), ("pitching", "era"))
                                if field in p.get("seasonStats", {}).get(kind, {})},
            }
            for key, p in team["players"].items() if p["stats"].get("batting") or p["stats"].get("pitching")}}
    return out


def clear_cache():
    _boxscore_cache.clear()


def season_era(player_id, season=CURRENT_SEASON):
    """Live season ERA from the MLB Stats API - same reasoning as the rest
    of this module: Statcast pitch data has no earned/unearned run
    distinction at all, so ERA can't be derived from our own DB, only
    fetched as an official number. A pitcher who was traded mid-season can
    have multiple splits (one per team); the first is that team's own ERA,
    not a combined one, but that's what the Stats API itself returns as the
    "current" split and is what a scoreboard would show."""
    resp = requests.get(
        PERSON_STATS_URL.format(player_id=player_id),
        params={"stats": "season", "season": season, "group": "pitching"},
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    splits = data.get("stats", [{}])[0].get("splits", [])
    if not splits:
        return None
    return splits[0].get("stat", {}).get("era")


def season_primary_position(player_id, season):
    """Live position actually played in `season`, from the MLB Stats API's
    fielding-by-position season split - NOT the same as players.position,
    which is only ever the player's CURRENT real-world primary position
    (overwritten on every roster pull, see pulls/daily/pull_players_games.py) and
    is wrong for any season before a position change. Real example: Bo
    Bichette's players.position is '3B' (his current Mets position, 2026),
    but he was really the Blue Jays' SS in 2025 - using the static field
    for a 2025 lineup collided him with the Jays' real 3B and bumped that
    player to the bench. Whichever position has the most games that season
    wins (a late-season position switch still counts as a real, if partial,
    split - this just picks the dominant one, same "most usage wins" logic
    _team_affiliation already uses for team)."""
    resp = requests.get(
        PERSON_STATS_URL.format(player_id=player_id),
        params={"stats": "season", "season": season, "group": "fielding"},
        timeout=30,
    )
    resp.raise_for_status()
    splits = resp.json().get("stats", [{}])[0].get("splits", [])
    if not splits:
        return None
    best = max(splits, key=lambda s: s.get("stat", {}).get("games") or 0)
    return best.get("position", {}).get("abbreviation")


def _find_player(boxscore, player_id):
    key = f"ID{player_id}"
    for side in ("home", "away"):
        players = boxscore["teams"][side]["players"]
        if key in players:
            return players[key]
    return None


def batter_daily_stats(boxscore, player_id):
    p = _find_player(boxscore, player_id)
    if p is None:
        return None
    daily = p["stats"].get("batting", {})
    season = p.get("seasonStats", {}).get("batting", {})
    return dict(
        h=daily.get("hits", 0), ab=daily.get("atBats", 0), hr=daily.get("homeRuns", 0),
        sb=daily.get("stolenBases", 0), rbi=daily.get("rbi", 0),
        season_ops=season.get("ops", "-"),
    )


def pitcher_daily_stats(boxscore, player_id):
    p = _find_player(boxscore, player_id)
    if p is None:
        return None
    daily = p["stats"].get("pitching", {})
    season = p.get("seasonStats", {}).get("pitching", {})
    return dict(
        ip=daily.get("inningsPitched", "0.0"), k=daily.get("strikeOuts", 0),
        bb=daily.get("baseOnBalls", 0), h=daily.get("hits", 0), hr=daily.get("homeRuns", 0),
        r=daily.get("runs", 0), er=daily.get("earnedRuns", 0),
        season_era=season.get("era", "-"),
    )
