"""
Distance features for the live Tunneling+ (analytics/tunneling_pair_composite.py).
A genuine methodology revision of v1
(analytics/tunneling_model.py, UNTOUCHED by this file - v1's live artifacts
and scoring stay exactly as they are until a separate promotion decision).

## What changed from v1, and why

1. **Pitcher-specific commit point, not a fixed 23.5 ft.** v1 used one
   constant decision-point distance for every pitch thrown by every
   pitcher - a real, documented limitation (see tunneling_model.py's own
   docstring). v2 instead finds, per pitcher-season, that pitcher's own
   fastest fastball-family pitch (FF/SI/FC, whichever has the highest mean
   effective_speed) and computes where THAT pitch actually was 150ms
   before it arrived at the plate, using each qualifying pitch's own real
   trajectory - not a velocity-adjusted formula, the pitch's own physics.
   Every pitch that pitcher throws (any type) is then evaluated at THAT
   pitcher's own commit_point_distance. See build_commit_point_table().
2. **Junk pitch types excluded** (PO/UN/EP) from eligible pairs - same
   MODEL_EXCLUDED set Stuff+ uses (imported, not duplicated, so the
   two models can't silently drift on what counts as "not a real pitch").
   KN stays eligible - a real competitive pitch type, not junk data, same
   reasoning as Stuff+.
3. **New distance-based feature, shape_break_plus** - captures a pair that
   "pops apart early, tracks back late" (or the reverse) relative to a
   straight-line interpolation between release and the commit point - see
   add_pair_features() below.

## Reused from v1 unchanged

position_at_y() and _pairwise_mean_dist() (imported from
analytics.tunneling_model) - the underlying trajectory physics and the
full-pairwise-mean-distance methodology are NOT part of what this revision
changes (see tunneling_model.py's own docstring for why pairwise, not
centroid-to-centroid, is already the validated right call). Re-deriving
them here would risk a silent drift between v1 and v2 on math that isn't
actually in scope for this revision.
"""
import numpy as np
import pandas as pd

from config.qualifiers import MODEL_EXCLUDED
from analytics.tunneling_model import Y0, PLATE_Y, position_at_y, _pairwise_mean_dist

FB_TYPES = ["FF", "SI", "FC"]  # fastball-family shapes eligible as the
    # pitcher's "fastest fastball" reference - same candidate set Stuff+
    # v3 uses for its own primary-fastball classification, but the
    # SELECTION criterion here is highest velocity, not highest usage -
    # a genuinely different question ("which pitch sets the hitter's
    # timing clock" vs. "which pitch is thrown most").

COMMIT_TIME_OFFSET_S = 0.150  # seconds before arrival at the plate - the
    # hitter reaction-time criterion Part B is built around, replacing
    # v1's fixed 23.5ft-from-plate constant with a fixed TIME-before-
    # arrival constant applied to each pitcher's own fastest real pitch.

MIN_PITCHES_PER_TYPE = 100  # matches v1's default; Part A.2 tests 200 too.
DISTANCE_FLOOR = 1.8  # inches - identical to v1's DISTANCE_FLOOR, same
    # reasoning (a divisor floor so near-zero separation doesn't produce
    # an explosive similarity score).

ANCHOR_TYPES = {"FF", "SI"}  # unchanged from v1.

RAW_QUERY_COLUMNS = [
    "pitcher_id", "pitch_type", "season", "release_pos_x", "release_pos_z", "vx0", "vy0", "vz0",
    "ax", "ay", "az", "plate_x", "plate_z", "effective_speed",
]


def load_pitches(conn, season, pitcher_id=None):
    """Same shape as v1's load_pitcher_pitches, plus effective_speed (for
    fastest-fastball classification) - and the PO/UN/EP exclusion applied here,
    at load time, so every downstream function only ever sees eligible
    pitch types."""
    where = "WHERE season = ?"
    params = [season]
    if pitcher_id is not None:
        where += " AND pitcher_id = ?"
        params.append(pitcher_id)
    chunks = list(pd.read_sql(f"""
        SELECT {', '.join(RAW_QUERY_COLUMNS)}
        FROM pitches
        {where}
    """, conn, params=params, chunksize=100_000))
    df = pd.concat(chunks, ignore_index=True) if chunks else pd.DataFrame(columns=RAW_QUERY_COLUMNS)
    df["pitch_type"] = df["pitch_type"].replace({"KC": "CU"})
    df = df[~df["pitch_type"].isin(MODEL_EXCLUDED)]
    required = ["release_pos_x", "release_pos_z", "vx0", "vy0", "vz0", "ax", "ay", "az", "plate_x", "plate_z"]
    df = df.dropna(subset=required + ["pitch_type"])
    return df


# --------------------------------------------------------------------- #
# Part B - pitcher-specific commit point
# --------------------------------------------------------------------- #

def _time_to_y(vy0, ay, target_y):
    """Time (seconds) for a pitch to travel from Y0 (measurement plane) to
    target_y, from the same constant-acceleration solve position_at_y()
    uses (v1/metrics.py's compute_vaa) - here returning t itself rather
    than the (x, z) position at that t."""
    vy0, ay = np.asarray(vy0, dtype=float), np.asarray(ay, dtype=float)
    with np.errstate(invalid="ignore"):
        vy_f = -np.sqrt(vy0 ** 2 - 2 * ay * (Y0 - target_y))
        t = (vy_f - vy0) / ay
    return t


def _y_at_time(vy0, ay, t):
    """Forward kinematic y-position (distance from the Y0 measurement
    plane, feet) at a given time t - the inverse operation of
    _time_to_y()/position_at_y() (those solve for t given a target
    position; this solves for position given a target t)."""
    return Y0 + vy0 * t + 0.5 * ay * t ** 2


def commit_point_distance_per_pitch(vy0, ay, time_offset_s=COMMIT_TIME_OFFSET_S):
    """Distance from the plate (feet), for EACH individual pitch, at
    `time_offset_s` before that specific pitch's own arrival - uses that
    pitch's own vy0/ay, not a league-average or pitcher-average velocity,
    so two pitches of the same nominal type still get individually
    correct answers if their velocity varies start to finish. NaN in,
    NaN out (a pitch with an unsolvable trajectory, e.g. ay >= 0, returns
    NaN via the same sqrt-of-negative mechanism position_at_y already
    relies on elsewhere in this codebase).

    Note on direction, confirmed empirically not assumed: this grows WITH
    velocity (harder throwers commit FARTHER from the plate, not closer) -
    a fixed TIME-before-arrival criterion converts to distance roughly as
    time_offset * velocity, so a faster pitch has covered more ground by
    that fixed time and is proportionally farther out. Intuitive once
    stated (more ground covered per unit time), but confirmed against
    real data (r=0.964 between fastest_fb_velo and commit_point_distance)
    rather than assumed from the formula alone - see build_tunneling_v2_
    dataset.py's Part B.3 output."""
    t_plate = _time_to_y(vy0, ay, PLATE_Y)
    t_commit = t_plate - time_offset_s
    y_commit = _y_at_time(vy0, ay, t_commit)
    return y_commit - PLATE_Y


def build_commit_point_table(df, time_offset_s=COMMIT_TIME_OFFSET_S):
    """Part B.1/B.2: one row per (pitcher_id, season) - fastest_fb_type
    (whichever of FF/SI/FC has the highest mean effective_speed that
    pitcher-season - a velocity question, deliberately NOT the usage
    question Stuff+ v3's own primary-fastball classification answers),
    fastest_fb_velo (that type's own mean effective_speed), and
    commit_point_distance (mean, across every real pitch of that type, of
    each pitch's own distance-from-plate `time_offset_s` before its own
    arrival - defaults to COMMIT_TIME_OFFSET_S/150ms, but callers compare
    150ms vs. 200ms by passing this explicitly). A pitcher-season with
    none of FF/SI/FC gets no row at all - real, small edge case, same as
    Stuff+ v3's fastball-reference table.

    `df` must already have pitch_type KC->CU merged (done in load_pitches)
    and needs effective_speed/vy0/ay - the raw query columns already
    include all three.
    """
    fb = df[df["pitch_type"].isin(FB_TYPES)].dropna(subset=["effective_speed", "vy0", "ay"])
    profile = fb.groupby(["pitcher_id", "season", "pitch_type"]).agg(
        n_pitches=("pitch_type", "size"),
        fastest_fb_velo=("effective_speed", "mean"),
    ).reset_index()

    idx = profile.groupby(["pitcher_id", "season"])["fastest_fb_velo"].idxmax()
    fastest = profile.loc[idx, ["pitcher_id", "season", "pitch_type", "fastest_fb_velo"]].rename(
        columns={"pitch_type": "fastest_fb_type"}
    )

    # Per-pitch commit-point distance, restricted to each pitcher-season's
    # OWN fastest_fb_type pitches, then averaged to one number.
    merged = fb.merge(fastest[["pitcher_id", "season", "fastest_fb_type"]], on=["pitcher_id", "season"], how="inner")
    merged = merged[merged["pitch_type"] == merged["fastest_fb_type"]]
    merged["commit_point_distance"] = commit_point_distance_per_pitch(
        merged["vy0"].to_numpy(dtype=float), merged["ay"].to_numpy(dtype=float), time_offset_s=time_offset_s
    )
    merged = merged.dropna(subset=["commit_point_distance"])
    commit_dist = merged.groupby(["pitcher_id", "season"])["commit_point_distance"].mean().reset_index()

    out = fastest.merge(commit_dist, on=["pitcher_id", "season"], how="inner")
    return out[["pitcher_id", "season", "fastest_fb_type", "fastest_fb_velo", "commit_point_distance"]]


# --------------------------------------------------------------------- #
# Part C - pair-level distance features at the pitcher-specific commit point
# --------------------------------------------------------------------- #

def pitch_type_centroids(df):
    """Per (pitcher_id, season, pitch_type) pitch count - grouped by
    season too, not just pitcher_id, since this dataset spans multiple
    seasons (unlike v1's own pitch_type_centroids, which only ever saw one
    season's df at a time and could get away with a pitcher_id-only
    group). Pooling across seasons here would silently corrupt every
    downstream qualification decision - confirmed as a real bug during
    initial testing (a KeyError surfaced it, but the qualification-set
    version would have failed silently instead)."""
    return df.groupby(["pitcher_id", "season", "pitch_type"]).agg(n_pitches=("pitch_type", "size")).reset_index()


def pairwise_distance_features(df, centroids, commit_table, min_pitches_per_type=MIN_PITCHES_PER_TYPE):
    """One row per (pitcher_id, type_a, type_b), both clearing
    min_pitches_per_type - release_distance (at Y0, i.e. the release
    plane), mid_distance (actual, at the geometric midpoint-by-feet
    between release and this pitcher's own commit point),
    commit_distance (at this pitcher's own commit_point_distance - the
    input to tunnel_spread_plus), and plate_distance (at PLATE_Y). A
    pitcher-season with no commit_point_distance (no qualifying FF/SI/FC)
    is skipped entirely - there's no principled commit point to evaluate
    at."""
    commit_lookup = commit_table.set_index(["pitcher_id", "season"])["commit_point_distance"].to_dict()
    qualifying_index = set(map(
        tuple, centroids[centroids["n_pitches"] >= min_pitches_per_type][["pitcher_id", "season", "pitch_type"]].to_numpy()
    ))
    rows = []
    for (pitcher_id, season), group in df.groupby(["pitcher_id", "season"]):
        commit_dist = commit_lookup.get((pitcher_id, season))
        if commit_dist is None:
            continue
        commit_y = PLATE_Y + commit_dist
        mid_y = (Y0 + commit_y) / 2

        types = sorted(t for t in group["pitch_type"].unique() if (pitcher_id, season, t) in qualifying_index)
        if len(types) < 2:
            continue
        subs = {t: group[group["pitch_type"] == t].copy() for t in types}
        for t, sub in subs.items():
            sub["mid_x"], sub["mid_z"] = position_at_y(
                sub["release_pos_x"], sub["release_pos_z"], sub["vx0"], sub["vy0"], sub["vz0"],
                sub["ax"], sub["ay"], sub["az"], mid_y,
            )
            sub["commit_x"], sub["commit_z"] = position_at_y(
                sub["release_pos_x"], sub["release_pos_z"], sub["vx0"], sub["vy0"], sub["vz0"],
                sub["ax"], sub["ay"], sub["az"], commit_y,
            )
            subs[t] = sub
        total_pitches = sum(len(subs[t]) for t in types)

        for i in range(len(types)):
            for j in range(i + 1, len(types)):
                a, b = subs[types[i]], subs[types[j]]
                release_d = _pairwise_mean_dist(a, b, "release_pos_x", "release_pos_z")
                mid_d = _pairwise_mean_dist(a, b, "mid_x", "mid_z")
                commit_d = _pairwise_mean_dist(a, b, "commit_x", "commit_z")
                plate_d = _pairwise_mean_dist(a, b, "plate_x", "plate_z")
                usage_a, usage_b = len(a) / total_pitches, len(b) / total_pitches
                rows.append(dict(
                    pitcher_id=pitcher_id, season=season, type_a=types[i], type_b=types[j],
                    n_a=len(a), n_b=len(b),
                    release_distance=release_d, mid_distance=mid_d,
                    commit_distance=commit_d, plate_distance=plate_d,
                    usage_a=usage_a, usage_b=usage_b,
                    pair_weight=float(np.sqrt(usage_a * usage_b)),
                ))
    return pd.DataFrame(rows)


def league_pair_baselines(pairs):
    avg_release = float(np.average(pairs["release_distance"], weights=pairs["pair_weight"]))
    avg_commit = float(np.average(pairs["commit_distance"], weights=pairs["pair_weight"]))
    avg_plate = float(np.average(pairs["plate_distance"], weights=pairs["pair_weight"]))
    return avg_release, avg_commit, avg_plate


def add_pair_features(pairs, avg_release=None, avg_commit=None, avg_plate=None):
    """Adds release_similarity_plus, tunnel_spread_plus (was
    decision_similarity_plus - same ratio logic, now at the pitcher's own
    commit point), late_divergence_plus (was plate_separation_plus,
    unchanged), and shape_break_plus (new - see module docstring). Does
    NOT add a combined score - that's Part D's job, several candidate
    ways of combining these, tested side by side."""
    if avg_release is None or avg_commit is None or avg_plate is None:
        avg_release, avg_commit, avg_plate = league_pair_baselines(pairs)
    pairs = pairs.copy()
    pairs["release_similarity_plus"] = 100 * avg_release / pairs["release_distance"].clip(lower=DISTANCE_FLOOR)
    pairs["tunnel_spread_plus"] = 100 * avg_commit / pairs["commit_distance"].clip(lower=DISTANCE_FLOOR)
    pairs["late_divergence_plus"] = 100 * pairs["plate_distance"] / avg_plate

    # shape_break_plus: actual midpoint separation vs. what a straight-line
    # interpolation between release and the commit point would predict.
    # mid_y is EXACTLY halfway between Y0 (release plane) and commit_y by
    # construction (see pairwise_distance_features), so the linear
    # interpolation is just the arithmetic mean of the two endpoint
    # distances - not 100-scaled yet, a raw signed inch value (Part C.3).
    pairs["expected_mid_distance"] = (pairs["release_distance"] + pairs["commit_distance"]) / 2
    pairs["actual_mid_distance"] = pairs["mid_distance"]
    pairs["shape_break_plus"] = pairs["actual_mid_distance"] - pairs["expected_mid_distance"]
    return pairs
