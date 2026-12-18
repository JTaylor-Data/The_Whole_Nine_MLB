"""Player ages from player_birth_dates (filled by pulls/daily/pull_birth_dates.py).

Returns an empty result if the table hasn't been pulled yet, so pages show no age
rather than failing.
"""
import sqlite3
from datetime import date


def age_on(birth_date, on=None):
    """Whole years old on `on` (today by default). birth_date is an ISO string."""
    on = on or date.today()
    b = date.fromisoformat(birth_date)
    return on.year - b.year - ((on.month, on.day) < (b.month, b.day))


def ages_for(conn, player_ids=None, on=None):
    """{player_id: age} for the given ids, or for everyone if ids is None."""
    try:
        if player_ids is None:
            rows = conn.execute("SELECT player_id, birth_date FROM player_birth_dates").fetchall()
        else:
            ids = list(player_ids)
            if not ids:
                return {}
            q = ",".join("?" * len(ids))
            rows = conn.execute(
                f"SELECT player_id, birth_date FROM player_birth_dates WHERE player_id IN ({q})", ids
            ).fetchall()
    except sqlite3.OperationalError:  # table not created yet
        return {}
    return {pid: age_on(bd, on) for pid, bd in rows}
