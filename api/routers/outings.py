"""
/api/players/{id}/outings and /outing - the Outings page: a pitcher's games, and one game pitch by pitch.
"""
import pandas as pd
from fastapi import APIRouter, Depends, Query

from analytics.boxscore import fetch_boxscore, pitcher_daily_stats
from analytics.player_page import format_innings, outs_on_field, PITCH_TYPE_MERGE, team_in_game
from analytics.splits import (
    AUTOMATIC_DESCRIPTIONS, IN_ZONE_CODES, STRIKE_DESCRIPTIONS, SWING_DESCRIPTIONS, WHIFF_DESCRIPTIONS,
)
from api.db import get_conn
from api.player_data import _stuff_plus_table
from config.model_policy import CURRENT_SEASON

router = APIRouter(prefix="/api")


@router.get("/players/{player_id}/outings")
def get_pitcher_outings(
    player_id: int,
    season: int = Query(CURRENT_SEASON, ge=2015, le=2030),
    conn=Depends(get_conn),
):
    """
    List of games (outings) a pitcher appeared in during the given season,
    ordered most recent first. Pitchers only — batters should use the
    per-game stats on their own profile.
    """
    rows = conn.execute(
        """
        SELECT g.game_id, g.game_date,
               COALESCE(ht.abbreviation, CAST(g.home_team AS TEXT)) AS home_abbr,
               COALESCE(at.abbreviation, CAST(g.away_team AS TEXT)) AS away_abbr,
               SUM(p.description NOT IN ('automatic_ball', 'automatic_strike')) AS n_pitches
        FROM pitches p
        JOIN games g ON p.game_id = g.game_id
        LEFT JOIN teams ht ON CAST(g.home_team AS INTEGER) = ht.team_id
        LEFT JOIN teams at ON CAST(g.away_team AS INTEGER) = at.team_id
        WHERE p.pitcher_id = ? AND p.season = ?
        GROUP BY g.game_id
        ORDER BY g.game_date DESC, g.game_number DESC, g.game_id DESC
        """,
        (player_id, season),
    ).fetchall()

    if not rows:
        return []

    return [
        {
            "game_id": r[0],
            "game_date": r[1],
            "home_team": r[2],
            "away_team": r[3],
            "n_pitches": r[4],
            "label": f"{r[1]} — {r[3]} @ {r[2]} ({r[4]}p)",
        }
        for r in rows
    ]


def _zone_pct(df):
    located = df["zone"].dropna()
    return round(float(located.isin(IN_ZONE_CODES).mean()) * 100, 1) if len(located) else None


@router.get("/players/{player_id}/outing")
def get_pitcher_outing(
    player_id: int,
    game_id: int = Query(...),
    season: int = Query(CURRENT_SEASON, ge=2015, le=2030),
    conn=Depends(get_conn),
):
    """
    Full pitch-by-pitch breakdown for one outing plus per-pitch-type
    aggregate stats. Includes Stuff+/Deception+ mean per pitch type where
    available from the live model scoring.
    """
    # ---- raw pitches for this outing ----
    pitches_df = pd.read_sql(
        """
        SELECT pitch_type, release_speed, release_spin_rate,
               pfx_x * CASE p_throws WHEN 'R' THEN -12 ELSE 12 END AS hb,  -- inches, positive = arm side
               pfx_z * 12 AS ivb, release_extension,
               description, events, zone,
               balls, strikes, stand, launch_speed, bb_type,
               game_id, at_bat_number, pitch_number, inning, inning_topbot,
               outs_when_up, post_home_score, post_away_score
        FROM pitches
        WHERE pitcher_id = ? AND game_id = ? AND season = ?
        ORDER BY at_bat_number, pitch_number
        """,
        conn,
        params=(player_id, game_id, season),
    )

    if pitches_df.empty:
        return {"game_id": game_id, "pitch_types": [], "pitches": []}
    # Knuckle-curves count as curveballs, as on the player page (and in Stuff+, which has no KC grade).
    pitches_df["pitch_type"] = pitches_df["pitch_type"].replace(PITCH_TYPE_MERGE)

    # ---- per-pitch-type stats ----
    d = pitches_df["description"]
    pitches_df["_swing"] = d.isin(SWING_DESCRIPTIONS)
    pitches_df["_whiff"] = d.isin(WHIFF_DESCRIPTIONS)
    pitches_df["_called_strike"] = d == "called_strike"
    pitches_df["_first_pitch"] = (pitches_df["balls"] == 0) & (pitches_df["strikes"] == 0)
    pitches_df["_fp_strike"] = pitches_df["_first_pitch"] & d.isin(STRIKE_DESCRIPTIONS)

    # Season averages + counts in one query (for delta arrows and yr_usage_pct)
    season_agg_df = pd.read_sql(
        """SELECT CASE pitch_type WHEN 'KC' THEN 'CU' ELSE pitch_type END AS type, COUNT(*) as n_pitches,
                  AVG(release_speed) as avg_velo,
                  AVG(pfx_x * CASE p_throws WHEN 'R' THEN -12 ELSE 12 END) as avg_hb,
                  AVG(pfx_z * 12) as avg_ivb, AVG(release_spin_rate) as avg_spin
           FROM pitches WHERE pitcher_id = ? AND season = ? AND pitch_type IS NOT NULL
             AND description NOT IN ('automatic_ball', 'automatic_strike') GROUP BY type""",
        conn, params=(player_id, season),
    )
    season_total_all = int(season_agg_df["n_pitches"].sum())
    season_type_counts = dict(zip(season_agg_df["type"], season_agg_df["n_pitches"].astype(int)))
    season_avg = {row.type: row for _, row in season_agg_df.iterrows()}

    # Outing-level aggregates
    _ev_col = pitches_df.loc[pitches_df["bb_type"].notna(), "launch_speed"].dropna()  # balls in play, not fouls
    max_ev = round(float(_ev_col.max()), 1) if not _ev_col.empty else None
    avg_ev = round(float(_ev_col.mean()), 1) if not _ev_col.empty else None
    _velo_col = pitches_df["release_speed"].dropna()
    max_velo = round(float(_velo_col.max()), 1) if not _velo_col.empty else None
    avg_velo = round(float(_velo_col.mean()), 1) if not _velo_col.empty else None

    _p_row = conn.execute(
        "SELECT name FROM players WHERE player_id = ?", (player_id,)
    ).fetchone()
    _player_name_cached = _p_row[0] if _p_row else None
    # The team he pitched for in this game, not the one he is on now.
    _sides = team_in_game(conn, game_id, "pitcher", pitches_df["inning_topbot"].iloc[0])
    player_team_id = _sides[0] if _sides else None

    # Stat line for the outing. The official box score wins where it has a number: when a pitcher is replaced
    # during an at-bat, the walk or strikeout can count for either one.
    _bx_stats = None
    _bx_ip, _bx_r, _bx_er, _bx_era = None, None, None, None
    try:
        _bx = fetch_boxscore(game_id)
        _bx_stats = pitcher_daily_stats(_bx, player_id)
        if _bx_stats:
            _bx_ip = _bx_stats.get("ip")
            _bx_r = _bx_stats.get("r")
            _bx_er = _bx_stats.get("er")
            _raw_era = _bx_stats.get("season_era")
            if _raw_era not in (None, "-", "-.--"):
                try:
                    _bx_era = round(float(_raw_era), 2)
                except (ValueError, TypeError):
                    pass
    except Exception:
        pass

    events = pitches_df["events"]
    # Balls and strikes given by rule (pitch clock, intentional walk) were never thrown.
    n_thrown = int((~d.isin(AUTOMATIC_DESCRIPTIONS)).sum())
    stat_line = {
        "ip": _bx_ip or format_innings(outs_on_field(conn, pitches_df).sum()),
        "k": _bx_stats["k"] if _bx_stats else int(events.isin(["strikeout", "strikeout_double_play"]).sum()),
        "bb": _bx_stats["bb"] if _bx_stats else int(events.isin(["walk", "intent_walk"]).sum()),
        "h": int(pitches_df["events"].isin(["single","double","triple","home_run"]).sum()),
        "hr": int(pitches_df["events"].isin(["home_run"]).sum()),
        "r": _bx_r,
        "er": _bx_er,
        "era": _bx_era,
        "total_pitches": n_thrown,
        "total_whiffs": int(pitches_df["_whiff"].sum()),
        "zone_pct": _zone_pct(pitches_df),
        "first_pitch_strike_pct": round(
            pitches_df.loc[pitches_df["_first_pitch"], "_fp_strike"].mean() * 100, 1
        ) if pitches_df["_first_pitch"].any() else None,
    }

    stuff_season = None
    try:
        stuff_season = _stuff_plus_table(conn, season)
    except Exception:
        pass

    summaries = []
    total_pitches = int(pitches_df["pitch_type"].notna().sum())  # shares add to 100% of the typed pitches
    for pt, grp in pitches_df.groupby("pitch_type"):
        n = len(grp)
        swings = int(grp["_swing"].sum())
        whiffs = int(grp["_whiff"].sum())
        whiff_rate = whiffs / swings if swings > 0 else None

        sa = season_avg.get(pt)

        def mean_col(col):
            s = grp[col].dropna()
            return float(s.mean()) if not s.empty else None

        def rounded(value, digits):
            return None if value is None else round(value, digits)

        # Differences are taken before any rounding.
        def delta(val, col):
            if val is None or sa is None or pd.isna(sa[col]):
                return None
            return round(val - float(sa[col]), 1)

        velo = mean_col("release_speed")
        hb = mean_col("hb")
        ivb = mean_col("ivb")
        spin = mean_col("release_spin_rate")

        fp_pitches = grp[grp["_first_pitch"]]
        fp_strike_pct = round(fp_pitches["_fp_strike"].mean() * 100, 1) if not fp_pitches.empty else None
        zone_pct = _zone_pct(grp)

        pt_stuff = None
        if stuff_season is not None:
            try:
                idx = (player_id, pt)
                if idx in stuff_season.index:
                    pt_stuff = round(float(stuff_season.loc[idx, "stuff_plus"]), 0)
            except Exception:
                pass

        # New fields for the detailed outing breakdown table
        called_strikes_n = int(grp["_called_strike"].sum())
        k_count = int(grp["events"].isin(["strikeout", "strikeout_double_play"]).sum())
        rhh_n = int((grp["stand"] == "R").sum())
        lhh_n = int((grp["stand"] == "L").sum())
        yr_count = season_type_counts.get(pt, 0)
        yr_usage_pct = round(yr_count / season_total_all * 100, 1) if season_total_all > 0 else None

        summaries.append({
            "pitch_type": pt,
            "count": n,
            "usage_pct": round(n / total_pitches * 100, 1),
            "yr_usage_pct": yr_usage_pct,
            "rhh_count": rhh_n,
            "rhh_pct": round(rhh_n / total_pitches * 100, 1),
            "lhh_count": lhh_n,
            "lhh_pct": round(lhh_n / total_pitches * 100, 1),
            "avg_velo": rounded(velo, 2),
            "velo_delta": delta(velo, "avg_velo"),
            "avg_spin": rounded(spin, 0),
            "spin_delta": delta(spin, "avg_spin"),
            "avg_hb": rounded(hb, 1),
            "hb_delta": delta(hb, "avg_hb"),
            "avg_ivb": rounded(ivb, 1),
            "ivb_delta": delta(ivb, "avg_ivb"),
            "swings": swings,
            "called_strikes": called_strikes_n,
            "k_count": k_count,
            "whiffs": whiffs,
            "whiff_rate": round(whiff_rate * 100, 1) if whiff_rate is not None else None,
            "zone_pct": zone_pct,
            "first_pitch_strike_pct": fp_strike_pct,
            "stuff_plus": pt_stuff,
        })

    summaries.sort(key=lambda x: -x["count"])

    game_row = conn.execute(
        """SELECT g.game_date,
                  COALESCE(ht.abbreviation, CAST(g.home_team AS TEXT)) AS home_abbr,
                  COALESCE(at.abbreviation, CAST(g.away_team AS TEXT)) AS away_abbr
           FROM games g
           LEFT JOIN teams ht ON CAST(g.home_team AS INTEGER) = ht.team_id
           LEFT JOIN teams at ON CAST(g.away_team AS INTEGER) = at.team_id
           WHERE g.game_id = ?""",
        (game_id,),
    ).fetchone()

    home_abbr = game_row[1] if game_row else None
    away_abbr = game_row[2] if game_row else None

    # Find the opposing pitcher (the other pitcher who started that game)
    opp_row = conn.execute(
        """SELECT p.pitcher_id, pl.name
           FROM pitches p
           LEFT JOIN players pl ON pl.player_id = p.pitcher_id
           WHERE p.game_id = ? AND p.season = ? AND p.pitcher_id != ?
             AND p.inning_topbot != ?
           ORDER BY p.at_bat_number
           LIMIT 1""",
        (game_id, season, player_id, pitches_df["inning_topbot"].iloc[0]),
    ).fetchone()
    opp_pitcher = {"player_id": int(opp_row[0]), "name": opp_row[1] or "Opponent"} if opp_row else None

    player_name_row = (_player_name_cached,)

    # ---- at-bat sequences for pitch sequence chart ----
    RESULT_LABELS = {
        "strikeout": "K", "strikeout_double_play": "KDP",
        "walk": "BB", "intent_walk": "IBB",
        "single": "1B", "double": "2B", "triple": "3B", "home_run": "HR",
        "field_out": "OUT", "force_out": "FC", "grounded_into_double_play": "DP",
        "double_play": "DP", "sac_fly": "SF", "sac_bunt": "SH",
        "fielders_choice_out": "FC", "fielders_choice": "FC",
        "hit_by_pitch": "HBP", "catcher_interf": "CI",
        "other_out": "OUT", "triple_play": "TP",
    }
    sequences = []
    if "at_bat_number" in pitches_df.columns:
        for ab_num, ab_grp in pitches_df.sort_values("pitch_number").groupby("at_bat_number"):
            ab_pitches = [
                {
                    "pt": row["pitch_type"] if pd.notna(row["pitch_type"]) else "??",
                    "v": round(float(row["release_speed"]), 1) if pd.notna(row["release_speed"]) else None,
                    "d": row["description"] if pd.notna(row["description"]) else "",
                    "b": int(row["balls"]) if pd.notna(row["balls"]) else 0,
                    "s": int(row["strikes"]) if pd.notna(row["strikes"]) else 0,
                }
                for row in ab_grp.to_dict("records")
            ]
            ev_series = ab_grp["events"].dropna()
            raw_result = ev_series.iloc[-1] if not ev_series.empty else None
            result_label = RESULT_LABELS.get(raw_result, raw_result.upper()[:3] if raw_result else "?")
            sequences.append({
                "ab": int(ab_num),
                "inn": int(ab_grp["inning"].iloc[0]),
                "stand": ab_grp["stand"].iloc[0] if pd.notna(ab_grp["stand"].iloc[0]) else "R",
                "pitches": ab_pitches,
                "result": result_label,
                "raw_result": raw_result,
            })

    return {
        "game_id": game_id,
        "game_date": game_row[0] if game_row else None,
        "home_team": home_abbr,
        "away_team": away_abbr,
        "player_id": player_id,
        "player_name": player_name_row[0] if player_name_row else None,
        "player_team_id": player_team_id,
        "opp_pitcher": opp_pitcher,
        "max_ev": max_ev,
        "avg_ev": avg_ev,
        "max_velo": max_velo,
        "avg_velo": avg_velo,
        "stat_line": stat_line,
        "pitch_types": summaries,
        "sequences": sequences,
    }
