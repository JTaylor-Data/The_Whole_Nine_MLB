"""Rehearses the switch to the next season on a small copy of the database, before it happens.

    python tools/maintenance/rehearse_season.py build <folder>
    python tools/maintenance/rehearse_season.py serve <folder> 2027-03-25

`build` reads DB_PATH (never writes it) and saves <folder>/rehearsal.db: every table in full, the pitches of
some weeks of last season and this one, and a made-up next season: this season's schedule moved to the next
Opening Day, with this season's first two weeks of pitches.

`serve` starts the site as it would be on that day: a copy of the database with only what had happened by
then (and this season's score files), the clock set to 10 AM Toronto, and every outside request answered with nothing. It needs freezegun
(pip install freezegun; not part of the site).
"""
import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from config import season_calendar

GAME_ID_SHIFT = 10_000_000  # keeps the made-up games apart from real ones
OPENING_WEEKS = 14  # days of pitches in the made-up season
_NO_TEAM = {"team": {"id": 0}, "players": {}}
# What an outside request gets, by the first part that matches its path. A game feed is a finished game
# with an empty box score, so the leaderboards work.
EMPTY_ANSWERS = (
    ("/feed/live", {"gameData": {"status": {"abstractGameState": "Final"}},
                    "liveData": {"boxscore": {"teams": {"home": _NO_TEAM, "away": _NO_TEAM}}}}),
    ("schedule", {"dates": [], "totalGames": 0}),
    ("standings", {"records": []}),
    ("transactions", {"transactions": []}),
    ("roster", {"roster": []}),
    ("/stats", {"stats": [{"splits": []}]}),
    ("people", {"people": []}),
)


def build(source: Path, folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / "rehearsal.db"
    out.unlink(missing_ok=True)
    conn = sqlite3.connect(out.resolve().as_uri(), uri=True)
    conn.execute("ATTACH DATABASE ? AS src", (source.resolve().as_uri() + "?mode=ro",))
    year = conn.execute("SELECT MAX(season) FROM src.pitches").fetchone()[0]
    schema = conn.execute("SELECT type, name, sql FROM src.sqlite_master WHERE sql IS NOT NULL").fetchall()
    tables = [name for kind, name, _ in schema if kind == "table" and not name.startswith("sqlite_")]
    for kind, name, sql in schema:
        if name in tables:
            conn.execute(sql)
    for name in tables:
        if name != "pitches":
            conn.execute(f'INSERT INTO main."{name}" SELECT * FROM src."{name}"')

    def days(season, first, count):
        start = date.fromisoformat(conn.execute(
            f"SELECT {first}(game_date) FROM src.games WHERE season = ?", (season,)).fetchone()[0])
        step = 1 if first == "MIN" else -1
        return sorted((start + timedelta(days=step * i)).isoformat() for i in range(count))

    # Opening weeks and the last weeks of this season, a week of each from last season.
    for span in (days(year, "MIN", OPENING_WEEKS), days(year, "MAX", 20),
                 days(year - 1, "MIN", 16)[-7:], days(year - 1, "MAX", 7)):
        conn.execute("INSERT OR IGNORE INTO main.pitches SELECT * FROM src.pitches "
                     "WHERE game_date BETWEEN ? AND ?", (span[0], span[-1]))

    first = conn.execute("SELECT MIN(game_date) FROM src.games WHERE season = ?", (year,)).fetchone()[0]
    shift = (season_calendar.calendar(year + 1)["opening_day"] - date.fromisoformat(first)).days
    moved = {"game_date": f"date(game_date, '+{shift} days')", "season": str(year + 1),
             "game_id": f"game_id + {GAME_ID_SHIFT}", "pitch_id": "NULL"}
    opening_end = (date.fromisoformat(first) + timedelta(days=OPENING_WEEKS - 1)).isoformat()
    for table, where in (("games", "season = ?"), ("pitches", "game_date <= ? AND season = " + str(year))):
        columns = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
        values = ", ".join(moved.get(c, c) for c in columns)
        conn.execute(f"INSERT INTO {table} ({', '.join(columns)}) SELECT {values} FROM {table} WHERE {where}",
                     (year,) if table == "games" else (opening_end,))
    for kind, name, sql in schema:
        if kind == "index":
            conn.execute(sql)
    conn.commit()
    conn.close()
    print(f"{out}: {out.stat().st_size / 1e6:.0f} MB, made-up season {year + 1}")


def _copy_rows(conn, table, season):
    """This season's rows of a table the nightly pull fills, again as the next season's."""
    columns = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    values = ", ".join(str(season) if c == "season" else c for c in columns)
    conn.execute(f"INSERT OR REPLACE INTO {table} ({', '.join(columns)}) "
                 f"SELECT {values} FROM {table} WHERE season = ?", (season - 1,))


def as_of(folder: Path, day: date) -> Path:
    """A copy of rehearsal.db as it would be that morning."""
    from analytics.qualified_players import refresh_season

    out = folder / day.isoformat() / "mlb_data.db"
    shutil.rmtree(out.parent, ignore_errors=True)
    out.parent.mkdir(parents=True)
    shutil.copy(folder / "rehearsal.db", out)
    conn = sqlite3.connect(out)
    year = conn.execute("SELECT MAX(season) FROM pitches").fetchone()[0]
    today, ahead = day.isoformat(), (day + timedelta(days=14)).isoformat()
    # The made-up games as schedule rows, kept for the next two weeks like the nightly pull does.
    conn.execute("""
        INSERT OR REPLACE INTO schedule_games (game_pk, game_date, home_team_id, away_team_id, game_status,
                                               home_team_name, away_team_name)
        SELECT g.game_id, g.game_date, CAST(g.home_team AS INTEGER), CAST(g.away_team AS INTEGER), 'Scheduled',
               h.name, a.name
        FROM games g JOIN teams h ON h.team_id = g.home_team JOIN teams a ON a.team_id = g.away_team
        WHERE g.season = ? AND g.game_date BETWEEN ? AND ?""", (year, today, ahead))
    conn.execute("""
        INSERT OR REPLACE INTO remaining_schedule (game_id, season, game_date, home_team_id, away_team_id)
        SELECT game_id, season, game_date, home_team, away_team FROM games WHERE season = ? AND game_date >= ?""",
                 (year, today))
    conn.execute("DELETE FROM games WHERE season = ? AND game_date >= ?", (year, today))
    conn.execute("DELETE FROM pitches WHERE season = ? AND game_date >= ?", (year, today))
    started = conn.execute("SELECT 1 FROM pitches WHERE season = ? LIMIT 1", (year,)).fetchone()
    if started:  # what the pull would have filled by then
        for table in ("player_advanced_stats", "prospects"):
            _copy_rows(conn, table, year)
        conn.execute("UPDATE team_stats_snapshot SET season = ?", (year,))
        refresh_season(conn, year)
    conn.commit()
    conn.close()
    if started:  # and the score files the pull writes, in <folder>/<day>/parquets
        for script, args in (("maintenance/rescore_models.py", ["--season", str(year)]),
                             ("precompute_tunneling_pairs.py", [str(year)])):
            subprocess.run([sys.executable, str(ROOT / "tools" / script), *args], check=True,
                           env={**os.environ, "DB_PATH": str(out), "PYTHONIOENCODING": "utf-8"})
    return out


def serve(folder: Path, day: date, port: int):
    database = as_of(folder, day)
    os.environ["DB_PATH"] = str(database)
    os.environ["SKIP_WARMUP"] = "1"
    os.chdir(ROOT)

    import requests
    import uvicorn
    from fastapi.responses import Response
    from freezegun import freeze_time

    def nothing(self, method, url, **kwargs):
        """MLB and Savant have no data for a day that has not happened."""
        response = requests.Response()
        response.status_code, response.url = 200, url
        path = url.split(".com", 1)[-1]  # the host, statsapi, would match "stats"
        answer = next((value for part, value in EMPTY_ANSWERS if part in path), {})
        response._content = json.dumps(answer).encode()
        return response

    requests.sessions.Session.request = nothing
    import pandas, pyarrow  # noqa: E401,F401  (imported before the clock changes)
    from api import main
    from analytics import percentile_cache

    # The percentile pools built here would replace the project's own files.
    pools = database.parent / "percentile_pools"
    shutil.copytree(ROOT / "parquets" / "percentile_pools", pools)
    percentile_cache._POOLS_DIR = pools
    main.app.openapi()  # builds every route now: pydantic cannot build a schema from freezegun's date type

    freeze_time(f"{day.isoformat()} 14:00:00", tick=True, real_asyncio=True).start()

    @main.app.middleware("http")
    async def browser_clock(request, call_next):
        if request.url.path == "/js/api.js":  # the page's own idea of today
            source = (main.frontend_dir / "js" / "api.js").read_text(encoding="utf-8")
            return Response(f'{source}\ntodayStr = () => "{day.isoformat()}";\n', media_type="text/javascript",
                            headers={"Cache-Control": "no-store"})
        return await call_next(request)

    uvicorn.run(main.app, port=port, log_level="info")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["build", "serve"])
    parser.add_argument("folder", type=Path)
    parser.add_argument("day", nargs="?", type=date.fromisoformat)
    parser.add_argument("--port", type=int, default=8010)
    args = parser.parse_args()
    if args.command == "build":
        build(Path(os.environ.get("DB_PATH", ROOT / "mlb_data.db")), args.folder)
    else:
        serve(args.folder, args.day, args.port)
