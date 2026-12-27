# Season phases

Nothing is switched by hand any more. `config/season_calendar.py` works out the phase from MLB's own season dates
(stored weekly in the `season_calendar` table, with fixed dates as a fallback):

| Phase | From | To |
|---|---|---|
| SPRING | first day of spring training | day before Opening Day |
| REGULAR_SEASON | Opening Day | last regular-season day |
| POSTSEASON | first playoff day | World Series ends |
| WINTER | the day after the World Series | day before spring training |

`FORCE_SEASON_PHASE=<phase>` in the environment overrides it (tests only). The old `SEASON_PHASE` variable is gone.

**Default season.** Pages default to the latest season with pitches on record, not the calendar year, so a late or
cancelled start keeps showing the finished season (with a "not started" banner) until the first game is recorded.

**Pages** (`pages()` in the clock, sent as `/api/meta` `pages`, read by `js/nav.js`): WC Race and Projected Rosters
from Aug 1 until 14 days after the postseason; Bracket always; Winter Leagues in winter, where the Playoffs tab opens;
Top Performers hidden from the end of winter to Opening Day. Games tab: winter scores, spring training from a week
before camp, the MLB schedule from two weeks before Opening Day, plus a header on the four turnover days.

**Injury badges**: in season, as before; never in the postseason; in winter and spring only for an injury whose
earliest return is after the next Opening Day (player page and the Rosters tab's injured lane).

**Pulls** (`config/pull_schedule.py`): each nightly step is daily, Mondays or off by phase. In season the pitch and
player re-read covers 14 days and the audit runs daily for the current season. The app restarts and rebuilds its
caches every night in every phase, so the player pages are warm all day.

**Year-turn jobs** (`api/transitions.py`, emailed once each): season final, final re-check 3 weeks after the
postseason (60-day re-read), mid-November Savant re-read reminder, new season's first game.
