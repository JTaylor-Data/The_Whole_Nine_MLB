"""
/api/compare - two players side by side (the Compare page), read from the same percentile pools the player
page uses, so a percentile is the same on both pages.
"""

from fastapi import APIRouter, Depends, HTTPException, Query


from analytics.percentiles import BATTER_POLARITY, PITCHER_POLARITY, player_percentiles

from api.db import get_conn
from config.model_policy import CURRENT_SEASON
from api.presentation import (
    BATTER_FMT, BATTER_GROUPS, BATTER_LABELS, PITCHER_FMT, PITCHER_GROUPS, PITCHER_LABELS,
)
from api.routers.players import _batter_pool, _norm_split, _percentile_groups, _pitcher_pool, _team_for_season

router = APIRouter(prefix="/api")


def _player_name(conn, player_id):
    row = conn.execute("SELECT name FROM players WHERE player_id = ?", (player_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Player not found")
    return row[0]


@router.get("/compare")
def compare_players(
    player_id_a: int = Query(...),
    player_id_b: int = Query(...),
    role: str = Query("batter", pattern="^(pitcher|batter)$"),
    split: str = Query("ALL", pattern="^(ALL|L|R)$"),
    season: int = Query(CURRENT_SEASON, ge=2015, le=2030),
    conn=Depends(get_conn),
):
    # Same Results/Process/Physical groups the player page itself shows
    # (BATTER_GROUPS/PITCHER_GROUPS via the same _percentile_groups helper),
    # not a separate set of metrics.
    split_filter = _norm_split(split)
    if role == "pitcher":
        pool = _pitcher_pool(conn, season, split_filter)
        polarity, labels, fmt, groups_def = PITCHER_POLARITY, PITCHER_LABELS, PITCHER_FMT, PITCHER_GROUPS
    else:
        pool = _batter_pool(conn, season, split_filter)
        polarity, labels, fmt, groups_def = BATTER_POLARITY, BATTER_LABELS, BATTER_FMT, BATTER_GROUPS

    result = []
    for player_id in (player_id_a, player_id_b):
        name = _player_name(conn, player_id)
        season_team = _team_for_season(conn, player_id, season, role)  # None: no pitches in this role that season
        team_id = season_team or conn.execute(
            "SELECT team_id FROM players WHERE player_id = ?", (player_id,)).fetchone()[0]
        pct = player_percentiles(pool, player_id, polarity)
        groups = _percentile_groups(pct, labels, fmt, groups_def)
        # Not in the qualified pool = didn't reach the PA (batters) / batters-faced
        # (pitchers) minimum, so there are no percentiles to show; the page says so.
        result.append({"player_id": player_id, "name": name, "team_id": team_id, "groups": groups,
                       "played": season_team is not None, "qualified": player_id in pool.index})

    return {"split": split, "role": role, "season": season, "players": result}
