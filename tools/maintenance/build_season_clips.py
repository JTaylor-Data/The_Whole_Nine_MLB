"""Writes the pool of MLB clips the homepage picks from when there are none from last night.

    py tools/maintenance/build_season_clips.py 2026

Run once after the World Series, on the laptop; needs the season's pitches in the database (DB_PATH). It asks MLB for
about 60 days of highlights, one day a second, and keeps only each clip's title, score and address: the season's
biggest games by a hitter and by a pitcher (one per player), its biggest walk-off homers, and one clip from every
League Championship Series and World Series game.
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from api.routers import home  # noqa: E402
from api.routers import winter_leagues as wl  # noqa: E402
from api.db import DB_PATH  # noqa: E402

# Same weights as the Top Performers score
HITTERS = """
    SELECT game_date, game_id, player, MAX(score) AS best FROM (
        SELECT game_date, game_id, batter_id AS player,
               SUM(4 * (events = 'home_run') + 3 * (events IN ('single', 'double', 'triple', 'home_run'))
                   + 2 * (post_bat_score - bat_score)) AS score
        FROM pitches WHERE season = ? AND events IS NOT NULL GROUP BY game_id, batter_id)
    GROUP BY player ORDER BY best DESC LIMIT 25"""
PITCHERS = """
    SELECT game_date, game_id, player, MAX(score) AS best FROM (
        SELECT game_date, game_id, pitcher_id AS player,
               SUM(3 * (events LIKE 'strikeout%') + (events IN ('field_out', 'force_out'))
                   - (events IN ('single', 'double', 'triple', 'home_run')) - 4 * (post_bat_score - bat_score)) AS score
        FROM pitches WHERE season = ? AND events IS NOT NULL GROUP BY game_id, pitcher_id)
    GROUP BY player ORDER BY best DESC LIMIT 20"""
WALKOFFS = """
    SELECT game_date, game_id, batter_id FROM pitches
    WHERE season = ? AND events = 'home_run' AND inning >= 9 AND inning_topbot = 'Bot' AND post_home_score > post_away_score
    ORDER BY delta_home_win_exp DESC LIMIT 12"""


def main(season):
    conn = sqlite3.connect(DB_PATH)
    wanted = [row[:3] for query in (HITTERS, PITCHERS, WALKOFFS) for row in conn.execute(query, (season,))]
    series = wl._get("schedule", sportId=1, season=season, gameType="L,W", fields="dates,date,games,gamePk")
    wanted += [(d["date"], g["gamePk"], None) for d in series["dates"] for g in d["games"]]

    clips, days = {}, {}
    for day, pk, player_id in sorted(wanted, key=lambda w: (w[0], w[1])):
        if day not in days:
            time.sleep(1)
            days[day] = home.day_games(day)
        clip = home.find_clip(days[day].get(pk, {}), player_id, skip=clips)
        if clip:
            clips[clip["embed"]] = {"date": day, **clip}
    out = ROOT / "frontend" / "content" / "season-clips.json"
    rows = ",\n".join(json.dumps(c, ensure_ascii=False) for c in clips.values())
    out.write_text(f'{{"season": {season}, "clips": [\n{rows}\n]}}\n', encoding="utf-8")
    print(f"{len(clips)} clips from {len(wanted)} games -> {out}")


if __name__ == "__main__":
    main(int(sys.argv[1]))
