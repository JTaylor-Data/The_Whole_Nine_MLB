"""
Where a pitch is at any point of its flight. Used by Tunneling+ (analytics/tunneling_features.py and
tunneling_pair_composite.py) and by the 3D viewer (api/routers/tunneling_3d.py).

Statcast fits every pitch to a constant-acceleration path: a velocity (vx0, vy0, vz0) and an acceleration
(ax, ay, az), with the velocity measured 50 feet from home plate. The release position is measured closer to
54.5 feet, so the path is not started there: its position at 50 feet is solved back from where the pitch
crossed the plate (position_at_y0). From there the ball's sideways and vertical position follows at any
distance from the plate.

Distances between pitches are averaged over every pair of individual pitches, not measured between the two
pitch types' average positions: averages hide how much each pitch type varies from throw to throw.

This file used to hold the first Tunneling+ (v1). Its saved results, models/tunneling_v1_pitchers_<season>.json,
still feed the 3D viewer's pair table; the code that made them is in the git history.
"""
import numpy as np

# Where Statcast's vx0/vy0/vz0 are measured (feet from home plate), and the front of the plate.
Y0 = 50.0
PLATE_Y = 17 / 12

# How far from home plate a hitter has effectively committed to a swing
# decision, IN FEET (a flight-path location, not a movement magnitude). Public pitch-tunneling research (Driveline's
# original public work on tunnel points, among others) generally cites a
# range of roughly 20-24 feet from the plate for when a hitter's "point of
# no return" is, depending on pitch velocity. 23.5 ft is a single fixed
# value inside that range - deliberately simple (one number for every
# pitch, not a velocity-adjusted one) for a v1. A velocity-adjusted
# decision point (faster pitches -> decision point slightly further from
# the plate, since less flight time remains) is a documented, real
# limitation this version does not account for.
DECISION_POINT_Y = 23.5


def position_at_y(start_x, start_z, vx0, vy0, vz0, ax, ay, az, target_y):
    """
    Where a pitch actually was (x, z) when it crossed a given y-plane
    (distance from home plate), computed from Statcast's constant-
    acceleration trajectory fit - the same quadratic solve metrics.py's
    compute_vaa uses for z only, generalized to x too and to an arbitrary
    target_y instead of only the plate. start_x/start_z are the position at Y0, not at release
    (see position_at_y0). Returns feet (Statcast's native
    unit) - conversion to inches happens in _pairwise_mean_dist(), not
    here. NaN in, NaN out.
    """
    start_x, start_z, vx0, vy0, vz0, ax, ay, az = (
        np.asarray(v, dtype=float) for v in (start_x, start_z, vx0, vy0, vz0, ax, ay, az)
    )
    with np.errstate(invalid="ignore"):
        vy_f = -np.sqrt(vy0**2 - 2 * ay * (Y0 - target_y))
        t = (vy_f - vy0) / ay
        x = start_x + vx0 * t + 0.5 * ax * t**2
        z = start_z + vz0 * t + 0.5 * az * t**2
    return x, z


def position_at_y0(plate_x, plate_z, vx0, vy0, vz0, ax, ay, az):
    """Where a pitch was (x, z) at Y0, solved back from where it crossed the plate."""
    dx, dz = position_at_y(0.0, 0.0, vx0, vy0, vz0, ax, ay, az, PLATE_Y)
    return np.asarray(plate_x, dtype=float) - dx, np.asarray(plate_z, dtype=float) - dz


def _pairwise_mean_dist(a_df, b_df, colx, colz):
    """Full pairwise mean straight-line distance (inches) between every
    individual pitch in a_df and every individual pitch in b_df, at the
    given (colx, colz) point in the trajectory - NOT a distance between
    centroids (see module docstring). Vectorized via broadcasting; cheap
    even at full-season pitch counts (~1M pairwise combos in ~0.03s for a
    high-volume pitcher, ~15s for the whole league)."""
    ax = a_df[colx].to_numpy(dtype=float)[:, None] * 12
    az = a_df[colz].to_numpy(dtype=float)[:, None] * 12
    bx = b_df[colx].to_numpy(dtype=float)[None, :] * 12
    bz = b_df[colz].to_numpy(dtype=float)[None, :] * 12
    return float(np.hypot(ax - bx, az - bz).mean())
