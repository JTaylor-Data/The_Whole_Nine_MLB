# Tests

On GitHub, every push and pull request runs the tests that need no database, server or network, and `node --check`
on each page script (`.github/workflows/tests.yml`). Everything else you run yourself.

| Command | What runs | Time |
|---|---|---|
| `pytest -m "not full and not needs_data"` | What GitHub runs: no database needed | under a minute |
| `pytest` | **Fast set**: everything not marked full | about 5 min |
| `pytest -m ""` | **Everything**: fast set plus the full tests | about 25 min |
| `pytest -m full` | Only the full tests | about 20 min |

Tests marked `needs_data` need `DB_PATH` pointing at a current database copy. Mark a new test that way if it reads the
database or asks a server. Those that ask a server use `TEST_BASE_URL` if it is set; otherwise one is started on a free
port for the run and stopped after. The visit email, the weekly audit and the nightly refresh are the only things that
run on the live site on their own, and none of them runs these tests.

Run the full set before deploying a change to any number, formula or data pull.

## Fast set

### Pages load: `test_routes_smoke.py`
| Test | Why |
|---|---|
| `test_route_200` (one per route) | Every main page's data request answers 200 with data, so a broken import or query shows up before a visitor sees it |
| `test_streaming_or_artifact_routes` | Same for the routes that stream or depend on saved model files |

### Numbers agree with themselves
| Test | Why |
|---|---|
| `test_consistency.py`: `test_meta_routes`, `test_deception_leaderboard_2026`, `test_deception_pitcher_route` | Core pages return data |
| `test_consistency.py`: 4 `test_splits_*` | Splits page: handedness, home/away and pitch-type splits answer, bad input gives 422 not a crash, no untyped pitches and no pitch type under 1% usage |
| `test_consistency.py`: `test_every_page_shows_the_same_stuff_and_location` | A pitcher's Stuff+ and Location+ are the same on the player page, Career and Probable Pitchers |
| `test_consistency.py`: `test_player_page_deception_uses_its_own_season` | A past season's page shows that season's Deception+ |
| `test_consistency.py`: `test_live_model_versions_have_their_score_files` | The live model versions ship saved scores for every season |
| `test_score_formulas.py` | Stuff+ shrinkage and scaling, Location+, the Tunneling+ signs, percentile direction for each player-page bar, and the weekly Deception+ rescore replacing its season, on made-up data |
| `test_tunneling_one_number.py`: 8 tests | A pitcher's Tunneling+ is the same on the player page, Career, Probable Pitchers and the Tunneling+ page |
| `test_consistency.py`: `test_stuff_plus_parquet_version_is_v4`, `test_location_plus_parquet_version_is_v3`, `test_stuff_plus_parquet_and_db_agree_for_sample_pitchers` | The active score files are the right model version and agree with what pages show |
| `test_cache_keys.py`: 4 tests | Different seasons and batter sides give different answers, so a 2025 request never gets 2026 data |
| `test_cache_keys.py`: `test_cache_stats_endpoint` | The cache-stats page refuses anyone without the admin token |
| `test_standings.py`: 4 tests, `test_playoff_scores.py`: 6 tests | Standings, series scores and the number of wild cards follow MLB, season by season |
| `test_official_definitions.py`, `test_game_details.py`, `test_games_and_order.py`, `test_last_games.py` | Counts and rates follow MLB's and Savant's definitions, also in doubleheaders, seven-inning games and for traded players |
| `test_season_without_scores.py` | A season with no Stuff+ scores yet still has working pitcher pages |
| `test_deception_rescore.py` | The Deception+ rescore reproduces the scores the model shipped with |
| `test_cache_ttl.py`: 2 tests | Finished-season results are kept a week, live ones keep the short time; clearing one module clears only that module |
| `test_unqualified_batter.py`: 5 tests | A below-cutoff hitter's page equals their row in the full league table |
| `test_league_average_batter_row.py`: 4 tests (not committed) | League average rows add up and handle an empty season |
| `test_pitcher_roles_snapshot.py`: 3 tests | The saved past-season roles (starter, reliever) equal a fresh scan |
| `test_pull_air_definition.py`: 3 tests | Pull Air% follows Savant's definition |
| `test_offseason_pick.py`: 2 tests | The random offseason player is a top-quarter player and only appears after the last game |

### Daily refresh and restarts
| Test | Why |
|---|---|
| `test_everything_is_refreshed.py`: 4 tests | Every table, column and script is part of the daily refresh or listed with a reason, so a new stat can't quietly go stale |
| `test_season_stats_pull.py` | The daily pull replaces whole columns and leaves them alone if the source returns nothing |
| `test_changed_rulings.py` | Re-reading a day applies Savant's revisions and never blanks a value |
| `test_season_calendar.py`: 32 tests | The season's phase, the pages it shows, which pull steps run, and the once-a-year jobs |
| `test_refresh_failures.py`: 6 tests | A step that could not read its source says so |
| `test_boot_watch.py`: 9 tests | The email about a crash or a failed start |
| `test_schedule_times.py` | Games without a set time are stored as such |
| `test_pull_restart_rebuild.py`: 28 tests | The 4 AM pull saves, restarts the app and rebuilds once; failures, crashes and manual pulls never loop |
| `test_pull_precompute.py`: `test_precompute_failure_does_not_raise` | A failed model precompute is logged and never blocks start-up |
| `test_refresh_window.py`: 10 tests | The "back by" screens open, close and can never get stuck on |

### Guards and features
| Test | Why |
|---|---|
| `test_imports.py` (one per app file) | Every tracked app file imports, so a rename or typo is caught early |
| `test_no_archive_refs.py` | Live code never points into the Archive folder |
| `test_no_shap.py`: `test_importing_the_app_leaves_the_scoring_libraries_out` | The server doesn't load LightGBM, scipy or scikit-learn (about 70 MB) just to read saved scores |
| `test_no_shap.py`: `test_route_has_no_shap_fields`, `test_deception_shap_endpoint_is_gone` | The removed SHAP feature stays gone |
| `test_frontend_encoding.py` | Every page file is saved as UTF-8 |
| `test_home.py`: 6 tests | The homepage's clips and roster moves |
| `test_meta.py`, `test_news.py`, `test_prospects.py`, `test_probable_pitchers.py`, `test_player_body.py`, `test_roster_war.py`, `test_research.py`, `test_boxscore_memory.py` | One feature each, on made-up data |
| `test_winter_leagues.py`: 5 tests | Winter league date windows, standings, leaders, round robin and the Caribbean Series logic |
| `test_visits.py`: 5 tests | What counts as a visit, bots and your devices are skipped, the morning email is sent then cleared |

## Full set (slow or needs the network)

| Test | Why |
|---|---|
| `test_sources.py::test_season_matches_sources` (12 seasons, 2015 to now) | Compares stored numbers (WAR, wRC+, xFIP, rates, awards, hits, batters faced, percentile pools) with Savant and MLB. Any mismatch not listed in `KNOWN` fails. This replaces the old saved-copy snapshots. |
| `test_consistency.py::test_db_pitches_are_regular_season_only` | Scans the whole pitches table for non-regular-season rows |
| `test_no_shap.py::test_shap_never_imported_after_boot_and_warmup` | Boots the app and warms it up to confirm the heavy SHAP library isn't loaded, since it once added 240 MB |
| `test_pull_precompute.py::test_precompute_writes_parquet_newer_than_db` | Runs the real tunneling precompute (restores the saved files afterwards) |

## Known gaps in `test_sources.py`
Looked at and accepted: tiny MLB batters-faced differences (2015 to 2018, 2022), one-point OAA revisions
(2017, 2025), one sprint-speed player (2019), Stuff+ coverage 92% in 2016, Deception+ coverage 74% in 2026
(model to-do). A new line means a real change to look at.
