# Architecture

How the app fits together and where to look for things. For what runs on its own and when, see
[scheduled_processes.md](scheduled_processes.md); for hosting, [HOSTING.md](HOSTING.md).
Single features: [Rosters page](roster_board.md), [winter leagues](winter_leagues.md), [Articles page](research_page.md),
[season calendar](season_calendar_plan.md), [start-up emails](boot_watch.md).

## The parts

```
 Baseball Savant, MLB Stats API, MLB.com
        |   pulls/daily/   (run every night by api/pull.py)
        v
 SQLite database  (mlb_data.db; on the server /data/mlb_data.db)
        |   analytics/     (statistics and model scores)
        |   parquets/      (saved scores, percentile pools and past-season tables)
        v
 api/routers/  ->  FastAPI (api/main.py), answers kept in memory by api/cache.py
        |   JSON
        v
 frontend/     (plain HTML, CSS and JavaScript, served by the same app)
```

| Folder | What it holds |
|---|---|
| `api/` | The web app: `main.py` (start-up, middleware, admin routes), `cache.py`, `db.py`, `auth.py`, the nightly pull (`scheduler.py`, `pull.py`, `warmup.py`, `transitions.py`), the "back by" screen (`refresh_window.py`), emails (`visits.py`, `boot_watch.py`) |
| `api/routers/` | One file per feature (table below) |
| `analytics/` | Calculations: statistics, percentiles, the four models. No web code |
| `config/` | One place for settings: the season clock, the pull schedule, minimum pitch counts, model versions |
| `data/` | Clients for the MLB Stats API and MLB's news feed |
| `pulls/` | Scripts that write to the database |
| `models/` | The trained LightGBM models |
| `parquets/` | Precomputed results shipped with each deploy |
| `diagnostics/` | Two folders are read by the live app (`deception_v2/`, `location_v3/`); the rest is model validation |
| `frontend/` | One HTML file and one JavaScript file per page; shared code in `js/nav.js`, `js/api.js`, `css/theme.css`; written content in `content/` |
| `tools/` | Scripts run by hand or by the nightly pull |
| `tests/` | See `tests/README.md` |

At the project root: `Dockerfile`, `fly.toml` and `start.sh` build and run the server, `schema.sql` is the database layout,
`requirements.txt` the packages, `pytest.ini` the test settings.

## Routers

| File | Address | Serves |
|---|---|---|
| `home.py` | `/api/home` | Homepage clips and roster moves |
| `players.py` | `/api/player`, `/api/players` | Player page, player search, outings, rolling xwOBA |
| `career.py` | `/api/players/{id}/career` | Career page |
| `similar_players.py` | `/api/player/{id}/similar` | Similar players |
| `heatmaps.py`, `hitzones.py` | `/api/heatmaps`, `/api/hitzones` | Pitch locations, hitter zones |
| `trends.py`, `splits.py`, `analysis.py` | `/api/players/{id}/trends`, `/api/splits`, `/api/compare` | Trends, splits, player comparison |
| `stuff_model_report.py`, `location_report.py`, `deception_report.py`, `tunneling_report.py` | `/api/stuff-model`, `/api/location`, `/api/deception`, `/api/tunneling` | The four model pages |
| `tunneling_3d.py` | `/api/tunneling/{id}/trajectories` | The 3D viewer (a prototype; no menu links to it) |
| `standings.py`, `playoffs.py` | `/api/standings`, `/api/playoffs` | Standings, wild card race, bracket, playoff rosters |
| `probable_pitchers.py`, `top_performers.py` | `/api/probable-pitchers`, `/api/top-performers` | Games, best performances of a day |
| `prospects.py`, `roster_board.py`, `team_card.py` | `/api/prospects`, `/api/roster-board`, `/api/team` | Prospects, Rosters page, team card |
| `winter_leagues.py`, `spring_games.py` | `/api/winter-leagues`, `/api/spring-games` | Winter leagues, spring training |
| `news.py` | `/api/news` | News headlines |

## The models

| Model | Version | Code | Saved scores | Minimum |
|---|---|---|---|---|
| Stuff+ | v5 | `analytics/stuff_model.py` | `parquets/stuff_plus_v5_<season>.parquet` (per pitch) and `stuff_plus_v5_scores_<season>.parquet` (what pages read) | 200 pitches for the leaderboards |
| Location+ | v3 | `analytics/location_v3_model.py` | `parquets/location_plus_v3_<season>.parquet` and `location_plus_v3_scores_<season>.parquet` | 300 pitches (111 in 2020) |
| Tunneling+ | pair composite | `analytics/tunneling_pair_composite.py` | `parquets/tunneling_pairs_v2_<season>.parquet`, `tunneling_totals_<season>.parquet` | two pitch types, 100 each |
| Deception+ | v2b | `api/routers/deception_report.py` (scored by `tools/maintenance/rescore_models.py`) | `diagnostics/deception_v2/deception_v2b_scores.parquet` | 300 pitches |

Pages read the saved scores; a model itself only runs in the Sunday rescore, or when a season has no saved file.
How the models work and how they were checked: [05_models_reference.md](../methodology/05_models_reference.md).

## Caching

Three layers, fastest first:

1. **Memory** (`api/cache.py`). `@ttl_cache` keeps a function's answer for a day, a finished season's for a week.
   It is empty after a restart; `api/warmup.py` fills the current season's entries.
2. **Files** (`parquets/`). Scores, percentile pools and the two past-season tables, so finished seasons are never
   worked out from the raw pitches. Files the running server writes go to `/data/parquets/` and win over the
   deployed ones.
3. **The database.** A few large results are stored as tables (for example `qualified_players`).

`POST /api/admin/refresh-cache` clears the memory; `GET /api/admin/cache-stats` lists it. Both need the admin token.

Browsers keep shared JavaScript and CSS files, so a change to one needs its `?v=` number raised in every page that
loads it.

## Where to find things

| Question | Place |
|---|---|
| Which season do the pages show, and which part of the year is it? | `config/season_calendar.py` |
| Which nightly step runs when? | `config/pull_schedule.py` |
| How many pitches does a pitcher need? | `config/qualifiers.py` |
| Which pages are showing, and what is in the menu? | `config/season_calendar.py` `pages()`, `frontend/js/nav.js` |
| What must be done by hand each year? | [scheduled_processes.md](scheduled_processes.md), section 7 |
| What has not been decided yet? | [02_open_decisions.md](../methodology/02_open_decisions.md) |
| Where do old files go? | [06_archive_policy.md](../methodology/06_archive_policy.md) |
