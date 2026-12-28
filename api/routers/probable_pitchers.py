"""
/api/probable-pitchers?date=YYYY-MM-DD

Returns today's (or a given date's) games from the schedule_games cache
(populated by data/mlb_stats_api.py), with probable starters and their
model scores joined from the live model scoring path.

Data freshness is bounded by when pulls/daily/refresh_mlb_stats.py was last run
(daily cadence). The pulled_at timestamp is included in the response so the
frontend can display it visibly.
"""
import logging
from datetime import date

import numpy as np
import requests
from fastapi import APIRouter, Depends, Query

from analytics.player_page import format_innings
from analytics.stuff_model import compute_stuff_plus, overall_stuff_plus
from analytics.tunneling_v2_model import _raw_predictions as _tun_raw
from analytics.location_v3_model import _raw_predictions as _loc_raw
from analytics.location_features import to_plus_scale
from api.routers.deception_report import _raw_predictions_table as _dec_scores_table

from api.cache import ttl_cache, ttl_cache_all_args
from api.db import DB_PATH, get_conn
from config.model_policy import CURRENT_SEASON
from api.routers.deception_report import REPORT_SEASON as DECEPTION_REPORT_SEASON

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api")


# ---------------------------------------------------------------------------
# Reuse the same per-pitcher score dictionaries as the teams router
# ---------------------------------------------------------------------------

@ttl_cache()
def _stuff_dict(conn, season):
    tbl = compute_stuff_plus(conn, season)
    out = {}
    for pid in tbl.index.get_level_values("pitcher_id").unique():
        v = overall_stuff_plus(tbl, pid)
        if v is not None and not (isinstance(v, float) and np.isnan(v)):
            out[int(pid)] = round(float(v), 0)
    return out


@ttl_cache()
def _tunneling_dict(conn, season):
    # tunneling_v2_model uses "xrv" column; plus-scale: 100 - 10*(v-mu)/sigma
    raw = _tun_raw(conn, season)
    if raw.empty or raw["xrv"].std() == 0:
        return {}
    mean, std = raw["xrv"].mean(), raw["xrv"].std()
    g = raw.groupby("pitcher_id")["xrv"].mean().reset_index()
    g["score"] = to_plus_scale(g["xrv"], mean, std)
    return {int(r.pitcher_id): round(float(r.score), 1) for r in g.itertuples()}


@ttl_cache()
def _location_dict(conn, season):
    # location_v3_model uses "xrv" column; plus-scale: 100 - 10*(v-mu)/sigma
    from config.model_policy import LOCATION_PLUS, CURRENT_SEASON
    min_pitches = LOCATION_PLUS.get("min_pitches_2020", 111) if season == 2020 else LOCATION_PLUS["min_pitches_leaderboard"]
    raw = _loc_raw(conn, season)
    if raw.empty:
        return {}
    g = raw.groupby("pitcher_id").agg(mean_xrv=("xrv", "mean"), n=("xrv", "size")).reset_index()
    q = g[g["n"] >= min_pitches]
    if q.empty or q["mean_xrv"].std() == 0:
        return {}
    mean, std = q["mean_xrv"].mean(), q["mean_xrv"].std()
    q = q.copy()
    q["score"] = to_plus_scale(q["mean_xrv"], mean, std)
    return {int(r.pitcher_id): round(float(r.score), 1) for r in q.itertuples()}


@ttl_cache()
def _deception_dict(conn):
    # Uses pre-computed v2b scores from parquet (no per-request model scoring)
    df = _dec_scores_table(conn, DECEPTION_REPORT_SEASON)
    if df.empty or "deception_plus" not in df.columns:
        return {}
    return {int(r.pitcher_id): round(float(r.deception_plus), 1)
            for r in df.itertuples() if r.deception_plus is not None}


def _pitcher_scores(conn, season, pitcher_id):
    if pitcher_id is None:
        return None
    try:
        stuff = _stuff_dict(conn, season).get(pitcher_id)
    except Exception:
        stuff = None
    try:
        tun = _tunneling_dict(conn, season).get(pitcher_id)
    except Exception:
        tun = None
    try:
        loc = _location_dict(conn, season).get(pitcher_id)
    except Exception:
        loc = None
    try:
        dec = _deception_dict(conn).get(pitcher_id)
    except Exception:
        dec = None
    return {"stuff_plus": stuff, "tunneling_plus": tun, "location_plus": loc, "deception_plus": dec}


@ttl_cache_all_args()
def _recent_starts(pitcher_ids, season, n=5):
    """{pitcher_id: line over their last n starts} from MLB's official game logs, in one request.
    Raises when MLB cannot be reached, so a failure is never remembered as "no starts"."""
    if not pitcher_ids:
        return {}
    resp = requests.get("https://statsapi.mlb.com/api/v1/people", params={
        "personIds": ",".join(map(str, pitcher_ids)),
        "hydrate": f"stats(group=[pitching],type=[gameLog],season={season},gameType=R)",
    }, timeout=20)
    resp.raise_for_status()
    out = {}
    for person in resp.json()["people"]:
        games = [g["stat"] for s in person.get("stats", []) for g in s.get("splits", [])]
        starts = [g for g in games if g["gamesStarted"]][-n:]
        if not starts:
            continue
        total = {key: sum(g[key] for g in starts) for key in ("outs", "earnedRuns", "strikeOuts", "baseOnBalls", "homeRuns")}
        out[person["id"]] = {
            "games": len(starts),
            "ip": format_innings(total["outs"]),
            "era": round(total["earnedRuns"] * 27 / total["outs"], 2) if total["outs"] else None,
            "k": total["strikeOuts"],
            "bb": total["baseOnBalls"],
            "hr": total["homeRuns"],
        }
    return out


def _team_name(conn, team_id, fallback_name=None):
    row = conn.execute(
        "SELECT name, abbreviation FROM teams WHERE team_id = ?", (team_id,)
    ).fetchone()
    if row:
        return {"team_id": team_id, "name": row[0], "abbreviation": row[1]}
    if fallback_name:
        # Try to match by name to get the canonical team_id (for logos) and abbreviation.
        # Postseason games use placeholder IDs but the MLB API returns real team names.
        canonical = conn.execute(
            "SELECT team_id, abbreviation FROM teams WHERE name = ?", (fallback_name,)
        ).fetchone()
        if canonical:
            return {"team_id": canonical[0], "name": fallback_name, "abbreviation": canonical[1]}
        # True placeholder like "ATL/PHI" — use placeholder ID and derive short label.
        abbr = fallback_name
        if len(abbr) > 8:
            parts = fallback_name.split()
            abbr = "".join(w[:2].upper() for w in parts[:3])
        return {"team_id": team_id, "name": fallback_name, "abbreviation": abbr}
    return None


def _player_name(conn, player_id):
    row = conn.execute("SELECT name FROM players WHERE player_id = ?", (player_id,)).fetchone()
    return row[0] if row else None


@ttl_cache_all_args(ttl_seconds=600)
def _fetch_schedule(day):
    """Store one day's games from MLB. At most once every ten minutes per day, so a date with no games
    doesn't ask MLB again on every view."""
    from data.mlb_stats_api import schedule
    schedule(day, day, db_path=DB_PATH)


@router.get("/probable-pitchers")
def get_probable_pitchers(
    date: str = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="YYYY-MM-DD, defaults to today"),
    season: int = Query(CURRENT_SEASON, ge=2015, le=2030),
    conn=Depends(get_conn),
):
    """
    Games for a given date with probable starters and their model scores.

    If schedule_games has nothing for the requested date, that day is fetched
    from MLB and stored first.
    """
    game_date = date or str(__import__("datetime").date.today())

    rows = conn.execute(
        """SELECT game_pk, game_date, home_team_id, away_team_id,
                  home_probable_pitcher_id, away_probable_pitcher_id,
                  venue_name, game_status, pulled_at, venue_id,
                  COALESCE(game_time_et, '') as game_time_et,
                  home_team_name, away_team_name
           FROM schedule_games WHERE game_date = ?
           ORDER BY game_pk""",
        (game_date,),
    ).fetchall()

    # Fetch from live API if: no cached rows at all, OR rows exist but all
    # have empty game_time_et (means they were stored before the strftime fix)
    needs_fetch = not rows or all(not r[10] for r in rows)
    if needs_fetch:
        try:
            _fetch_schedule(game_date)
            rows = conn.execute(
                """SELECT game_pk, game_date, home_team_id, away_team_id,
                          home_probable_pitcher_id, away_probable_pitcher_id,
                          venue_name, game_status, pulled_at, venue_id,
                          COALESCE(game_time_et, '') as game_time_et,
                          home_team_name, away_team_name
                   FROM schedule_games WHERE game_date = ?
                   ORDER BY game_pk""",
                (game_date,),
            ).fetchall()
        except Exception:
            pass

    pulled_at = rows[0][8] if rows else None
    try:
        recent = _recent_starts(tuple(sorted({pid for r in rows for pid in r[4:6] if pid})), season)
    except requests.RequestException as e:
        log.warning("game logs unavailable: %s", e)
        recent = {}
    games = []
    for r in rows:
        # rows may have 11 cols (old DB) or 13 cols (with team names)
        game_pk, gdate, home_id, away_id, home_pp, away_pp, venue, status, _, venue_id, game_time_et = r[:11]
        home_stored_name = r[11] if len(r) > 11 else None
        away_stored_name = r[12] if len(r) > 12 else None
        home_team = _team_name(conn, home_id, home_stored_name)
        away_team = _team_name(conn, away_id, away_stored_name)

        # Skip games where both teams are completely unresolvable (stale
        # placeholder entries that were never updated with real team data).
        if home_team is None and away_team is None:
            continue

        def build_pitcher(pid):
            if not pid:
                return None
            name = _player_name(conn, pid)
            scores = _pitcher_scores(conn, season, pid)
            return {
                "player_id": pid,
                "name": name,
                "scores": scores,
                "recent_starts": recent.get(pid),
            }

        games.append({
            "game_pk": game_pk,
            "game_date": gdate,
            "venue": venue,
            "venue_id": venue_id,
            "game_time_et": game_time_et,
            "status": status,
            "home_team": home_team,
            "away_team": away_team,
            "home_probable": build_pitcher(home_pp),
            "away_probable": build_pitcher(away_pp),
        })

    return {"date": game_date, "pulled_at": pulled_at, "games": games}
