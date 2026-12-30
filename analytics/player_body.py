"""Height and weight for the player card, and those plus the debut year for the search results, from
player_body (filled by pulls/daily/pull_player_body.py).

Returns nothing for a player (or a whole database) that hasn't been pulled yet, so the page just
leaves them out.
"""
import sqlite3

import pandas as pd


def body_for(conn, player_id):
    """{"height": "6'7\"", "weight": 282} for one player; either key may be missing."""
    try:
        row = conn.execute("SELECT height_in, weight_lb FROM player_body WHERE player_id = ?", (player_id,)).fetchone()
    except sqlite3.OperationalError:  # table not created yet
        return {}
    if row is None:
        return {}
    height_in, weight_lb = row
    out = {}
    if height_in:
        out["height"] = f"{height_in // 12}'{height_in % 12}\""
    if weight_lb:
        out["weight"] = weight_lb
    return out


def all_bodies(conn):
    """One row per player: player_id, height_in, weight_lb, debut_year. A column not stored yet is empty."""
    try:
        df = pd.read_sql("SELECT * FROM player_body", conn)
    except pd.errors.DatabaseError:  # table not created yet
        df = pd.DataFrame()
    return df.reindex(columns=["player_id", "height_in", "weight_lb", "debut_year"])
