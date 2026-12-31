# Season calendar: plan and rules (built 2026-12-22)

One clock that follows the MLB calendar, checked against the games that actually exist, replaced the hand-set
`SEASON_PHASE` (fly.toml) and the hand-edited `CURRENT_SEASON`. This is the plan as agreed. What the code does today is
in [09_season_phase_guide.md](../methodology/09_season_phase_guide.md); where it differs from the plan is under As built.

## Why (the problems before it was built)
- `SEASON_PHASE` is flipped by hand and was still POSTSEASON in December.
- Only four things use it today: the Sunday rescore, injury badges, the "regular season frozen" banner and the
  playoff-roster pull. `should_pull_statcast`, `percentile_pool_live`, `cache_ttl_live_seconds` and
  `show_playoff_bracket` have no callers, and the phase guide describes behaviour the code does not have.
- Pages already come and go by date in three separate ways (nav.js `when`, the winter-leagues window, the offseason
  random player). They should read one source.

## The clock
MLB's `/api/v1/seasons?sportId=1&season=YYYY` publishes `springStartDate`, `regularSeasonStartDate`, `allStarDate`,
`regularSeasonEndDate`, `postSeasonStartDate`, `postSeasonEndDate` and `offseasonStartDate` (Winter Leagues already
reads it). 2026-27: winter Oct 29 to Feb 18, spring Feb 19 to Mar 23, regular season Mar 24 to Sep 26, postseason
Sep 27 to Oct 31.

| Phase | Starts | Ends |
|---|---|---|
| WINTER | day after the World Series | day before spring training |
| SPRING | `springStartDate` | day before Opening Day |
| REGULAR_SEASON | `regularSeasonStartDate` | `regularSeasonEndDate` |
| POSTSEASON | `postSeasonStartDate` | `postSeasonEndDate` |

## Rules
1. **One function, `phase(today)`**, reads a small `season_calendar` table (one row per year, refreshed weekly from
   the MLB API, fixed-date fallback). Nothing else checks months. `SEASON_PHASE` stays only as a test override.
2. **The calendar is confirmed by the games.** The default season ("data season") moves to the new year only once that
   year has real games on record, not on Opening Day. If a lockout or delay means no games, the site keeps showing the
   finished season with a banner ("2027 has not started") instead of an empty or broken 2027. The same check keeps the
   spring and Opening-Day pages from showing a schedule that does not exist.
3. **Pages come and go from one table** (`pages()` in `config/season_calendar.py`), served by `/api/meta` and read by nav.js.
4. **Every pull declares the phases it runs in.** A test fails if a pull is not in the table.
5. **Restart only when something changed** in winter and spring; every night in season.
6. **Transition jobs run once** on the first nightly run after a flip, logged and emailed.
7. **No code under the playoff bracket changes** without a separate go-ahead. Bracket visibility is a menu rule.

## Pages by date (decided)
| Page | Shown |
|---|---|
| Games, winter | winter league scores, to a week before spring training |
| Games, spring | spring training schedule and probable pitchers, from 7 days before spring training starts |
| Games, regular season | upcoming games and probable pitchers, from 14 days before Opening Day |
| Special-day headers | the Upcoming Games tab gets its own header on the first day of spring training, Opening Day, the first day of the playoffs and the first day of winter |
| Player | opens on a random strong player in winter and spring, on the top performer in season |
| Standings | live in season; final, with banner, otherwise; winter tab in the winter window |
| Top Performers | live in season; winter leagues in the winter window; hidden between |
| WC Race, Projected Rosters | Aug 1 until 14 days after the season ends |
| Bracket | Aug 1 onward and never removed. In winter the Playoffs group opens on the winter league (LIDOM) page. |
| Winter Leagues (Playoffs group) | winter window |
| Trade Evaluator (when built) | always |
| Prospects, Rosters and Moves, News, models | always |
| Injury badges | in season: as today. In winter and spring: only a player whose injury is expected to miss regular-season days, also shown on the Rosters tab. |

## Pulls by phase
| Pull | Winter | Spring | Season | Postseason |
|---|---|---|---|---|
| Pitches, players and games | Mondays | Mondays | daily, re-reading the last 14 days | daily, 14 days |
| Season stats | Mondays | off | daily | daily |
| Team stats, remaining schedule | off | off | daily | daily |
| Upcoming schedule, probables | off | daily (spring schedule) | daily | daily |
| Injured list | Mondays (for the next-season rule) | daily | daily | off |
| Rosters, news, moves, birth dates | daily | daily | daily | daily |
| Awards | daily to mid-December | Mondays | daily | daily |
| Prospects and scouting | Mondays | Mondays | Mondays | Mondays |
| Source audit | Mondays | Mondays | daily, current season only | daily, current season only |
| Model rescore | off | off | Sundays | off |

The 14-day re-read and the daily audit are what the Monday run already does; the first week in season needs the
memory log watched.

## Transition jobs
- **Winter begins:** final rescore of the finished season, full audit, season-is-final email.
- **Mid-November:** email reminder for the Savant full re-read (done locally, applied as a file).
- **First 2027 game on record:** roll the default season, start new percentile pools, clear the frozen banner.
- **Aug 1:** playoff pages appear. **14 days after the season:** WC Race and Projected Rosters go.

## Empty-season findings (tested 2026-12-22 with 2027 forced as the current season, no games)
- `/api/player/{id}` crashes for any pitcher (`overall_stuff_plus` on an empty table). Needs a small fix regardless.
- `/api/playoffs/bracket` and `/api/playoffs/teams` crash (`win_pct` missing from empty standings). Rule 2 avoids
  touching them; a guard would need approval.
- Pitcher model pages and team cards answer 404 "no data" until the first pull; pages need a friendly empty state.

## As built (2026-12-22, branch season-calendar)
Built as planned: clock (`config/season_calendar.py`), page windows via `/api/meta`, spring training Games view
(`api/routers/spring_games.py`, `js/spring-games.js`), special-day headers, pull table (`config/pull_schedule.py`),
year-turn jobs (`api/transitions.py`), injury rule. Differences: the weekly calendar refresh is a pull step; the
final rescore is not a year-turn job (the nightly pull rescores once more when the regular season ends,
`rescore_due()` in `api/pull.py`), so the winter email only reports the season final; the player-page crash is fixed
(`overall_stuff_plus`); the bracket files are untouched, so the bracket still errors on an empty season, which the
data-confirmed default season avoids.
