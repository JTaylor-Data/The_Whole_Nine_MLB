"""The playoff pages: series scores follow the teams, and each season has its own number of wild cards."""
import sqlite3

import pandas as pd
import pytest

from analytics import playoffs


def _series(desc, winner, loser, wins, losses, length):
    games = [(winner, loser)] * wins + [(loser, winner)] * losses
    return [{"series_desc": desc, "games_in_series": length, "home_id": w, "home_name": str(w), "home_score": 5,
             "away_id": l, "away_name": str(l), "away_score": 1} for w, l in games]


def test_series_score_stays_with_its_team_when_the_bracket_moves_the_teams(monkeypatch):
    games = []
    for lg, base in (("AL", 10), ("NL", 20)):  # base+1 and +2 have byes, +3 and +4 win the wild card round
        games += _series(f"{lg} Wild Card Series", base + 3, base + 6, 2, 1, 3) + _series(f"{lg} Wild Card Series", base + 4, base + 5, 2, 0, 3)
        games += _series(f"{lg} Division Series", base + 3, base + 1, 3, 2, 5) + _series(f"{lg} Division Series", base + 2, base + 4, 3, 1, 5)
        games += _series(f"{lg} Championship Series", base + 2, base + 3, 4, 2, 7)
    games += _series("World Series", 22, 12, 4, 3, 7)
    monkeypatch.setattr(playoffs, "_fetch_postseason_games", lambda season: games)
    standings = pd.DataFrame({"team_id": range(10, 27), "wins": range(100, 83, -1)})
    bracket = playoffs.unified_bracket(None, standings, 2025)
    matchups = [bracket["world_series"]] + [m for lg in ("al", "nl") for r in ("wildcard", "division", "championship") for m in bracket[lg][r]]
    assert len(matchups) == 11
    for m in matchups:
        a, b = map(int, m["record"].split("-"))
        assert m["winner_team_id"] == (m["team_a"] if a > b else m["team_b"])["team_id"]
        assert "wins" not in m


@pytest.mark.parametrize("season, spots", [(2019, 2), (2020, 5), (2021, 2), (2022, 3), (2027, 3)])
def test_wild_card_spots_by_season(season, spots):
    conn = sqlite3.connect(":memory:")
    conn.executescript("CREATE TABLE games (season, home_team, away_team, final_score); CREATE TABLE teams (team_id INTEGER, league, division);")
    df = pd.DataFrame([{"team_id": d * 5 + i, "name": "", "abbreviation": "", "league": "AL", "division": str(d), "wins": 100 - i * 9 - d,
                        "losses": 62 + i * 9 + d, "win_pct": (100 - i * 9 - d) / 162, "run_diff": 0} for d in range(3) for i in range(5)])
    race = playoffs.wildcard_race(conn, season, df, "AL")
    assert sum(t["in_wc_spot"] for t in race) == spots
    assert [t["games_back"] is None for t in race].count(True) == spots
