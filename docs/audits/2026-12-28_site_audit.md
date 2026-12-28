# Site audit, December 28 2026

Branch `site-audit`, started from `master` at `ea6697c` (the version that is live). Nothing here is merged, pushed or
deployed. Fixes are in separate commits. Some build on earlier ones (the page fixes use the shared helpers in
`1fae38f`), so check before leaving one out.

**How it was done**
- Four agents each checked one area and could not edit the project: backend, pages, pipeline and server, and numbers
  against MLB and Baseball Savant.
- I checked each finding in the code or by running it before fixing it. Counts of how many players or games were affected
  are mostly the agents'. Problems listed as not fixed are theirs too, and I did not test all of those again.
- All testing used a copy of the database and a local server. The live site was never opened. The live server was only
  asked for its settings, volume backups, database size, some file dates and its time zone.

## 1. The short version

**Worst problems found, all fixed on this branch**
- **Deception+ showed the wrong season.** The player page showed 2025's score for every year, and 2026's scores stopped
  at 74% of the season's pitches.
- **wOBA was wrong for about half of all hitters** (Spencer Steer 2026: .333, MLB has .325).
- **Opening Day would have broken the whole site.** Every page reads one address that crashed on that day only.
- **Tunneling+ would have stopped working in 2027**, because two files it needs were moved to the archive.
- **Weekly model scores were thrown away by the next nightly restart.**
- **A failed nightly refresh could report success**, with no email.
- **Location+ percentiles were upside down.** The worst pitcher read "100th percentile".
- **Every 2015 pitcher page failed to open.**
- **The Career summary box never appeared**, and the Games date box did nothing outside winter.

**Needs you**
- Two playoff errors sit in the bracket code you told me not to touch (section 7).
- Six decisions are listed in section 8.
- There is still no completed backup of the database outside Fly (section 9).

## 2. Deception+

- **Wrong season on the pages** (`9397458`)
  - The player page used the 2025 score for every season, and Career showed only 2026.
  - For 2026, 118 pitchers with a score showed "N/A" and 195 showed last year's number. The average gap was 5.7 points,
    the largest 31.7.
- **Unfinished 2026 scores** (`977ac33`)
  - Stored: 495 pitchers and about 505,000 pitches. Now: 561 pitchers and 673,550 pitches.
  - Same model, not retrained. It reproduces every stored 2021-2025 score exactly.
  - Scores moved 1.7 points on average, 23.5 at most.

  | Pitcher | Old 2026 | New 2026 |
  |---|---|---|
  | Aaron Civale | 114.6 | 91.1 |
  | David Peterson | 93.2 | 115.0 |
  | Tarik Skubal | 84.5 | 77.7 |
  | Paul Skenes | 102.3 | 102.0 |

- **It stays current now.** The Sunday rescore includes Deception+.
- **The Deception+ page mixed pitchers** (`b666c0e`). After opening three pitchers, changing season loaded all three
  into one table.
- **The model itself is still weak.** Its correlation with next season's xFIP is about -0.08, close to none. The page
  already calls it provisional. These fixes make it correct, not better.

## 3. Numbers that did not match MLB or Savant

### Fixed
- **wOBA** (`f31b50f`), on Career, the player page and league averages
  - It divided by a Statcast flag that is blank on hundreds to thousands of real plate appearances a year.
  - Hitters with 100 or more plate appearances, compared with MLB's own wOBA:

  | Season | Hitters | Wrong before | Wrong now | Off by .001 or more now |
  |---|---|---|---|---|
  | 2015 | 445 | 393 | 20 | 2 |
  | 2019 | 452 | 269 | 24 | 5 |
  | 2020 | 311 | 188 | 21 | 3 |
  | 2023 | 462 | 216 | 46 | 3 |
  | 2026 | 465 | 220 | 30 | 2 |

  - "Wrong" means a different third decimal. Skip Schumaker 2015 went from .258 to .282, which is MLB's number.
- **Pitch counts, strikeouts and walks** (`9c1d07d`), on Outings and Trends
  - Balls given by rule (pitch clock, intentional walk) counted as pitches. Yordan Alvarez 2026 went from 2,752 to
    2,628, which is Savant's number.
  - Strikeouts and walks on an outing now come from the official box score. Ohtani's July 30, 2025 start shows 2
    walks, not 1.
- **Hard-Hit% and Barrel% on Trends** (`9c1d07d`)
  - They left out batted balls with no measured speed, and Savant counts them. 175 of 465 hitters had a wrong
    Hard-Hit%, by up to 2.4 points. Spencer Steer 2026 went from 41.5 to 39.1, which is Savant's number.
- **Standings**
  - The 2016 Cubs-Pirates tie counted as a loss for both (`3ecf542`). The Cubs are 103-58, not 103-59.
  - Teams with the same record were in no particular order (`432314f`). They now go by their games against each other: the 2022
    Braves are above the Mets, and the 2025 Blue Jays, not the Yankees, have the best AL record.
- **Rosters: WAR** (`cfecccb`). 56 hitters who pitched an inning showed their pitching WAR (Carson Kelly -0.1 instead
  of 1.6). Two-way players now get both added together.
- **Model leaderboards: teams** (`86bd41e`). Past seasons showed today's team. In 2024's Stuff+ top 15, 10 were wrong.
- **Game details** (`55fbec7`). At-bats in doubleheaders, walk-offs in seven-inning games and grades for
  knuckle-curves were being lost.
- **Pitcher page ERA** (`377ca5b`). It now comes from the nightly official stats. Before, one failed request left it
  blank for a day. 40 of 40 pitchers checked match MLB.
- **Location+ percentile** (`ea4abd5`). Tarik Skubal, one of the best, read "8th percentile".
- **Tunneling+ 2026** (`3b7cf77`). Rebuilt on the full season. 21 of 675 pitchers move by one point and 12 more qualify.

### Checked and right
- Top Performers (240 rows), 2026 standings, team cards (270 values), winter leagues (tables, 55 games, 50 leader rows).
- Trends rolling averages: 11,796 windows, no differences.
- Career HR, innings, ERA and pitcher games. Prospect ranks, positions and stat lines.
- Last 5 Outings: 916 stat values, no differences.

### Not fixed, with the reason
- **Career G is low for hitters** in 94 of 217 seasons checked. It only counts games in which the player saw a pitch
  (Ohtani 2018: 104, MLB has 114). It needs a new stored column and a one-time load of past seasons.
- **K, BB or PA off by one** in about 1 season of 20 on Career. When a player is replaced during an at-bat, the
  official scorer can charge it to either one. You decided on December 20 to leave the
  hitters among these. The new column for G could carry these too.
- **Doubleheaders on the same day can be in the wrong order** in "last 5", "last 10" and "last 30". The database does
  not store which game came first. Found in 2 of 28 "last 5" lists and 3 past standings rows.
- **Sweet Spot% reads about 1.5 points high.** Stored launch angles are whole degrees, so both edges count in full. The
  cause is likely, not proven.
- **Average exit velocity on Trends includes bunts**, and Savant's does not. The stored pitches cannot separate them.
- **Winter only: a few percentiles lag Savant's small corrections.** Outs Above Average was one off for 6 of 225
  players. Rebuilding on every correction would add memory use to each restart, so I left it.
- **Compare percentiles differ from Savant's** by up to 16 points for Outs Above Average. The values themselves match.
  The site ranks qualified players only, which is probably why.

## 4. Pages and buttons

- **Career** (`bf9e6f7`): the summary box and the highlight on selected seasons show up. The box now says "Totals since
  2015" (`1804e7f`), because Verlander's 1,730 strikeouts looked like his whole career (3,560).
- **Games** (`8faaa50`): the date box works, and after 8 PM Eastern the page opens on tonight, not tomorrow.
- **Trends** (`9ca2026`)
  - Leaving the Pitch Type tab really clears the filter. It used to keep filtering without saying so.
  - "All" shows every season. It drew 26 of Skubal's 163 games.
- **Outings** (`4d296ec`): a link to a 2024 game opens that game, not the newest one.
- **Rosters** (`e229068`)
  - A trade survives a reload or a change of partner. Before, the outgoing player vanished and the incoming one
    appeared twice.
  - Picking up a card and letting go saves nothing. It used to freeze that team's roster until Reset.
  - Clicking two teams quickly can no longer save one team's roster under the other's name.
  - "Martin Perez" finds Martín Pérez.
- **Player page** (`a9af3fc`): a slow heat map for the last player is no longer drawn under the new one. The first
  player loads once instead of twice.
- **Stuff+, Tunneling+, Location+** (`6f1e7fb`): no mixed-up pitchers on quick clicks, links show the pitcher's name,
  and the tables fit a phone.
- **Failed requests** (`9821c4a` and the page commits): one plain sentence instead of "HTTP 500", an endless "Loading"
  or the previous player's numbers.
- **2015 pitcher pages** open (`07a9923`).
- **Probable pitchers** (`d848c7f`): each day shows its own recent starts. All seven days shared one day's list.
- **Small ones**: "31st" instead of "31th", labels for screen readers on search boxes and season menus, and handedness
  in recent searches.

## 5. Nightly jobs and the server

- **Weekly scores survive the nightly restart** (`c748fee`). They are saved next to the database. A failed rescore now
  sends an email.
- **Scoring fits the 1 GB server** (`a709bdf`)
  - Stuff+ needed about 1.1 GB at its peak and now needs about 360 MB. Tunneling+ needs about 520 MB, Location+ about 250 MB.
  - Same scores: compared with the stored files for one full season of each model, the largest difference was 0.
  - Measured on this laptop, not on the server. The rescore runs beside the site, so watch the first one in spring.
  - Tunneling+ builds the two tables it was missing, so 2027 works.
- **Failures are reported** (`2d77462`). A Savant outage used to count as "no new pitches". A stalled download could
  also hang the job forever, and it now gives up after three minutes without data.
- **Opening Day** (`6cb182d`): `/api/meta` asked for a column that does not exist, on that day only.
- **Eastern time** (`62c682e`): the server ran on UTC, so its "today" ended at 8 PM.
- **Box scores** (`3446a5c`, `369259d`): about 1/15 of the memory each, and at most 400 kept.
- **Rate limit** (`369259d`): it uses the address Fly reports. The old one could be faked by the visitor.
- **Weekly audit** (`cee6982`): no more false alarm about team stats in winter, when that step is off.
- **Visit log** (`369259d`): a locked database can no longer freeze every request.
- **Cache clearing** (`7c51bd0`): it could fail while a request was running.
- **Database copy script** (`cf078fa`): it notices a cut-short download and retries. A visit during the download no
  longer spoils it.

## 6. Efficiency and leftovers

- 13 unused functions, 6 constants and 13 imports removed (`d57a127`), plus unused page code and the handlers of a
  Refresh button that no longer exists (`89a29a7`).
- Outings, Career and the landing player no longer load their data twice.
- Stadium photos (up to 1 MB each) are kept by the browser and only downloaded again if they change.
- One shared set of page helpers replaces several copies.

| Slowest pages, on this laptop | First visit | Repeat |
|---|---|---|
| Tunneling+ report | 6.6 s | 0.01 s |
| Pitcher page | 5.8 s | 0.3 s |
| Batter page | 4.1 s | 0.2 s |
| Roster boards | 3.9 s | under 0.01 s |
| Stuff+ pitcher career | 3.2 s | not measured |
| Batter Trends | 1.0 s | 1.0 s (not cached) |

The nightly warm-up covers most first visits to the current season.

## 7. Playoff errors I left alone

You asked for no changes to the bracket, so these are only described. Both are in `analytics/playoffs.py`.

- **Series scores are backwards in 38 of 124 series.** The 2025 World Series reads Dodgers 3-4 Blue Jays, and the
  Dodgers won 4-3. The right winner is highlighted.
  - The teams are swapped to fit the drawing after the score is written. The fix is to reverse the score at the same
    moment (line 339, swaps from line 418). It would not touch the drawing or its styles.
- **The wild card list always marks three teams per league as in.**
  - There were two per league in 2015-2019 and 2021, so 12 teams are wrongly in (2021 Blue Jays and Reds, for example).
  - 2020 had more, so the Astros, Blue Jays, Marlins and Brewers are missing.
  - 2022 to 2026 are right. The fix is a number of spots per season (lines 198 and 218).

## 8. Decisions for you

1. **Fix the two playoff errors above?** I recommend yes. They are small and stay out of the drawing code.
2. **One Tunneling+ number.**
   - Career and Probable Pitchers use the older model. The player and Tunneling+ pages use pitch pairs.
   - They barely agree (correlation 0.25, up to 14 points apart). Skenes 2024 is 102 on one page and 99 on the other.
   - I recommend pitch pairs everywhere. The old model and its weekly run could then be deleted.
3. **Ohtani's pitching career.** Career only shows his hitting. It needs a pitcher/hitter switch, which I would show
   you first.
4. **Official games played.** Storing it for every season fixes Career G for hitters, and could carry official PA, K and
   BB too if you change your mind on those. It needs a one-time load into the live database.
5. **Colour contrast.** Some coloured text is hard to read: roster position tags (1.5 to 1), pitch type cells (1.7 to
   3.4) and plus-scores (2.1 to 2.7). The usual minimum is 4.5. This is a design change, so I would mock it up first.
6. **Files that look like leftovers.** I deleted none of them:
   - `C:Tempserver_8012.log`, the empty folder `mlb_data.db;C`, `_memtest_tmp/` (old logs)
   - `data/mlb.db` and `data/mlb_data.db` (both empty), `Archive/x.db`
   - `frontend/js/Archive/splits.js`, `frontend/img/Archive/`

## 9. Known risks, not fixed

- **No backup outside Fly has ever finished.** The one weekly run, on December 27, was interrupted at 113 MB of 4.4 GB.
  The next is January 3 at 4:30 AM, and it stops if the laptop is on battery. Fly's own daily snapshots are on, five
  are kept, and the newest was an hour old.
- **A crash at startup repeats without limit.** The only sign is an email every 30 minutes.
- **March 2027:** the Stuff+ page's season list ends at 2026, and the 2027 All-Star date is missing from
  `analytics/splits.py`.
- **AI news summaries never run on the live site.** The package they need is not installed there.
- **Keyboard use:** rows on Career, Prospects and Rosters only work with a mouse.
- **Five routes no page uses** (`/api/splits`, `/api/splits/pitch-types`, `/api/radar`,
  `/api/stuff-model/predictive-validity`, `/api/players/{id}/seasons`) and some likely unneeded database indexes.
- **Compare:** clearing a name from a search box leaves that player on screen.
- **Rosters at tablet width** (about 1100 to 1280 pixels): some cards overlap.
- **Python versions differ:** 3.14 on this laptop, 3.11 on the server.
- `lightgbm` has a published security notice about opening untrusted model files. The site only opens its own.

## 10. Tests

- **All 356 tests pass** on the finished code, including the slow ones and the ones that compare with MLB and Savant.
  New tests cover the failed refresh, the rescore, wOBA, automatic balls, tied teams and seasons without scores.
- **All 22 pages open** at computer, tablet and phone width with no script errors. Only the MLB bracket scrolls
  sideways below computer width, as before. Two pictures are missing at MLB's end (one prospect, one team logo).
- **Each page fix was tried in a real browser**, with slowed or failed requests where that was the problem.
- **The weekly rescore was run in full** for 2026 and finished without errors. Stuff+, Location+ and Deception+ came
  out identical to the files in this branch.
- **The 2026 stale-number audit is clean**, apart from the age of the test database copy.
- **Laptop temperature:** it peaked at 95 °C while the tests ran alongside your pitcher video job. My work was slowed
  to one thread twice, and was back to normal speed within about six minutes each time. Your job was not touched.

## 11. What was not checked

- The live site itself, a real phone, or browsers other than Chrome.
- Spring training and in-season playoff views, which are off until then.
- Left/right splits, heat maps, hit zones, similar players and news against a source.
- The projected lineups on Rosters, which are the site's own picks.
- Whether the first real Sunday rescore on the server behaves as it did here.

## 12. If you deploy this

- No Fly setting changes. The server's clock setting is part of the app.
- The site shows its closed page for about 17 minutes, as with any deploy.
- The first weekly rescore creates a `parquets` folder next to the database. Files there win over deployed ones, so
  after rescoring a season by hand, delete that season's file from it. `scheduled_processes.md` explains this.
- Two result files you may not expect to see changed: `diagnostics/deception_v2/deception_v2b_scores.parquet` (2026
  Deception+) and `parquets/tunneling_plus_v3_2026.parquet`.
- Left out on purpose, because they are not mine: your `.dockerignore` change, `diagnostics/closeout_blend/` and
  `tests/test_league_average_batter_row.py`.
