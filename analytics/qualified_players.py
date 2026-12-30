"""
analytics/qualified_players.py — Build the `qualified_players` table.

One row per (player_id, role) that qualifies for /api/players/all: a pitcher
with >=3 career games pitched (position P/TWP), or any batter who has a
batted-ball season on record and isn't already counted as a qualifying
pitcher. This is the exact same logic _all_players in api/routers/players.py
used to run live, as a full GROUP BY scan over `pitches`, on every cache
miss - moved here so it runs once (via tools/rebuild_qualified_players.py,
or lazily on first use) instead of on every boot/TTL expiry.
"""
import sqlite3


def rebuild_qualified_players(conn: sqlite3.Connection) -> None:
    """Rebuilds the list of players the search box offers: pitchers with 3+ games, and everyone else who has batted.
    Reads the whole pitches table, so it is a tool to run by hand or on an empty database, not per request."""
    conn.execute("DELETE FROM qualified_players")
    conn.execute("""
        INSERT INTO qualified_players (player_id, role, latest_season)
        SELECT pl.player_id, 'pitcher', p.latest_season
        FROM players pl
        JOIN (
            SELECT pitcher_id, MAX(season) AS latest_season
            FROM pitches
            GROUP BY pitcher_id
            HAVING COUNT(DISTINCT game_id) >= 3
        ) p ON pl.player_id = p.pitcher_id
        WHERE pl.position IN ('P', 'TWP')
    """)
    conn.execute("""
        INSERT OR IGNORE INTO qualified_players (player_id, role, latest_season)
        SELECT pl.player_id, 'batter', b.latest_season
        FROM players pl
        JOIN (SELECT batter_id, MAX(season) AS latest_season FROM pitches GROUP BY batter_id) b
          ON pl.player_id = b.batter_id
        WHERE pl.player_id NOT IN (SELECT player_id FROM qualified_players WHERE role = 'pitcher')
    """)
    conn.commit()


def refresh_season(conn: sqlite3.Connection, season: int) -> None:
    """The same rules for one season's players only, cheap enough for the daily refresh (the full
    rebuild scans every pitch since 2015). Adds call-ups and moves returning players to `season`."""
    conn.execute("""
        INSERT INTO qualified_players (player_id, role, latest_season)
        SELECT p.pitcher_id, 'pitcher', MAX(p.season)
        FROM pitches p JOIN players pl ON pl.player_id = p.pitcher_id AND pl.position IN ('P', 'TWP')
        WHERE p.pitcher_id IN (SELECT DISTINCT pitcher_id FROM pitches WHERE season = :season)
          AND p.pitcher_id NOT IN (SELECT player_id FROM qualified_players
                                   WHERE role = 'pitcher' AND latest_season >= :season)
        GROUP BY p.pitcher_id HAVING COUNT(DISTINCT p.game_id) >= 3
        ON CONFLICT(player_id, role) DO UPDATE SET latest_season = excluded.latest_season
    """, {"season": season})
    conn.execute("DELETE FROM qualified_players WHERE role = 'batter' AND player_id IN "
                 "(SELECT player_id FROM qualified_players WHERE role = 'pitcher')")
    conn.execute("""
        INSERT INTO qualified_players (player_id, role, latest_season)
        SELECT b.batter_id, 'batter', :season
        FROM (SELECT DISTINCT batter_id FROM pitches WHERE season = :season) b
        JOIN players pl ON pl.player_id = b.batter_id
        WHERE b.batter_id NOT IN (SELECT player_id FROM qualified_players WHERE role = 'pitcher')
        ON CONFLICT(player_id, role) DO UPDATE SET latest_season = excluded.latest_season
    """, {"season": season})
    conn.commit()
