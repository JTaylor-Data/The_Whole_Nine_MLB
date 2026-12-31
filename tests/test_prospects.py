"""Prospect stats: one row per season and level from the Stats API, and minor league totals rounded as MLB rounds them."""
import json
import sqlite3

from api.routers import prospects
from pulls.daily.pull_prospects import fetch_splits, played_line, season_line


class _Session:
    def __init__(self, splits):
        self.splits = splits

    def get(self, *_args, **_kwargs):
        if self.splits is None:
            raise OSError("no connection")
        return self

    def raise_for_status(self):
        pass

    def json(self):
        return {"stats": [{"splits": self.splits}]}


def _split(level, games, teams=None):
    split = {"season": "2026", "sport": {"abbreviation": level}, "stat": {"gamesPlayed": games}}
    return {**split, "numTeams": teams} if teams else split


def test_a_level_split_between_teams_keeps_the_combined_row_and_season_sums_are_skipped():
    splits = [_split("Minors", 90), _split("AA", 60, teams=2), _split("AA", 40), _split("AA", 20), _split("AAA", 30)]
    seasons = fetch_splits(_Session(splits), 1, is_pitcher=False)
    assert {key: stat["gamesPlayed"] for key, stat in seasons.items()} == {(2026, "AA"): 60, (2026, "AAA"): 30}


def test_a_failed_request_is_not_an_empty_career():
    assert fetch_splits(_Session(None), 1, is_pitcher=False) is None
    assert fetch_splits(_Session([]), 1, is_pitcher=False) == {}


def test_list_line_without_an_era_yet():
    stat = {"gamesPlayed": 1, "battersFaced": 4, "strikeOuts": 0, "baseOnBalls": 3, "era": "-.--"}
    assert season_line(stat, is_pitcher=True) == (1, 0.0, 75.0, None, None)
    assert season_line(None, is_pitcher=True) == (None,) * 5


def _stats(*rows):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE prospect_stats (mlb_id, season, level, line_json)")
    conn.executemany("INSERT INTO prospect_stats VALUES (1, ?, ?, ?)", [(s, lv, json.dumps(line)) for s, lv, line in rows])
    return prospects._stats.__wrapped__(conn, 1)


def test_pitching_total_leaves_out_the_majors_and_adds_thirds_of_innings():
    line = {"g": 1, "h": 5, "bb": 4, "er": 2, "outs": 16, "ip": "5.1", "era": "3.38", "whip": "1.69"}
    result = _stats((2025, "A", line), (2026, "MLB", line), (2026, "AA", line))
    assert [(r["season"], r["level"]) for r in result["rows"]] == [(2026, "MLB"), (2026, "AA"), (2025, "A")]
    total = result["minors_total"]
    assert (total["g"], total["ip"], total["era"], total["whip"]) == (2, "10.2", "3.38", "1.69")


def test_batting_total_rounds_halves_up_and_adds_the_rounded_parts_of_ops():
    line = {"ab": 40, "h": 5, "bb": 0, "hbp": 0, "sf": 0, "tb": 5, "avg": ".125", "ops": ".250"}
    total = _stats((2025, "A", line), (2026, "A", {**line, "h": 6, "tb": 6}))["minors_total"]
    assert (total["avg"], total["ops"]) == (".138", ".276")   # 11 / 80 = .1375 for each part


def test_one_minor_league_row_needs_no_total():
    assert _stats((2026, "AA", {"g": 1, "outs": 3}))["minors_total"] is None


def test_the_list_shows_the_highest_level_played_that_season():
    seasons = {(2026, "A+"): {"gamesPlayed": 40}, (2026, "AA"): {"gamesPlayed": 70}, (2025, "AAA"): {"gamesPlayed": 9}}
    assert played_line(seasons, 2026) == {"gamesPlayed": 70}
    assert played_line(seasons, 2027) is None
