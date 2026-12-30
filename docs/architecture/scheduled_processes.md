# Scheduled and background processes

What runs automatically, what each one pulls or precomputes, where the result is
stored, and what needs doing by hand when a new season starts. The app runs on Fly (app
`thewholenine`, one 1 GB shared-CPU machine, volume `/data`).

## 1. The big picture

```
 MLB sources (pybaseball/Statcast, MLB Stats API, MLB.com RSS)
        |
        v   daily 04:00 Toronto (a boot pulls only if the last 04:00 run is missing)
   api/pull.py  ->  SQLite DB on the /data volume (mlb_data.db, ~4.4 GB)
        |                      + pull_state.json (when the last pull finished)
        v   only if new pitches arrived
   precompute tunneling pairs (subprocess) -> /data/parquets/ on the volume
        |
        v
   warm-up (current season only) -> in-memory caches (lost on restart)
        |
        v
   FastAPI routers -> frontend (static JS pages)
```

Two kinds of storage matter:

| Storage | Survives restart/deploy? | Holds |
|---|---|---|
| `/data` volume | yes | `mlb_data.db` (+ WAL), `pull_state.json`, `parquets/` (score files the app writes itself) |
| Container disk (`/app/...`, incl. `parquets/`) | **no, rebuilt from the deployed image** | the deployed score parquets, percentile pools, the two snapshot JSONs |
| Process memory (TTL caches) | no | pools, model tables, leaderboards |

The weekly rescore and the daily tunneling-pairs precompute write to `/data/parquets/`
(`LIVE_DIR` in `analytics/score_parquet_cache.py`), and `score_path()` reads that copy before
the deployed one. So a file on the volume also wins over a newer one in a deploy: after
rescoring a season by hand and deploying it, delete that season's file from `/data/parquets/`.
Percentile pools built at runtime still land on the container disk and are rebuilt after a restart.

## 2. Schedule at a glance

| When | What | Where it's defined |
|---|---|---|
| Every server start (deploy, crash) | Warm-up only. A full data pull first **only if** none has finished since the last 04:00, so a missed or failed night is made up | `api/scheduler.py` `start()` |
| Daily 04:00 America/Toronto | Full data pull + warm-up | `api/scheduler.py` `_daily_loop` |
| Mondays, inside the scheduled pull (also any day the stored rankings are over 7 days old, so a missed Monday is made up) | Prospect rankings + scouting refresh (uses the server's date, which is Eastern: `TZ` in the `Dockerfile`) | `api/pull.py` `_run` |
| Sundays, inside the scheduled 04:00 run, after the restart and before the warm-up (the site is closed) | Model rescore for the current season (Stuff+, Location+, Deception+), a problem is emailed; **only in the regular season**, plus once the night after its last day. A missed Sunday (failed pull, deploy) is made up the next night | `api/pull.py` `rescore_due`, `_rescore` |
| On demand | "Refresh data" button (`POST /api/admin/pull-data`, light warm-up) and `POST /api/admin/refresh-cache` (clear everything + warm); both need the admin token | `api/main.py` |

## 3. The daily pull, step by step (`api/pull.py` `_run`)

| # | Step | Source | Writes to | Notes |
|---|---|---|---|---|
| 1 | Statcast pitches | pybaseball | `pitches`, `ingested_dates` | Checks 2021-03-20 -> today against a skip-list; always re-checks the last 14 days in season (3 on other runs, 60 once three weeks after the World Series) and updates plate appearances whose ruling MLB changed. **Regular season only** (`KEEP_GAME_TYPES = {"R"}` in `pulls/daily/pull_statcast.py`). Postseason pitches are never ingested. |
| 2 | Players and games | MLB Stats API | `players`, `games` | Recent-days window plus anything never seen, and every active player (current teams). |
| 3 | Team stats snapshot | MLB Stats API | `team_stats_snapshot` | Trailing window ends at the season's last game once it is over |
| 4 | Upcoming schedule (14 days) | MLB Stats API | `schedule_games` | Includes probable pitchers. |
| 5 | Remaining schedule | MLB Stats API (`gameType=R`) | `remaining_schedule` | Full replace each run. Powers strength of schedule. |
| 6 | WAR and season stats; injured list; awards | MLB Stats API, Baseball Savant | `player_advanced_stats`, `il_status`, `player_awards` | Every run. Each season-stat column is replaced whole; an answer with less than half of what is stored is reported and changes nothing. The injured list and the remaining schedule also keep what they have when MLB answers with an empty list during the season. |
| 6 | Rosters, schedule, news | MLB Stats API, MLB.com RSS | `rosters`, `schedule_games`, `news_items` | News `fetched_at` is stamped only when a **new** story is inserted. Headline, link and date only: the feed's descriptions are MLB's writing. |
| 7 | Prospects (weekly: Mondays, or when over 7 days old) | mlb.com Pipeline ranking pages + Stats API stat lines | `prospects`, `prospect_stats`, `prospect_scouting` | Grades only: the written reports are MLB Pipeline's, so the card links to them on Baseball Savant. |
| 7 | Stale-number audit (weekly, last step) | Same sources as above | `/data/audit_report.txt` | Read-only, in its own process. Logs a warning if anything is out of date. |
| 8 | Record completion | - | `/data/pull_state.json` | Written whenever the pull succeeds, even with zero new pitches. This is what the nav's "Refreshed ..." label shows. |
| 9 | Clear caches (every full run, also after a failed pull) | - | memory | Clears only entries involving the current season (or no season); finished seasons' entries are kept. |
| 10 | If new pitches arrived: tunneling-pairs precompute | local DB | `/data/parquets/tunneling_pairs_v2_<season>.parquet`, `tunneling_totals_<season>.parquet` | Runs in a subprocess (memory is released). A failure is emailed. |
| 11 | Warm-up | - | memory | See section 4. |

A failed step (including a source that could not be read) logs, is emailed, and the pull continues where it can; a failure before step 8
leaves the "Refreshed" time unchanged.

The night after Opening Day, step 1 stores the first pitches of the new season and the later steps switch to it,
so the season opens with its team stats, season stats and prospects already there.

**Outside monitor:** set `HEARTBEAT_URL` (`fly secrets set HEARTBEAT_URL=...`) and each finished nightly rebuild (or boot make-up) after a good pull sends it one GET, so a monitor expecting one a day can raise the alarm when none arrives.

## 4. Warm-up (`api/warmup.py`) - current season only

Builds, for `CURRENT_SEASON`, the things the first visitor would otherwise wait
for: Stuff+ tables (overall and by batter stand), pitcher roles, league HR/FB, Deception+,
Location+, Tunneling+ per pitcher, qualified
percentile pools (plus the unqualified pitcher pools) for ALL/L/R, league-average rows, the similar-players
pools (which span all seasons but read each past season's pool from disk), the
pitcher arsenal pool, season-wide pitcher-page tables (arm angles, peer movement,
approach-angle pools), Trends league averages, probable-pitcher score dictionaries,
standings, the player list, and the last 10 days' top-performer leaderboards.

Past seasons are not rebuilt: they come from the persisted pools in
`parquets/percentile_pools/`, the two snapshot files, or are computed on first view
and cached.

## 5. Precomputed files (built by hand with tools, shipped in the deploy)

| File(s) | Built by | Contents | Used for |
|---|---|---|---|
| `parquets/career_season_aggregates.json` | `tools/precompute_career_aggregates.py` | per-season HR/FB, sorted K and HR counts, per-pitcher Stuff+/Location+, pitcher arsenals | Career page, similar-players arsenal pool |
| `parquets/past_season_pitcher_page.json` | `tools/precompute_past_season_pitcher_page.py` | arm angles, peer movement, approach-angle pools, league batter/pitcher rows, swing profile, wOBA/xwOBA, Trends league averages, per past season | pitcher page, player page, Trends |
| `parquets/percentile_pools/<season>/*.parquet` | built lazily on first request, or `tools/build_percentile_pools.py` / `tools/build_unqualified_pools.py` | qualified percentile pools and unqualified pitcher pools (version hash includes the season's row count, so a changed season rebuilds itself) | every percentile on the player page |
| `parquets/tunneling_pairs_v2_*.parquet`, `tunneling_totals_*.parquet` | `tools/precompute_tunneling_pairs.py` (also run by the daily pull when new pitches arrive) | per-pitcher tunneling pair tables | Tunneling+ on every page |
| `parquets/stuff_plus_v5_<season>.parquet`, `location_plus_v3_<season>.parquet`, their `_scores_<season>.parquet` tables, `score_meta.json` | `tools/maintenance/rescore_models.py` (weekly in-season; past seasons are skipped once a file exists) | per-pitch model predictions, one small table per model and season made from them, normalization params | the pages read the small tables; no live LightGBM scoring |
| `diagnostics/deception_v2/*.parquet`, `diagnostics/location_v3/*.json` | Deception+: `rescore_models.py --model deception`; its weekly rescore writes `deception_plus_v2b_<season>.parquet`, which replaces that season. Location+: model work, hand-copied | Deception+ scores, Location+ scoring tables | Deception+/Location+ pages |

Every current-season number in the database is refreshed by the daily pull (4 AM).
`tests/test_everything_is_refreshed.py` fails if a stored table, stat column or daily script is not part of it, and
`tools/audit_stale_numbers.py` compares the stored numbers with their official sources, any season.
The scripts in `pulls/annual/` are one-time jobs: the past-season backfill and the team list.

## 6. Where the postseason lives today

- **Pitches:** nowhere. Only game type `R` is ingested, so `pitches` ends at the last
  regular-season game (2026-09-27).
- **Bracket and series results:** fetched live from the MLB Stats API
  (`analytics/playoffs.py`, `gameType` F/D/L/W) with a 5-minute cache. Nothing is stored.
- **Box scores / top performers:** fetched live from the Stats API per game
  (`analytics/boxscore.py`, in-memory dict).
- **Rosters and the schedule rows (statuses can go stale):** `rosters`, `schedule_games`.

## 7. A new season: what happens by itself and what doesn't

By itself (`config/season_calendar.py`):
- The phase follows MLB's own dates.
- The default season moves to the new year once its first regular-season pitches are stored; the pulls, the warm-up,
  the cache clearing and every page follow it.
- Percentile pools of the new season are built when first needed.
- The weekly rescore starts again. It first runs the night the new season's first pitches arrive (there are no score
  files yet), then on Sundays.

To see the switch before it happens, `tools/maintenance/rehearse_season.py` starts the site on any day of the next
season, on a small copy of the database.

By hand, on the laptop with a current copy of the database, then deploy:

| When | What |
|---|---|
| November | `tools/maintenance/build_season_clips.py <season>`: the homepage's clips for the winter |
| November | The full Savant re-read (a reminder is emailed) |
| Winter | Decide how Stuff+ and Location+ treat the new year ([open decisions](../methodology/02_open_decisions.md)) |
| Before Opening Day | `tools/precompute_career_aggregates.py` and `tools/precompute_past_season_pitcher_page.py`. The site reads only finished seasons from them, and which season is finished changes on Opening Day. Both must include the season that just ended (`... .py 2026` adds it alone; a run with no season leaves it out until then), or its pages fall back to slow live scans. 2026 is in; run it again if 2026 is rescored or a formula changes |
| Before Opening Day | `tools/build_percentile_pools.py` and `tools/build_unqualified_pools.py` for the season that just ended |
| Before Opening Day | Check that `tunneling_pairs_v2_<season>.parquet` and `tunneling_totals_<season>.parquet` of the season that just ended are in `parquets/` |
| During the season | Add the year to `WOBA_WEIGHTS` (`analytics/splits.py`); the year before is used until then |
| Each winter | Add the next year to `ALL_STAR_DATES` (`analytics/splits.py`; 2027 is there) and to the fallback dates in `config/season_calendar.py` |

Season-bound on purpose, leave alone: the years the models were trained on, and `EARLIEST_SEASON_START` (2021-03-20),
which only limits how far back the nightly pull looks for missing days.

## 8. Risks worth knowing about

1. **Percentile pools built by the running app are on the container disk, not the volume.** They last until the next
   restart, then they are built again.
2. **Postseason pitches are not stored.** The main `pitches` table is read by every regular-season number and by model
   training, so they would need a table of their own.
3. **Memory.** The machine has 1 GB. A new query that loads a whole season of pitches at once can bring the app down;
   read it in groups of pitchers (`pitcher_batches` in `analytics/score_parquet_cache.py`).
4. **Backups.** The live database is saved only by Fly's daily snapshots, kept five days.
   `tools/maintenance/fetch_live_db.py` keeps one copy on the laptop.
