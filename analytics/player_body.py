"""Height and weight for the player card, from player_body (filled by pulls/daily/pull_player_body.py).

Returns nothing for a player (or a whole database) that hasn't been pulled yet, so the card just
leaves them out.
"""
import sqlite3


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
