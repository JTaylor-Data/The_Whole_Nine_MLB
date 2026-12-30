"""Tunneling+ flight paths: they cross the plate where the pitch was measured to."""
import numpy as np
import pandas as pd
import pytest

from analytics.tunneling_features import add_pair_features, pairwise_distance_features
from analytics.tunneling_model import PLATE_Y, Y0, position_at_y, position_at_y0

RELEASE_Y = 54.5
# Release position (ft), velocity at 50 ft (ft/s), acceleration (ft/s^2): a fastball and a curveball
FASTBALL = dict(release=(-2.0, 6.0), v=(6.0, -138.0, -5.0), a=(-12.0, 30.0, -16.0))
CURVEBALL = dict(release=(-1.8, 6.2), v=(2.0, -115.0, 1.0), a=(6.0, 22.0, -42.0))


def _measured(pitch):
    """What Statcast would report for a pitch released at RELEASE_Y: the velocity at Y0 and the plate crossing."""
    (rx, rz), (vx, vy, vz), (ax, ay, az) = pitch["release"], pitch["v"], pitch["a"]
    # time from Y0 (t = 0) to release (negative) and to the plate
    t_release, t_plate = ((-np.sqrt(vy ** 2 - 2 * ay * (Y0 - y)) - vy) / ay for y in (RELEASE_Y, PLATE_Y))
    x0 = rx - (vx * t_release + 0.5 * ax * t_release ** 2)
    z0 = rz - (vz * t_release + 0.5 * az * t_release ** 2)
    plate_x = x0 + vx * t_plate + 0.5 * ax * t_plate ** 2
    plate_z = z0 + vz * t_plate + 0.5 * az * t_plate ** 2
    return dict(release_pos_x=rx, release_pos_z=rz, vx0=vx, vy0=vy, vz0=vz, ax=ax, ay=ay, az=az,
                plate_x=plate_x, plate_z=plate_z)


@pytest.mark.parametrize("pitch", [FASTBALL, CURVEBALL])
def test_path_crosses_the_measured_plate_point_and_release_point(pitch):
    p = _measured(pitch)
    path = [p[k] for k in ("vx0", "vy0", "vz0", "ax", "ay", "az")]
    x0, z0 = position_at_y0(p["plate_x"], p["plate_z"], *path)
    assert position_at_y(x0, z0, *path, PLATE_Y) == pytest.approx((p["plate_x"], p["plate_z"]))
    assert position_at_y(x0, z0, *path, RELEASE_Y) == pytest.approx((p["release_pos_x"], p["release_pos_z"]))


def test_pair_distances_start_at_50_ft_and_release_stays_at_release():
    a, b = _measured(FASTBALL), _measured(CURVEBALL)
    df = pd.DataFrame([dict(pitcher_id=1, season=2026, pitch_type=t, **p) for t, p in (("FF", a), ("CU", b))])
    centroids = pd.DataFrame(dict(pitcher_id=1, season=2026, pitch_type=["FF", "CU"], n_pitches=1))
    commit = pd.DataFrame(dict(pitcher_id=[1], season=[2026], commit_point_distance=[20.0]))
    pairs = add_pair_features(pairwise_distance_features(df, centroids, commit, min_pitches_per_type=1))
    row = pairs.iloc[0]
    release = 12 * np.hypot(a["release_pos_x"] - b["release_pos_x"], a["release_pos_z"] - b["release_pos_z"])
    assert row["release_distance"] == pytest.approx(release)
    assert row["plate_distance"] == pytest.approx(12 * np.hypot(a["plate_x"] - b["plate_x"], a["plate_z"] - b["plate_z"]))
    starts = [position_at_y0(p["plate_x"], p["plate_z"], p["vx0"], p["vy0"], p["vz0"], p["ax"], p["ay"], p["az"])
              for p in (a, b)]
    start = 12 * np.hypot(starts[0][0] - starts[1][0], starts[0][1] - starts[1][1])
    assert row["shape_break_plus"] == pytest.approx(row["mid_distance"] - (start + row["commit_distance"]) / 2)
