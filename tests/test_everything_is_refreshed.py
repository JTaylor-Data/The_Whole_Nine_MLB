"""Every stored table and season stat must be written by the daily refresh, or be listed here with the
reason it is not. A new table or column that nobody schedules fails this test instead of going stale."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

NOT_REFRESHED = {
    "teams": "the 30 teams, changed only by a realignment",
    "pitcher_bio": "not read by the site",
    "pitcher_model_scores": "fallback for past seasons on the Career page",
}
UNUSED_COLUMNS = {"war", "fwar_batting", "fwar_pitching"}  # empty leftovers


def _daily_sources():
    """Text of every module the refresh runs: what api/pull.py names, plus the modules behind them."""
    pull = (ROOT / "api" / "pull.py").read_text(encoding="utf-8")
    daily = [p for p in (ROOT / "pulls" / "daily").glob("*.py") if p.stem in pull]
    return {p.name: p.read_text(encoding="utf-8") for p in
            daily + [ROOT / "data" / "mlb_stats_api.py", ROOT / "data" / "news_fetcher.py",
                     ROOT / "analytics" / "qualified_players.py"]}


def test_every_daily_script_is_in_the_refresh():
    scripts = {p.name for p in (ROOT / "pulls" / "daily").glob("*.py")} - {"__init__.py"}
    assert scripts <= set(_daily_sources())


def test_every_table_is_written_by_the_refresh():
    schema = (ROOT / "schema.sql").read_text(encoding="utf-8")
    tables = set(re.findall(r"CREATE TABLE (?:IF NOT EXISTS )?(\w+)", schema))
    code = "\n".join(_daily_sources().values())
    written = set(re.findall(r"INTO\s+(\w+)", code))
    assert tables - written - set(NOT_REFRESHED) == set()


def test_every_game_column_is_written_by_the_refresh():
    schema = (ROOT / "schema.sql").read_text(encoding="utf-8")
    body = schema.split("CREATE TABLE IF NOT EXISTS games (")[1].split(");")[0]
    columns = set(re.findall(r"^\s+(\w+)\s+(?:INTEGER|TEXT)", body, re.M))
    pull = _daily_sources()["pull_players_games.py"]
    assert "game_number" in columns and {c for c in columns if f":{c}" not in pull} == set()


def test_every_season_stat_is_written_by_the_refresh():
    schema = (ROOT / "schema.sql").read_text(encoding="utf-8")
    body = schema.split("CREATE TABLE IF NOT EXISTS player_advanced_stats (")[1].split("PRIMARY KEY")[0]
    columns = set(re.findall(r"^\s+(\w+)\s+(?:REAL|TEXT)", body, re.M))
    pull = _daily_sources()["pull_season_stats.py"]
    assert columns and {c for c in columns - UNUSED_COLUMNS if f'"{c}"' not in pull} == set()
