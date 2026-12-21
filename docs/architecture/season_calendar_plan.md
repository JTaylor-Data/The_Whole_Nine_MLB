# Season calendar: plan and rules (draft, nothing built)

Replaces the hand-set `SEASON_PHASE` (fly.toml) and the hand-edited `CURRENT_SEASON` with one clock that
follows the MLB calendar. Mockup: the interactive widget shared in the session (drag a date, see the phase,
menu pages and nightly pulls).

## Why
- `SEASON_PHASE` is flipped by hand and was still POSTSEASON in December.
- Only four things use it today: the Sunday rescore, injury badges, the "regular season frozen" banner and the
  playoff-roster pull. The helpers `should_pull_statcast`, `percentile_pool_live`, `cache_ttl_live_seconds` and
  `show_playoff_bracket` have no callers, and the phase guide describes behaviour the code does not have.
- Pages already come and go by date in three separate ways (nav.js `when`, the winter-leagues window, the
  offseason random player). They should read one source.

## The clock
MLB's `/api/v1/seasons?sportId=1&season=YYYY` publishes every date needed: `springStartDate`,
`regularSeasonStartDate`, `lastDate1stHalf`, `allStarDate`, `regularSeasonEndDate`, `postSeasonStartDate`,
`postSeasonEndDate`, `offseasonStartDate`. Winter Leagues already reads it (`_season_dates`).

| Phase | Starts | Ends |
|---|---|---|
| WINTER | day after the World Series | day before spring training |
| SPRING | `springStartDate` | day before Opening Day |
| REGULAR_SEASON | `regularSeasonStartDate` | `regularSeasonEndDate` |
| POSTSEASON | `postSeasonStartDate` | `postSeasonEndDate` |

2026-27 dates: winter Oct 29 to Feb 18, spring Feb 19 to Mar 23, regular season Mar 24 to Sep 26, postseason
Sep 27 to Oct 31.

## Rules
1. **One function, `phase(today)`**, in `config/season_phase.py`. It reads a small `season_calendar` table (one row
   per year, refreshed weekly from the MLB API) and falls back to fixed dates if the API is down. Nothing else
   checks months or reads the env var. `SEASON_PHASE` stays only as a test override.
2. **`CURRENT_SEASON` rolls on Opening Day**, computed from the same table, not edited by hand. Until then the
   finished season stays the default everywhere.
3. **Pages come and go from one table** (`config/page_windows.py`), served by `/api/meta` and read by nav.js.
   No `when` logic in the frontend.
4. **Every pull declares the phases it runs in.** A test fails if a pull is not in the table.
5. **The nightly restart happens only when something changed** in winter and spring (it always happens in season).
6. **Transition jobs run once**, on the first nightly run after a flip, and are logged (and emailed).
7. **No code under the playoff bracket changes.** Bracket visibility is a menu rule only.

## Pages by date
| Page | Shown |
|---|---|
| Games | winter scores until 15 days before Opening Day, then probable pitchers |
| Player | opens on a random strong player in winter and spring, on the top performer in season |
| Standings | live in season; final, with banner, otherwise; winter tab in the winter window |
| Top Performers | live in season; winter leagues in the winter window; hidden between |
| WC Race | Aug 1 to the last regular-season day |
| Bracket, Projected Rosters | Aug 1 to the end of the postseason |
| Winter Leagues (Playoffs group) | winter window |
| Trade Evaluator (when built) | offseason start to the trade deadline |
| Prospects, Rosters and Moves, News, models | always |
| Injury badges | regular season only |

## Pulls by phase (draft: Josh to react)
| Pull | Winter | Spring | Season | Postseason |
|---|---|---|---|---|
| Pitches, players and games | Mondays | Mondays | daily | daily |
| Season stats | Mondays | off | daily | daily |
| Team stats, remaining schedule | off | off | daily | daily |
| Upcoming schedule, probables | off | daily | daily | daily |
| Injured list | off | off | daily | off |
| Rosters, news, moves, birth dates | daily | daily | daily | daily |
| Awards | daily to mid-December | Mondays | daily | daily |
| Prospects, scouting, audit | Mondays | Mondays | Mondays | Mondays |
| Model rescore | off | off | Sundays | off |

## Transition jobs
- **Winter begins:** final rescore of the finished season, full audit, season-is-final email, long cache life.
- **Mid-November:** email reminder for the Savant full re-read (done locally, applied as a file).
- **Opening Day:** roll `CURRENT_SEASON`, start new percentile pools, clear the frozen banner.
- **Aug 1:** playoff pages appear.
- **Regular season ends:** build the final regular-season pools, freeze standings.

## Open questions
- Should the new season become the default on Opening Day, or only once enough players qualify?
- Is Aug 1 right for the playoff pages, and should the Bracket stay up as a recap until Opening Day?
- Is the pull table above too aggressive for winter (the November Savant revisions argue for Mondays, not off)?
- Does Trade Evaluator disappear at the deadline?
