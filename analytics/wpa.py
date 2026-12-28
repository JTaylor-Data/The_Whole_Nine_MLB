"""
Daily WPA ranking. WPA (Win Probability Added) comes directly from
Statcast's own delta_home_win_exp (change in the home team's win probability
on each pitch) - not derived or modeled by us, same trust level as
delta_run_exp elsewhere in this project.

A player's own WPA is the sum of that change across every pitch they were
involved in that day, sign-adjusted for whether their team is home/away and
whether they're batting or pitching (a good outcome for the batting side is
a bad outcome for the pitching side, by definition, same run of logic as
delta_run_exp's sign flip for Stuff+).
"""
import numpy as np
import pandas as pd


def compute_daily_wpa(conn, date):
    """One row per (player, role, game) with their summed WPA for that date.
    role is 'batter' or 'pitcher'."""
    df = pd.read_sql("""
        SELECT p.game_id, p.pitcher_id, p.batter_id, p.inning_topbot, p.delta_home_win_exp,
               g.home_team, g.away_team
        FROM pitches p LEFT JOIN games g ON g.game_id = p.game_id WHERE p.game_date = ?
    """, conn, params=(date,))
    if df.empty:
        return pd.DataFrame(columns=["player_id", "game_id", "wpa", "role", "name", "team_id"])

    # Batting team's WPA: if they're the home team (bottom of inning), it's
    # delta_home_win_exp directly; if they're away, flip the sign.
    df["batting_side_wpa"] = np.where(
        df["inning_topbot"] == "Bot", df["delta_home_win_exp"], -df["delta_home_win_exp"]
    )
    df["pitching_side_wpa"] = -df["batting_side_wpa"]
    # The team each player was on in that game, not the one they are on now.
    bottom = df["inning_topbot"] == "Bot"
    df["batting_team"] = df["home_team"].where(bottom, df["away_team"])
    df["pitching_team"] = df["away_team"].where(bottom, df["home_team"])

    batters = df.groupby(["batter_id", "game_id"], as_index=False).agg(
        wpa=("batting_side_wpa", "sum"), team_id=("batting_team", "first"))
    batters.columns = ["player_id", "game_id", "wpa", "team_id"]
    batters["role"] = "batter"

    pitchers = df.groupby(["pitcher_id", "game_id"], as_index=False).agg(
        wpa=("pitching_side_wpa", "sum"), team_id=("pitching_team", "first"))
    pitchers.columns = ["player_id", "game_id", "wpa", "team_id"]
    pitchers["role"] = "pitcher"

    combined = pd.concat([batters, pitchers], ignore_index=True)
    player_ids = [int(x) for x in pd.concat([batters["player_id"], pitchers["player_id"]]).unique()]
    ph = ",".join("?" * len(player_ids))
    players = pd.read_sql(
        f"SELECT player_id, name FROM players WHERE player_id IN ({ph})",
        conn, params=player_ids,
    ).set_index("player_id")
    combined["name"] = combined["player_id"].map(players["name"])
    return combined


def top_performers(conn, date, n=10):
    """Top n (player, role, game) entries by WPA for the date. A player who
    both batted and pitched that day (rare) is deduped to their higher-WPA
    role rather than appearing twice."""
    combined = compute_daily_wpa(conn, date)
    if combined.empty:
        return combined
    idx = combined.groupby("player_id")["wpa"].idxmax()
    deduped = combined.loc[idx]
    return deduped.sort_values("wpa", ascending=False).head(n)


def _postseason_participants(conn, date):
    """Build participant list from schedule_games + MLB API boxscores when
    no Statcast data exists (postseason games). WPA is 0 for all players;
    the leaderboard uses box-score stats (HR/H/RBI/IP/K/ER) instead."""
    from analytics.boxscore import fetch_boxscore
    rows = conn.execute(
        "SELECT game_pk FROM schedule_games WHERE game_date = ?", (date,)
    ).fetchall()
    if not rows:
        return pd.DataFrame(columns=["player_id", "game_id", "wpa", "role", "name", "team_id"])

    records = []
    for (game_pk,) in rows:
        try:
            bx = fetch_boxscore(game_pk)
        except Exception:
            continue
        for side in ("home", "away"):
            team_data = bx.get("teams", {}).get(side, {})
            team_id = team_data.get("team", {}).get("id")
            for pid_key, pdata in team_data.get("players", {}).items():
                pid = pdata.get("person", {}).get("id")
                name = pdata.get("person", {}).get("fullName", "")
                if pid is None:
                    continue
                bat = pdata.get("stats", {}).get("batting", {})
                pit = pdata.get("stats", {}).get("pitching", {})
                ab = bat.get("atBats", 0) or 0
                ip_str = pit.get("inningsPitched", "0.0") or "0.0"
                pitched = ip_str not in ("0.0", "0", "0.00", "")
                if ab > 0:
                    records.append({"player_id": pid, "game_id": game_pk, "wpa": 0.0,
                                    "role": "batter", "name": name, "team_id": team_id})
                if pitched:
                    records.append({"player_id": pid, "game_id": game_pk, "wpa": 0.0,
                                    "role": "pitcher", "name": name, "team_id": team_id})

    if not records:
        return pd.DataFrame(columns=["player_id", "game_id", "wpa", "role", "name", "team_id"])

    df = pd.DataFrame(records).drop_duplicates(subset=["player_id", "game_id", "role"])
    # One row per player: prefer pitcher over batter for two-way players
    pitcher_ids = set(df[df["role"] == "pitcher"]["player_id"])
    mask = (df["role"] == "pitcher") | (~df["player_id"].isin(pitcher_ids))
    df = df[mask].drop_duplicates(subset=["player_id"])
    return df.reset_index(drop=True)


def all_daily_participants(conn, date):
    """Every (player, role, game) that appeared on this date - the full
    candidate pool for the box-score-weighted leaderboard, which (unlike WPA)
    can't be pre-filtered to a top-n before its ranking stat is known. Same
    dedup rule as top_performers(): a player who both batted and pitched, or
    played a doubleheader, keeps only their higher-WPA row so they don't
    appear twice."""
    combined = compute_daily_wpa(conn, date)
    if combined.empty:
        # No Statcast data - try postseason boxscore fallback
        return _postseason_participants(conn, date)
    idx = combined.groupby("player_id")["wpa"].idxmax()
    return combined.loc[idx]


def find_walkoff_batter(conn, game_id):
    """The batter_id who ended this game with a walkoff (the literal last
    play of the game, in the bottom of the 9th or later, home team winning),
    or None if this game had no walkoff. Doubleheader games were seven innings
    in 2020 and 2021; there the last play counts from the 7th when the home
    team was not already ahead (a rain-shortened game can end with it ahead)."""
    # order by at_bat_number/pitch_number (true in-game chronological order),
    # not our own pitch_id (insertion order - not guaranteed to match game
    # order once multiple games get bulk-inserted together)
    row = conn.execute("""
        SELECT inning, inning_topbot, batter_id, season, at_bat_number
        FROM pitches WHERE game_id = ?
        ORDER BY at_bat_number DESC, pitch_number DESC LIMIT 1
    """, (game_id,)).fetchone()
    if row is None:
        return None
    inning, inning_topbot, last_batter_id, season, last_at_bat = row
    if inning_topbot != "Bot" or inning < (7 if season in (2020, 2021) else 9):
        return None
    if inning < 9:
        home, away = conn.execute("""
            SELECT post_home_score, post_away_score FROM pitches WHERE game_id = ? AND at_bat_number < ?
            ORDER BY at_bat_number DESC, pitch_number DESC LIMIT 1
        """, (game_id, last_at_bat)).fetchone()
        if home > away:
            return None

    final_score = conn.execute("SELECT final_score FROM games WHERE game_id = ?", (game_id,)).fetchone()
    if final_score is None or final_score[0] is None:
        return None
    home_score, away_score = (int(x) for x in final_score[0].split("-"))
    if home_score <= away_score:
        return None
    return last_batter_id
