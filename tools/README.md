# tools/

Scripts run by hand, or by the nightly pull where it says so. Run them from the project folder. They use the database
in `DB_PATH` (or `mlb_data.db`). Each file's first lines explain its options.

## Run by the nightly pull (`api/pull.py`)

| Script | What it does |
|---|---|
| `precompute_tunneling_pairs.py` | Saves the current season's Tunneling+ when new pitches arrive |
| `rebuild_qualified_players.py` | Rebuilds the player search list |
| `audit_stale_numbers.py` | Compares stored numbers with Savant and MLB; read-only. Accepted differences are in `audit_known.py` |
| `maintenance/rescore_models.py` | Scores the current season with Stuff+, Location+ and Deception+ (Sundays in season) |

## Run by hand

| Script | When |
|---|---|
| `precompute_career_aggregates.py` | Before Opening Day, or after correcting a past season: the Career page's league tables. Name seasons to redo only those |
| `precompute_past_season_pitcher_page.py` | Same: the player and Trends pages' league tables |
| `build_percentile_pools.py`, `build_unqualified_pools.py` | Same: percentile pools of finished seasons. Files already up to date are skipped |
| `maintenance/build_season_clips.py` | After the World Series: the homepage's clips for the winter |
| `maintenance/docx_to_article.py` | To publish an article written in Word or Google Docs |
| `maintenance/fetch_live_db.py` | Weekly: keeps one copy of the live database on the laptop |
| `maintenance/check_archive_hygiene.py` | Before a cleanup: lists files nothing mentions |
| `maintenance/rehearse_season.py` | Before Opening Day: starts the site on any day of the next season, on a small copy of the database |

The yearly order of these is in `docs/architecture/scheduled_processes.md`, section 7.
