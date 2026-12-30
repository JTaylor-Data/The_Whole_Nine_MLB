# pulls/

Scripts that pull data into `mlb_data.db`. Run from the repo root.

## daily/ (run by the app's nightly pull, `api/pull.py`; `config/pull_schedule.py` says which run in which part of the year)

| Script | What it pulls |
|---|---|
| `pull_statcast.py` | Statcast pitches (regular season) |
| `pull_players_games.py` | `players` (including current teams) and `games` reference tables |
| `pull_team_stats.py` | Team-card snapshot |
| `pull_remaining_schedule.py` | Remaining regular-season schedule |
| `pull_season_stats.py` | WAR (FanGraphs' version), wRC+, xFIP, ERA, games, position, Barrel%, arm strength, sprint speed, OAA, holding runners |
| `pull_injuries.py` | Injured list snapshot (`il_status`) |
| `pull_awards.py` | Awards (All-Star, MVP, Cy Young, ...) |
| `refresh_mlb_stats.py` | Rosters, schedule, news |
| `pull_birth_dates.py` | Birth dates, for players who have none stored |
| `pull_player_body.py` | Height, weight and MLB debut year |
| `pull_team_moves.py` | Trades, signings and other roster moves (Rosters page, homepage) |
| `pull_prospects.py`, `pull_prospect_scouting.py` | Prospect rankings, stats by season and level, and scouting grades (weekly: Mondays, or when the stored rankings are over 7 days old) |

## annual/ (manual: run by hand during or after each season)

| Script | What it pulls | When |
|---|---|---|
| `backfill_career_stats.py` | ERA, WAR, primary position | After each season: `python pulls/annual/backfill_career_stats.py 2027` |
| `pull_teams.py` | Static team list | Only after a realignment |

Retired scripts (stadium photos, pitcher bio, FanGraphs fWAR) are kept in the local `Archive/pulls_archive/`, not in the repo.
