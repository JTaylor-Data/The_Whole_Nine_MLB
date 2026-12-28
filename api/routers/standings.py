"""/api/standings - wraps standings.py, grouped by division."""

from fastapi import APIRouter, Depends, Query


from analytics.playoffs import _sorted_ranked
from analytics.standings import compute_standings

from api.cache import ttl_cache
from config.model_policy import CURRENT_SEASON
from api.db import get_conn

router = APIRouter(prefix="/api")


@ttl_cache()
def _standings(conn, season):
    return compute_standings(conn, season)


@router.get("/standings")
def get_standings(league: str = Query("AL", pattern="^(AL|NL)$"), season: int = Query(CURRENT_SEASON, ge=2015, le=2030), conn=Depends(get_conn)):
    standings = _standings(conn, season)
    league_df = standings[standings["league"] == league]
    # Teams with the same record are ordered by their games against each other, as on the Playoffs page.
    best_id = int(_sorted_ranked(conn, season, league_df).iloc[0]["team_id"]) if len(league_df) else None

    divisions = []
    for division in sorted(league_df["division"].unique()):
        div_df = _sorted_ranked(conn, season, league_df[league_df["division"] == division])
        teams = []
        for _, row in div_df.iterrows():
            teams.append({
                "team_id": int(row["team_id"]),
                "name": row["name"],
                "abbreviation": row["abbreviation"],
                "wins": int(row["wins"]),
                "losses": int(row["losses"]),
                "win_pct": round(float(row["win_pct"]), 3),
                "games_back": float(row["games_back"]),
                "run_diff": int(row["run_diff"]),
                "one_run_record": row["one_run_record"],
                "last_10": row["last_10"],
                "last_30": row["last_30"],
                "is_best_in_league": int(row["team_id"]) == best_id,
            })
        divisions.append({"name": division, "teams": teams})

    return {"league": league, "best_team_id": best_id, "divisions": divisions}
