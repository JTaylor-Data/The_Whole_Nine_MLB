"""The kept part of a box score has everything the site reads and little else."""
from analytics.boxscore import _slim, batter_daily_stats, pitcher_daily_stats

PLAYER = {"person": {"id": 7, "fullName": "A B", "link": "x"}, "jerseyNumber": "1",
          "stats": {"batting": {"hits": 2, "atBats": 4, "note": "x"}, "pitching": {"inningsPitched": "1.0", "strikeOuts": 1}},
          "seasonStats": {"batting": {"ops": ".900", "avg": ".300"}, "pitching": {"era": "3.00"}}}


def test_slim_keeps_the_stats():
    box = {"officials": ["x"], "teams": {side: {"team": {"id": 1, "name": "T"}, "players": players}
                                         for side, players in (("home", {"ID7": PLAYER}), ("away", {}))}}
    slim = _slim(box)
    assert batter_daily_stats(slim, 7) == batter_daily_stats(box, 7)
    assert pitcher_daily_stats(slim, 7) == pitcher_daily_stats(box, 7)
    assert "officials" not in slim and "note" not in slim["teams"]["home"]["players"]["ID7"]["stats"]["batting"]
