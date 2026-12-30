"""
/api/players and /api/player/{id} - the player page (index.html). Collects the numbers from the analytics
modules and packages them as JSON; the calculations live in analytics/, not here.
"""
import json
import random
from datetime import date

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from analytics.ages import ages_for
from analytics.archetypes import ARCHETYPE_DESCRIPTIONS, classify_batter_archetype
from analytics.percentiles import (
    batter_percentile_metrics, BATTER_POLARITY, PITCHER_POLARITY, player_percentiles,
    player_percentiles_allow_unqualified,
)
from analytics.player_body import all_bodies, body_for
from analytics.player_page import (
    batter_counting_stats, batter_pitch_type_table, batter_rolling_xwoba, pitcher_counting_stats,
    pitcher_pitch_table,
)
from analytics.stuff_model import overall_stuff_plus
from analytics.tunneling_pair_composite import pitcher_pairs_from_season
from api.cache import ttl_cache
from api.db import get_conn
from api.player_data import (
    _batter_pool, _clean, _deception_plus_badge, _field_zone_pcts, _il_status, _last_5_games,
    _league_avg_batter_row, _league_avg_xwoba, _league_swing_profile, _location_plus_badge, _movement_plot_data,
    _norm_split, _percentile_groups, _pitch_usage_by_stand, _pitcher_approach_angle_percentile, _pitcher_arm_angle,
    _pitcher_league_avg_row, _pitcher_pool, _pitcher_pool_unqualified, _pitcher_roles, _pitcher_rubber_position,
    _real_sabermetric, _season_era, _similar_arm_angle_movement, _stuff_breakdown, _stuff_plus_by_stand_table,
    _stuff_plus_table, _swing_profile_unsplit, _table_to_rows, _team_for_season, _teams_by_season,
    _tunneling_pair_season, _tunneling_plus_badge,
)
from api.presentation import (
    BATTER_FMT, BATTER_GROUPS, BATTER_LABELS, BATTER_TABLE_COLUMNS, format_value, PITCHER_FMT, PITCHER_GROUPS,
    PITCHER_LABELS, PITCHER_TABLE_COLUMNS, PITCHER_TABLE_FMT,
)
from config.model_policy import CURRENT_SEASON
from config.qualifiers import is_qualified_batter_season, is_qualified_pitcher_season

router = APIRouter(prefix="/api")


@ttl_cache()
def _all_players(conn, season):
    """Every player the search box can find, with role, latest season and what a result shows."""
    # One row per (player, role) across ALL seasons so inactive players still
    # appear in search. `latest_season` lets the frontend auto-select the
    # player's most recent active season instead of defaulting to the current
    # one (where they may have no data). The pitcher_role classification uses
    # the requested season for active players; inactive ones fall back to
    # their own latest season.
    #
    # The player/role/latest_season data itself comes from the precomputed
    # `qualified_players` table (analytics/qualified_players.py), not a live
    # scan here - the live version of this query (a GROUP BY over the full
    # `pitches` table, 8M+ rows) was confirmed via Docker memory testing to
    # stall 300+ seconds under a memory-constrained boot, with no page-cache
    # progress at all. Lazy-build it here if it's ever empty (fresh DB) so
    # there's no hard dependency on running tools/rebuild_qualified_players.py
    # first; the daily refresh keeps the current season up to date.
    from analytics.qualified_players import rebuild_qualified_players
    count = conn.execute("SELECT COUNT(*) FROM qualified_players").fetchone()[0]
    if count == 0:
        rebuild_qualified_players(conn)
    df = pd.read_sql("""
        SELECT pl.player_id, pl.name, pl.team_id, pl.position, pl.bats, pl.throws,
               qp.role, qp.latest_season
        FROM qualified_players qp
        JOIN players pl ON pl.player_id = qp.player_id
        ORDER BY pl.name
    """, conn)
    pitcher_roles = _pitcher_roles(conn, season)
    df = df.merge(
        pitcher_roles[["role"]].rename(columns={"role": "pitcher_role"}),
        left_on="player_id", right_index=True, how="left",
    )
    df.loc[df["role"] != "pitcher", "pitcher_role"] = None
    df = df.merge(all_bodies(conn), on="player_id", how="left")
    return df.astype(object).where(df.notna(), None)


@router.get("/players/all")
def list_all_players(
    season: int = Query(CURRENT_SEASON, ge=2015, le=2030),
    q: str = Query(default=""),
    conn=Depends(get_conn),
):
    records = _all_players(conn, season).to_dict(orient="records")
    if q:
        q_lower = q.lower()
        records = [r for r in records if q_lower in str(r.get("name", "")).lower()]
    return records


OFFSEASON_PICK_MIN_WAR = 3.0  # in the player's own role (pitching WAR for a pitcher, batting WAR for a batter)


@ttl_cache()
def _offseason_picks(conn):
    """Players the player page may open on in the offseason: last season's 3+ WAR players who also
    qualify for the site's own leaderboards that season (pitch or plate-appearance minimum), so the
    page never opens on a thin card. Empty in season, which here runs from the first regular-season
    game to the last scheduled one."""
    season = conn.execute("SELECT MAX(season) FROM games").fetchone()[0]
    last_game = conn.execute("SELECT MAX(game_date) FROM schedule_games WHERE game_date LIKE ?", (f"{season}-%",)).fetchone()[0]
    if last_game is None or date.today().isoformat() <= last_game:
        return []
    strong = conn.execute(
        "SELECT a.player_id, q.role FROM player_advanced_stats a JOIN qualified_players q ON q.player_id = a.player_id "
        "WHERE a.season = ? AND CASE q.role WHEN 'pitcher' THEN a.war_pitching ELSE a.war_batting END >= ?",
        (season, OFFSEASON_PICK_MIN_WAR)).fetchall()
    pitches = dict(conn.execute("SELECT pitcher_id, COUNT(*) FROM pitches WHERE season = ? GROUP BY pitcher_id", (season,)))
    plate_appearances = dict(conn.execute(
        "SELECT batter_id, COUNT(DISTINCT game_id || '-' || at_bat_number) FROM pitches WHERE season = ? GROUP BY batter_id", (season,)))
    return [pid for pid, role in strong
            if (is_qualified_pitcher_season(pitches.get(pid, 0), season) if role == "pitcher"
                else is_qualified_batter_season(plate_appearances.get(pid, 0)))]


@router.get("/players/offseason-pick")
def offseason_pick(conn=Depends(get_conn)):
    """A different strong player on every visit; null in season, when the page opens on the top performer."""
    picks = _offseason_picks(conn)
    return {"player_id": random.choice(picks) if picks else None}


# Player-page checkpoint labels, in the exact order _build_player_steps
# below yields them - the frontend's loading bar reads step INDEX against
# this same count (both roles yield exactly PLAYER_LOAD_STEPS steps, see
# the "step" yields below), not the label text, so this list only needs to
# stay in sync for humans reading the two side by side.
PLAYER_LOAD_STEPS = 6


def _build_player_steps(conn, player_id, role, split, season):
    """Same computation get_player() used to do inline, restructured as a
    generator that yields ("step", label) after each major phase completes,
    then a final ("done", payload) - lets the plain JSON endpoint and the
    checkpoint-streaming endpoint below share one code path (so they can't
    drift out of sync) while giving the streaming one real progress points
    tied to actual work finishing, not a fake timer. Every phase boundary
    here is a genuine one already implicit in the original function's own
    blank-line groupings - no new work was reordered or split up to make
    this happen."""
    player_row = conn.execute(
        "SELECT name, team_id, bats, throws, position FROM players WHERE player_id = ?", (player_id,)
    ).fetchone()
    if player_row is None:
        raise HTTPException(status_code=404, detail="Player not found")
    name, team_id, bats, throws, position = player_row
    split_filter = _norm_split(split)

    team_id = _team_for_season(conn, player_id, season, role) or team_id
    base = {"player_id": player_id, "name": name, "team_id": team_id, "position": position, "role": role, "split": split, "season": season}
    # team_id is the team he played for most that season; teams is all of them, in order.
    base["teams"] = _teams_by_season(conn, player_id, role).get(season, [])
    # The last five games come from live box scores (five MLB API calls for a player nobody has opened
    # yet), so the page no longer waits for them: it renders at once and fills the card from
    # /player/{id}/last-5 (the top-performer highlight was already loaded that way).
    base["age"] = ages_for(conn, [player_id]).get(player_id)
    base.update(body_for(conn, player_id))
    base["last_5_games"] = []
    base["last_5_pending"] = True
    base["il_status"] = _il_status(conn, player_id)
    if role == "pitcher":
        # SP/RP, not L/RHP - handedness is dropped here per direction (it's
        # already unambiguous from the movement plot's own throws-based HB
        # sign convention), reusing the same classify_pitcher_roles() pool
        # the games-started lookup below already needs.
        pitcher_roles = _pitcher_roles(conn, season)
        base["handedness"] = pitcher_roles.loc[player_id, "role"] if player_id in pitcher_roles.index else None
        base["throws"] = throws
    else:
        base["handedness"] = f"Bats {bats}" if bats else None
        base["bats"], base["throws"] = bats, throws
    yield ("step", "Loading player info")

    if role == "pitcher":
        pool = _pitcher_pool(conn, season, split_filter)
        stuff = _stuff_plus_table(conn, season)
        roles = pitcher_roles
        gs = int(roles.loc[player_id, "games_started"]) if player_id in roles.index else None
        yield ("step", "Loading league pools")

        stats = pitcher_counting_stats(conn, season, player_id, split_filter, games_started=gs)
        overall_stuff = overall_stuff_plus(stuff, player_id)
        era = _season_era(conn, player_id, season)

        # Real xFIP (MLB Stats API sabermetrics, see pulls/daily/pull_season_stats.py)
        # has no opposing-batter-hand split, same reasoning as ERA above - use
        # it on the unsplit ALL view. L/R shows an estimate, filled in below from
        # the same pool as its percentile bar.
        is_all_split = not split_filter or split_filter == "ALL"
        real_xfip = _real_sabermetric(conn, season, player_id, "xfip") if is_all_split else None
        xfip_label = "xFIP" if real_xfip is not None else "xFIP (approx)"
        real_war = _real_sabermetric(conn, season, player_id, "war_pitching")

        base["card"] = [
            {"label": "IP", "value": stats["ip"]},
            {"label": "K", "value": stats["k"]},
            {"label": "GS", "value": stats["gs"] if stats["gs"] is not None else "-"},
            {"label": "OPS against", "value": format_value(stats["OPS"], "{:.3f}")},
            {"label": "ERA (season)", "value": era if era is not None else "-"},
            {"label": xfip_label, "value": format_value(real_xfip, "{:.2f}")},
            {"label": "fWAR", "value": format_value(real_war, "{:.1f}")},
        ]
        base["badge"] = {
            "kind": "stuff_plus",
            "value": _clean(overall_stuff),
            "value_str": format_value(overall_stuff, "{:.0f}") if _clean(overall_stuff) is not None else "N/A",
        }
        yield ("step", "Computing stats")

        deception_plus = _deception_plus_badge(season, player_id)
        tunneling_plus = _tunneling_plus_badge(conn, season, player_id)
        location_plus = _location_plus_badge(conn, season, player_id)
        base["deception_badge"] = {
            "value": _clean(deception_plus),
            "value_str": format_value(deception_plus, "{:.0f}") if deception_plus is not None else "N/A",
            "season": season,
        }
        base["tunneling_badge"] = {
            "value": _clean(tunneling_plus),
            "value_str": format_value(tunneling_plus, "{:.0f}") if tunneling_plus is not None else "N/A",
            "season": season,
        }
        base["location_badge"] = {
            "value": _clean(location_plus),
            "value_str": format_value(location_plus, "{:.0f}") if location_plus is not None else "N/A",
            "season": season,
        }

        # Unqualified players still get real percentile bars (Baseball
        # Savant's own convention), ranked against the QUALIFIED population
        # only, shaded on the frontend via the qualified flag - see
        # player_percentiles_allow_unqualified's docstring for exactly how
        # the ranking population is kept clean of the unqualified player's
        # own row. The threshold-free pool is only ever built (a real,
        # second league-wide query) when actually needed.
        unqualified_pool = None if player_id in pool.index else _pitcher_pool_unqualified(conn, season, split_filter)
        pct, pct_qualified = player_percentiles_allow_unqualified(pool, player_id, PITCHER_POLARITY, unqualified_pool)
        if real_xfip is None and "xfip" in pct:
            next(c for c in base["card"] if c["label"] == xfip_label)["value"] = format_value(pct["xfip"][0], "{:.2f}")
        base["percentiles"] = _percentile_groups(pct, PITCHER_LABELS, PITCHER_FMT, PITCHER_GROUPS, qualified=pct_qualified)
        # FB VAA's percentile itself is never flipped for a sinkerballer -
        # it stays a plain "how flat is this fastball vs. others of the same
        # type" rank for every pitcher - but a low percentile means
        # something different (good, not bad) for a pitcher whose PRIMARY
        # fastball is a sinker, so attach an explanatory note rather than
        # silently inverting the number.
        if player_id in pool.index and pool.loc[player_id].get("fb_vaa_primary_type") == "SI":
            for group in base["percentiles"]:
                for m in group["metrics"]:
                    if m["key"] == "fb_vaa":
                        m["note"] = "Sinkerballers want a steep angle, so a low percentile is good here."
        yield ("step", "Computing percentiles")

        # Movement is a property of the pitch itself, not who's in the box -
        # deliberately NOT filtered by split_filter (unlike everything else
        # on this page) so the plot stays static across the L/R toggle;
        # season is still a real axis (a real arsenal can differ year to
        # year) and is not held fixed here.
        mv = _movement_plot_data(conn, season, player_id)
        arm_angle = _pitcher_arm_angle(conn, season, player_id)
        base["pitch_usage_by_stand"] = _pitch_usage_by_stand(conn, season, player_id)
        aa_pct = _pitcher_approach_angle_percentile(conn, season, player_id, throws)
        base["rubber_position"] = {
            "release_pos_x": _clean(_pitcher_rubber_position(conn, season, player_id)),
            "throws": throws,
            "angle_deg": _clean(aa_pct["angle_deg"]) if aa_pct else None,
            "percentile": _clean(aa_pct["percentile"]) if aa_pct else None,
        }
        base["babip_against"] = {
            "value": _clean(stats["babip"]),
            "value_str": format_value(stats["babip"], "{:.3f}"),
        }


        summary_rows = []
        filtered = mv
        if not mv.empty:
            closest_frames = []
            for pt, group in mv.groupby("pitch_type"):
                avg_hb, avg_ivb = group["HB"].mean(), group["IVB"].mean()
                summary_rows.append({
                    "pitch_type": pt, "hb": _clean(avg_hb), "ivb": _clean(avg_ivb), "n_pitches": len(group),
                })
                # Only plot the half of points closest to this pitch type's
                # own average shape - decluttering, the summary stats above
                # are still computed from every pitch, not just the kept half.
                dist = ((group["HB"] - avg_hb) ** 2 + (group["IVB"] - avg_ivb) ** 2) ** 0.5
                keep_n = max(1, len(group) // 2)
                closest_frames.append(group.loc[dist.sort_values().index[:keep_n]])
            filtered = pd.concat(closest_frames)
            summary_rows.sort(key=lambda r: -r["n_pitches"])

        peer_movement = _similar_arm_angle_movement(conn, season, player_id)
        arm_side = -1 if throws == "L" else 1  # the peers' HB is arm-side positive
        base["movement_plot"] = {
            "arm_angle": _clean(arm_angle),
            "points": [
                {"pitch_type": r["pitch_type"], "hb": _clean(r["HB"]), "ivb": _clean(r["IVB"])}
                for r in filtered.to_dict("records")
            ] if not mv.empty else [],
            "summary": summary_rows,
            # Real league-wide average movement per pitch type, among OTHER
            # pitchers whose own season-average arm angle is within +/-3deg
            # of this pitcher's - powers the movement plot's "average
            # movement" reference circles (a delivery-comparable peer
            # group's average, not this pitcher's own self-referential mean).
            "peer_avg_movement": {
                pt: {"hb": _clean(v["hb"] * arm_side), "ivb": _clean(v["ivb"]),
                     "n_pitchers": int(v["n_pitchers"]), "n_pitches": int(v["n_pitches"])}
                for pt, v in peer_movement.items()
            },
        }
        yield ("step", "Computing movement profile")

        table = pitcher_pitch_table(conn, season, player_id, split_filter, stuff)

        stuff_by_stand = _stuff_plus_by_stand_table(conn, season)
        pitch_types_ordered = list(table.index) if not table.empty else []
        base["stuff_breakdown"] = _stuff_breakdown(stuff, stuff_by_stand, overall_stuff, player_id, pitch_types_ordered)

        if not table.empty:
            table = table.sort_values("usage_pct", ascending=False)
            total_row = _pitcher_league_avg_row(conn, season, split_filter)
            rows, total_row_cells = _table_to_rows(table, PITCHER_TABLE_COLUMNS, PITCHER_TABLE_FMT, total_row)
        else:
            rows, total_row_cells = [], None
        base["pitch_table"] = {"columns": [{"key": k, "label": v} for k, v in PITCHER_TABLE_COLUMNS],
                                "rows": rows, "summary_row": total_row_cells, "summary_label": "League Avg"}
        yield ("step", "Building pitch table")

    else:
        pool = _batter_pool(conn, season, split_filter)
        yield ("step", "Loading league pools")

        stats = batter_counting_stats(conn, season, player_id, split_filter)

        base["card"] = [
            {"label": "PA", "value": stats["n_pa"]},
            {"label": "HR", "value": stats["hr"]},
            {"label": "AVG", "value": format_value(stats["AVG"], "{:.3f}").lstrip("0")},
            {"label": "OBP", "value": format_value(stats["OBP"], "{:.3f}").lstrip("0")},
            {"label": "OPS", "value": format_value(stats["OPS"], "{:.3f}").lstrip("0")},
        ]
        if not split_filter:  # season totals: no source splits them by the pitcher's throwing hand
            base["card"] += [
                {"label": "wRC+", "value": format_value(_real_sabermetric(conn, season, player_id, "wrc_plus"), "{:.0f}")},
                {"label": "fWAR", "value": format_value(_real_sabermetric(conn, season, player_id, "war_batting"), "{:.1f}")},
            ]

        all_pool = _batter_pool(conn, season, None)
        archetype_pct = player_percentiles(all_pool, player_id, BATTER_POLARITY)
        archetype = classify_batter_archetype(archetype_pct) if archetype_pct else None
        base["badge"] = {
            "kind": "archetype",
            "value": archetype,
            "description": ARCHETYPE_DESCRIPTIONS.get(archetype, "") if archetype else "",
        } if archetype else None
        yield ("step", "Computing stats")

        # Same unqualified-but-shaded treatment as the pitcher side above.
        # Only this batter's row: building the whole league's took the 1 GB machine out of memory.
        unqualified_pool = None if player_id in pool.index else batter_percentile_metrics(
            conn, season, throws_filter=split_filter, player_id=player_id)
        pct, pct_qualified = player_percentiles_allow_unqualified(pool, player_id, BATTER_POLARITY, unqualified_pool)
        base["percentiles"] = _percentile_groups(pct, BATTER_LABELS, BATTER_FMT, BATTER_GROUPS, qualified=pct_qualified)
        yield ("step", "Computing percentiles")

        zones = _field_zone_pcts(conn, season, player_id, split_filter)
        base["swing_field"] = {
            "lf": _clean(zones["lf"]), "cf": _clean(zones["cf"]), "rf": _clean(zones["rf"]),
            "locations": zones["locations"],
            "highlight_side": zones["highlight_side"],
            "highlight_opacity": _clean(zones["highlight_opacity"]),
        }

        # Swing description cards (Attack Angle/Direction/Length/Tilt) are
        # deliberately NOT split-aware, per direction - a swing doesn't
        # change based on who's selected as the opposing hand toggle, same
        # reasoning the pitcher side's movement plot already uses. profile
        # is loaded unsplit (None), and percentiles/archetypes come from
        # `archetype_pct` (the ALL-split pool computed above for the
        # archetype badge) instead of the split-aware `pct`, so nothing
        # here moves when the page's L/R toggle changes.
        profile = _swing_profile_unsplit(conn, season, player_id)
        league_swing = _league_swing_profile(conn, season)
        bat_speed_pct = archetype_pct.get("bat_speed", (None, None))[1]
        swing_length_pct = archetype_pct.get("swing_length", (None, None))[1]
        attack_angle_pct = archetype_pct.get("attack_angle", (None, None))[1]
        attack_direction_pct = archetype_pct.get("attack_direction", (None, None))[1]
        swing_tilt_value, swing_tilt_pct = archetype_pct.get("swing_path_tilt", (None, None))
        # The league average for this one comes from the same unsplit all_pool
        # (a plain column mean across every qualifying batter).
        league_swing_tilt = all_pool["swing_path_tilt"].mean() if "swing_path_tilt" in all_pool else None
        base["swing_3d"] = {
            "bat_speed": _clean(profile.get("bat_speed")),
            "bat_speed_pct": _clean(bat_speed_pct),
            "attack_angle": _clean(profile.get("attack_angle")),
            "attack_angle_pct": _clean(attack_angle_pct),
            "attack_direction": _clean(profile.get("attack_direction")),
            "attack_direction_pct": _clean(attack_direction_pct),
            "swing_length": _clean(profile.get("swing_length")),
            "swing_length_pct": _clean(swing_length_pct),
            "swing_path_tilt": _clean(swing_tilt_value),
            "swing_path_tilt_pct": _clean(swing_tilt_pct),
            "league_avg": {
                "bat_speed": _clean(league_swing.get("bat_speed")),
                "attack_angle": _clean(league_swing.get("attack_angle")),
                "attack_direction": _clean(league_swing.get("attack_direction")),
                "swing_length": _clean(league_swing.get("swing_length")),
                "swing_path_tilt": _clean(league_swing_tilt),
            },
        }
        yield ("step", "Computing swing profile")

        table = batter_pitch_type_table(conn, season, player_id, split_filter)
        if not table.empty:
            lg_row = _league_avg_batter_row(conn, season, split_filter)
            rows, league_row = _table_to_rows(table, BATTER_TABLE_COLUMNS, PITCHER_TABLE_FMT | {
                "OPS": "{:.3f}", "wOBA": "{:.3f}", "xwOBA": "{:.3f}", "K_pct": "{:.1%}",
                "whiff_pct": "{:.1%}", "barrel_pct": "{:.1%}", "pct_faced": "{:.1%}",
            }, lg_row)
        else:
            rows, league_row = [], None
        base["pitch_type_table"] = {"columns": [{"key": k, "label": v} for k, v in BATTER_TABLE_COLUMNS],
                                     "rows": rows, "summary_row": league_row, "summary_label": "League Avg"}
        yield ("step", "Building pitch table")

    yield ("done", base)


@router.get("/player/{player_id}")
def get_player(
    player_id: int,
    role: str = Query("pitcher", pattern="^(pitcher|batter)$"),
    split: str = Query("ALL", pattern="^(ALL|L|R)$"),
    season: int = Query(CURRENT_SEASON, ge=2015, le=2030),
    conn=Depends(get_conn),
):
    for kind, payload in _build_player_steps(conn, player_id, role, split, season):
        if kind == "done":
            return payload
    raise HTTPException(status_code=500, detail="Player payload generator produced no result")


@router.get("/player/{player_id}/last-5")
def get_player_last_5(
    player_id: int,
    role: str = Query("pitcher", pattern="^(pitcher|batter)$"),
    season: int = Query(CURRENT_SEASON, ge=2015, le=2030),
    conn=Depends(get_conn),
):
    """Last five games with the top-performer highlight filled in - the part of
    the player payload that needs full-day leaderboards, split out so the page
    doesn't wait on it."""
    games = _last_5_games(conn, season, player_id, role)
    if games is None:
        raise HTTPException(status_code=502, detail="Recent games couldn't be loaded")
    return {"last_5_games": games}


@router.get("/player/{player_id}/progress")
def get_player_progress(
    player_id: int,
    role: str = Query("pitcher", pattern="^(pitcher|batter)$"),
    split: str = Query("ALL", pattern="^(ALL|L|R)$"),
    season: int = Query(CURRENT_SEASON, ge=2015, le=2030),
):
    """Newline-delimited-JSON version of GET /player/{id} for the Player
    page's own loading bar: one line per real checkpoint as
    _build_player_steps finishes it (`{"type":"progress","step":...,
    "index":N,"total":PLAYER_LOAD_STEPS}`), then one final line with the
    complete payload (`{"type":"done","data":{...}}`) - same computation,
    same result, just observable mid-flight instead of arriving as a single
    opaque wait. Opens its OWN sqlite connection (rather than the usual
    Depends(get_conn)) since that dependency's cleanup timing relative to a
    StreamingResponse's body being fully sent isn't guaranteed the way a
    plain return value's is - this sidesteps the question entirely."""
    import sqlite3
    from api.db import DB_PATH

    # Checked BEFORE the StreamingResponse is constructed - a StreamingResponse
    # commits to its 200 status as soon as it starts sending, before it pulls
    # even the first item from the body generator, so a 404 raised from
    # inside gen() below would arrive as a broken 200 response instead of a
    # clean 404. This mirrors _build_player_steps' own not-found check so a
    # bad player_id fails the same way on both endpoints.
    precheck_conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    try:
        exists = precheck_conn.execute(
            "SELECT 1 FROM players WHERE player_id = ?", (player_id,)
        ).fetchone()
    finally:
        precheck_conn.close()
    if exists is None:
        raise HTTPException(status_code=404, detail="Player not found")

    def gen():
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA cache_size = -32000")
        conn.execute("PRAGMA temp_store = MEMORY")
        conn.execute("PRAGMA mmap_size = 268435456")
        try:
            index = 0
            for kind, payload in _build_player_steps(conn, player_id, role, split, season):
                if kind == "step":
                    index += 1
                    yield json.dumps({"type": "progress", "step": payload, "index": index, "total": PLAYER_LOAD_STEPS}) + "\n"
                else:
                    yield json.dumps({"type": "done", "data": payload}) + "\n"
        finally:
            conn.close()

    return StreamingResponse(gen(), media_type="application/x-ndjson")


# ---------------------------------------------------------------------------
# Part C2: Tunneling pair composite (separate endpoint — slow first call)
# ---------------------------------------------------------------------------

@router.get("/player/{player_id}/tunneling-pairs")
def get_tunneling_pairs(
    player_id: int,
    season: int = Query(CURRENT_SEASON, ge=2015, le=2030),
    conn=Depends(get_conn),
):
    """Per-pitch-type-pair tunneling composite scores for one pitcher-season.
    Returned as a separate endpoint (not baked into /player/{id}) because
    the first season call builds all ~2700 pairs (~minutes); subsequent calls
    are cached. The frontend fetches this after the main player payload lands."""
    try:
        all_season_pairs = _tunneling_pair_season(conn, season)
    except Exception:
        return []
    if all_season_pairs.empty:
        return []
    total_row = conn.execute(
        "SELECT COUNT(*) FROM pitches WHERE pitcher_id = ? AND season = ?",
        (player_id, season),
    ).fetchone()
    total_pitches = total_row[0] if total_row else None
    return pitcher_pairs_from_season(all_season_pairs, player_id, total_pitches)


# ---------------------------------------------------------------------------
# Part C2: Player season list (seasons with pitch data + team per season)
# ---------------------------------------------------------------------------

@router.get("/players/{player_id}/seasons")
def get_player_seasons(player_id: int, conn=Depends(get_conn)):
    """Seasons this player has pitch data in, most recent first.
    Each entry includes the team_id they were on that season (most-used team).
    Team derivation differs by role:
      - pitcher in Top inning  → pitching for home team
      - pitcher in Bot inning  → pitching for away team
      - batter  in Top inning  → batting for away team
      - batter  in Bot inning  → batting for home team
    We run separate subqueries for each role and aggregate before picking the
    plurality team per season so two-way players also work correctly."""
    rows = conn.execute(
        """
        SELECT season, team_id, SUM(n) AS total FROM (
            SELECT p.season,
                   CASE p.inning_topbot WHEN 'Top' THEN g.home_team ELSE g.away_team END AS team_id,
                   COUNT(*) AS n
            FROM pitches p JOIN games g ON p.game_id = g.game_id
            WHERE p.pitcher_id = ?
            GROUP BY p.season, team_id
            UNION ALL
            SELECT p.season,
                   CASE p.inning_topbot WHEN 'Top' THEN g.away_team ELSE g.home_team END AS team_id,
                   COUNT(*) AS n
            FROM pitches p JOIN games g ON p.game_id = g.game_id
            WHERE p.batter_id = ?
            GROUP BY p.season, team_id
        )
        GROUP BY season, team_id
        ORDER BY season DESC, total DESC
        """,
        (player_id, player_id),
    ).fetchall()

    seen = {}
    for season, team_id, _ in rows:
        if season not in seen:
            seen[season] = int(team_id) if team_id else None

    return [{"season": s, "team_id": t} for s, t in seen.items()]


@router.get("/players/{player_id}/career-seasons")
def get_career_seasons(player_id: int, role: str = Query("pitcher", pattern="^(pitcher|batter)$"),
                       conn=Depends(get_conn)):
    """Seasons this player has pitch data in as a pitcher or as a batter, newest first. Feeds the
    player page's year buttons, so they only offer years inside the player's career. Asks the
    (season, player) indexes about each season instead of reading the player's pitches."""
    column = "pitcher_id" if role == "pitcher" else "batter_id"
    seasons = [r[0] for r in conn.execute("SELECT DISTINCT season FROM games ORDER BY season DESC")]
    return [s for s in seasons
            if conn.execute(f"SELECT 1 FROM pitches WHERE season = ? AND {column} = ? LIMIT 1", (s, player_id)).fetchone()]


@router.get("/players/{player_id}/rolling-xwoba")
def get_rolling_xwoba(
    player_id: int,
    season: int = Query(CURRENT_SEASON, ge=2015, le=2030),
    conn=Depends(get_conn),
):
    """Raw per-qualifying-PA xwOBA for a batter; client computes horizons and smoothing."""
    points = batter_rolling_xwoba(conn, season, player_id)
    lg_avg = _league_avg_xwoba(conn, season)
    return {"points": points, "league_avg": lg_avg}
