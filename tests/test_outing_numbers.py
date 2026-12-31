"""The Outing page's per-pitch numbers, on a tiny database of its own."""
import sqlite3

import pytest

from api.routers import outings

PITCHER = 1
COLUMNS = ("season, game_id, pitcher_id, pitch_type, release_speed, release_spin_rate, pfx_x, pfx_z, release_extension, "
           "description, events, zone, balls, strikes, stand, p_throws, launch_speed, bb_type, at_bat_number, "
           "pitch_number, inning, inning_topbot, outs_when_up, post_home_score, post_away_score")


def _outing(monkeypatch, throws):
    """One fastball in this game and one in an earlier one, plus a pitch with no type in this game."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        f"CREATE TABLE pitches ({COLUMNS});"
        "CREATE TABLE players (player_id, name);"
        "CREATE TABLE games (game_id, game_date, home_team, away_team);"
        "CREATE TABLE teams (team_id, abbreviation);")
    side = -1 if throws == "R" else 1  # raw pfx_x of arm-side movement
    pitch = lambda game, pitch_type, number, hb_feet, ivb_feet: (
        2026, game, PITCHER, pitch_type, 95.0, 2300, side * hb_feet, ivb_feet, 6.5, "ball", None, 11,
        0, 0, "R", throws, None, None, number, 1, 1, "Top", 0, 0, 0)
    conn.executemany(f"INSERT INTO pitches VALUES ({','.join('?' * 25)})", [
        pitch(10, "FF", 1, 0.74, 1.44), pitch(10, None, 2, 0.0, 0.0), pitch(9, "FF", 1, 0.46, 1.16)])

    def no_boxscore(game_id):
        raise OSError("offline")

    monkeypatch.setattr(outings, "fetch_boxscore", no_boxscore)
    monkeypatch.setattr(outings, "outs_on_field", lambda conn, df: df["outs_when_up"])
    monkeypatch.setattr(outings, "team_in_game", lambda *args: None)
    monkeypatch.setattr(outings, "_stuff_plus_table", lambda conn, season: None)
    return outings.get_pitcher_outing(PITCHER, 10, 2026, conn)["pitch_types"]


@pytest.mark.parametrize("throws", ["R", "L"])
def test_movement_is_in_inches_with_a_leftys_arm_side_negative(monkeypatch, throws):
    fastball, = _outing(monkeypatch, throws)
    side = 1 if throws == "R" else -1
    # Game 0.74 ft against a season average of 0.60 ft: 1.7 inches (rounding in feet first gave 1.2).
    assert (fastball["avg_hb"], fastball["hb_delta"]) == (8.9 * side, 1.7 * side)
    assert (fastball["avg_ivb"], fastball["ivb_delta"]) == (17.3, 1.7)


def test_usage_leaves_out_pitches_without_a_type(monkeypatch):
    fastball, = _outing(monkeypatch, "R")
    assert fastball["usage_pct"] == fastball["yr_usage_pct"] == 100
