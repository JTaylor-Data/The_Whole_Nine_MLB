"""A source that changes shape must fail its step and leave what is stored. Made-up answers, tiny databases."""
import sqlite3
from types import SimpleNamespace

import pytest

from config import season_calendar
from data import news_fetcher
from pulls.daily import pull_injuries, pull_players_games, pull_prospect_scouting, pull_team_moves, pull_team_stats


def _answer(json=None, text=""):
    return SimpleNamespace(raise_for_status=lambda: None, json=lambda: json, text=text, content=text.encode())


def _db(tmp_path, *statements):
    path = str(tmp_path / "t.db")
    conn = sqlite3.connect(path)
    for statement in statements:
        conn.execute(statement)
    conn.commit()
    return path, conn


def test_a_park_factor_page_without_data_is_no_park_factor_yet(monkeypatch):
    monkeypatch.setattr(pull_team_stats.requests, "get", lambda *a, **k: _answer(text="<html></html>"))
    assert pull_team_stats._park_factors(2027) == {}


def test_blank_team_stats_do_not_replace_the_seasons_numbers(tmp_path, monkeypatch):
    path, conn = _db(tmp_path, "CREATE TABLE teams (team_id, abbreviation)", "INSERT INTO teams VALUES (1, 'AAA')",
                     "CREATE TABLE games (game_date, season)",
                     "CREATE TABLE team_stats_snapshot (team_id PRIMARY KEY, season, pulled_at, ops, era, bullpen_era, "
                     "fip, ops_30d, era_30d, fip_30d, baserunning_value, war, park_factor)",
                     "INSERT INTO team_stats_snapshot (team_id, season, ops) VALUES (1, 2026, 0.7)")
    monkeypatch.setattr(pull_team_stats, "DB_PATH", path)
    blank = dict(team_id=1, season=2026, ops=None, era=None, bullpen_era=None, ops_30d=None, era_30d=None, war=0.0,
                 pitching={}, pitching_30d={})
    monkeypatch.setattr(pull_team_stats, "fetch_one_team", lambda *a: dict(blank))
    monkeypatch.setattr(pull_team_stats, "_park_factors", lambda season: {})
    monkeypatch.setattr(pull_team_stats, "_baserunning_runs", lambda season: {})
    with pytest.raises(RuntimeError, match="ops"):
        pull_team_stats.run(2026)
    assert conn.execute("SELECT ops FROM team_stats_snapshot").fetchone()[0] == 0.7


@pytest.mark.parametrize("phase, kept", [("SPRING", True), ("REGULAR_SEASON", True), ("WINTER", False)])
def test_an_empty_injured_list_only_clears_in_winter(tmp_path, monkeypatch, phase, kept):
    path, conn = _db(tmp_path, "CREATE TABLE teams (team_id)", "INSERT INTO teams VALUES (1)",
                     "CREATE TABLE il_status (player_id, team_id, il_type, il_label, start_date, injury, min_return_date, pulled_at)",
                     "INSERT INTO il_status (player_id, start_date) VALUES (5, '2027-02-20')")
    monkeypatch.setattr(pull_injuries, "DB_PATH", path)
    monkeypatch.setattr(pull_injuries, "fetch_one_team", lambda *a: [])
    monkeypatch.setenv("FORCE_SEASON_PHASE", phase)
    if kept:
        with pytest.raises(RuntimeError, match="injured list"):
            pull_injuries.run(2027)
    else:
        pull_injuries.run(2027)
    assert conn.execute("SELECT COUNT(*) FROM il_status").fetchone()[0] == int(kept)


def test_people_without_teams_are_not_saved(tmp_path, monkeypatch):
    path, conn = _db(tmp_path, "CREATE TABLE pitches (pitcher_id, batter_id, game_id, game_date)",
                     "CREATE TABLE players (player_id PRIMARY KEY, name, team_id, position, bats, throws, active_flag)",
                     "INSERT INTO players VALUES (1, 'A', 100, 'P', 'R', 'R', 1)")
    monkeypatch.setattr(pull_players_games, "DB_PATH", path)
    person = {"id": 1, "fullName": "A", "active": True, "primaryPosition": {"abbreviation": "P"},
              "batSide": {"code": "R"}, "pitchHand": {"code": "R"}}  # no currentTeam
    monkeypatch.setattr(pull_players_games.requests, "get", lambda *a, **k: _answer({"people": [person]}))
    with pytest.raises(RuntimeError, match="team_id"):
        pull_players_games.run(since_date="2026-09-01")
    assert conn.execute("SELECT team_id FROM players").fetchone()[0] == 100


def test_a_renamed_transactions_key_is_reported(tmp_path, monkeypatch):
    path, _ = _db(tmp_path, "CREATE TABLE teams (team_id)")
    monkeypatch.setattr(pull_team_moves.requests, "get", lambda *a, **k: _answer({"moves": []}))
    with pytest.raises(RuntimeError, match="transactions"):
        pull_team_moves.run(path)


def test_scouting_pages_with_no_grades_anywhere_are_reported(tmp_path, monkeypatch):
    path, _ = _db(tmp_path, "CREATE TABLE prospects (mlb_id)", "INSERT INTO prospects VALUES (1)",
                  "CREATE TABLE prospect_scouting (mlb_id)", "INSERT INTO prospect_scouting VALUES (1)")
    monkeypatch.setattr(pull_prospect_scouting, "DB_PATH", path)
    monkeypatch.setattr(pull_prospect_scouting, "fetch_scouting", lambda mlb_id: None)
    with pytest.raises(RuntimeError, match="grades"):
        pull_prospect_scouting.run()


def test_a_news_feed_without_headlines_is_reported(tmp_path, monkeypatch):
    feed = "<rss><channel><item><name>x</name></item></channel></rss>"
    monkeypatch.setattr(news_fetcher.requests, "get", lambda *a, **k: _answer(text=feed))
    with pytest.raises(RuntimeError, match="headline"):
        news_fetcher.fetch_and_store(str(tmp_path / "n.db"))


def test_a_season_calendar_without_dates_is_reported(monkeypatch):
    import requests
    monkeypatch.setattr(requests, "get", lambda *a, **k: _answer({"seasons": [{}]}))
    with pytest.raises(RuntimeError, match="season dates"):
        season_calendar.refresh(sqlite3.connect(":memory:"))
