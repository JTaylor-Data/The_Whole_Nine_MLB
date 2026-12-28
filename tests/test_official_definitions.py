"""Counts and rates that must follow MLB's and Savant's definitions, not a shortcut in the stored data."""
import sqlite3

import pandas as pd
import pytest

from analytics.splits import _pa_outcome_metrics, woba_weights
from api.routers import standings, trends


def test_woba_counts_plate_appearances_statcast_left_unflagged():
    # Statcast's woba_denom is blank on the second out; an intentional walk and a bunt are never in wOBA.
    pa = pd.DataFrame({"events": ["single", "field_out", "field_out", "intent_walk", "sac_bunt"],
                       "woba_denom": [1, 1, None, None, 0], "estimated_woba_using_speedangle": [.5, .1, None, None, None]})
    result = _pa_outcome_metrics(pa, 2026)
    assert result["wOBA"] == pytest.approx(woba_weights(2026)["single"] / 3)
    assert result["xwOBA"] == pytest.approx(.3)  # only where there is an expected value


def test_automatic_balls_are_not_pitches_and_hard_hit_is_of_all_batted_balls():
    conn = sqlite3.connect(":memory:")
    columns = ("season game_id game_date batter_id pitcher_id pitch_type description events zone bb_type launch_speed "
               "launch_angle at_bat_number pitch_number estimated_woba_using_speedangle release_speed release_spin_rate "
               "pfx_x pfx_z release_extension stand p_throws").split()
    conn.execute(f"CREATE TABLE pitches ({', '.join(columns)})")
    conn.execute("CREATE TABLE games (game_id, game_number)")
    rows = [dict(description="automatic_ball"),
            dict(description="hit_into_play", events="single", bb_type="line_drive", launch_speed=100, launch_angle=12, zone=5),
            dict(description="hit_into_play", events="field_out", bb_type="popup", zone=5)]  # no measured speed
    for i, row in enumerate(rows):
        row = dict(season=2026, game_id=1, game_date="2026-05-01", batter_id=7, pitcher_id=8, pitch_type="FF", stand="R",
                   p_throws="R", at_bat_number=i, pitch_number=1) | row
        conn.execute(f"INSERT INTO pitches ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
    game = trends._batter_rows(conn, 7, [2026])[0]
    assert (game["n_pitches"], game["hard_hit_pct"], game["weights"]["bip"]) == (2, 50.0, 2)


def test_teams_with_the_same_record_are_ordered_by_their_games_against_each_other():
    conn = sqlite3.connect(":memory:")
    conn.executescript("CREATE TABLE games (season, game_date, home_team, away_team, final_score, game_number);"
                       "CREATE TABLE teams (team_id INTEGER, name, abbreviation, league, division);"
                       "INSERT INTO teams VALUES (1, 'A', 'A', 'NL', 'East'), (2, 'B', 'B', 'NL', 'East'), (9, 'X', 'X', 'AL', 'East');")
    # Both 2-2; A has the better run difference, B won their only game.
    conn.executemany("INSERT INTO games VALUES (2022, '2022-05-01', ?, ?, ?, 1)",
                     [("1", "2", "1-2"), ("1", "9", "20-0"), ("1", "9", "20-0"), ("1", "9", "0-1"),
                      ("2", "9", "1-0"), ("2", "9", "0-9"), ("2", "9", "0-9")])
    result = standings.get_standings("NL", 2022, conn)
    assert [t["abbreviation"] for t in result["divisions"][0]["teams"]] == ["B", "A"]
    assert result["best_team_id"] == 2
