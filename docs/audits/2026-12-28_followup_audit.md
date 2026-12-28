# Follow-up audit, December 28 2026 (afternoon)

Branch `audit-fixes-2`, started from `ba1e82b` (release 64, live). Nothing here is merged, pushed or deployed.
It covers four things: the errors left over from last night's audit, every number, every automated process, and
memory on the Fly machine. The live site was not opened; the server was only read.

## 1. The short version

**Worst problems found, all fixed on this branch**
- **38 of 124 playoff series had their score backwards**, including the 2025 World Series.
- **The wild card list was wrong before 2022**, when fewer teams got in.
- **Opening Day 2027 would have been half empty.** The site would have switched to 2027 a day before its team stats,
  season stats and player search were loaded.
- **The last Sunday's games of a season would never have been scored** by Stuff+, Location+ and Deception+.
- **A weekly job lost to a deploy or a failed night waited a whole week**, with no email.
- **Tunneling+ was two different numbers.** Career and Probable Pitchers used an older model.
- **One step re-read the whole season to build a 30-row table**, the largest memory spike of the start-up that I found.

- **Pitch usage did not add up to 100%**, by more than 1% for over a third of pitchers in 2017.

**Needs you**: section 7.

## 2. Errors fixed

- **Playoffs** (`92d7437`)
  - Series scores now follow the teams. All 124 series from 2015 to 2026 agree with the marked winner.
  - Wild cards: two per league through 2021 (five in 2020), three since. Ties use MLB's second rule, division record.
  - The bracket drawing and its styles were not touched. Its footnote about byes is only true from 2022.
- **One Tunneling+ number** (`40a06b5`)
  - The pitch-pair score is used everywhere. The older model, its score files and its weekly scoring are deleted (47 MB).
  - In 40 pitchers checked: 106 blank Career seasons are filled, 9 went blank, and the rest moved 3.2 points on
    average, 11 at most.
  - Fewer pitchers have a score, because the pair score needs two pitch types thrown 100+ times each: 526 in 2026,
    down from 720.
  - The 3D tunnel viewer still shows its own older version.
- **Games played and doubleheaders** (`c355748`)
  - Hitters' G is MLB's official number, which counts pinch running and defence. 65 hitters checked, no differences
    (Ohtani 2018: 114, was 104).
  - Doubleheader games are in the order they were played. Last 10 now matches MLB for all 360 team seasons.
  - Needs a one-time load on the live server (section 7). Until then the pages show what they show today.
  - One known exception: a 2021 game suspended in July and finished in September sorts first on its day.
- **Pages** (`b1005b7`)
  - Compare: emptying a search box removes that player.
  - Keyboard: rows and cards on Career, Prospects, Rosters and Deception+ work with Tab, Enter and Space.
  - Rosters: shortstop and second base no longer overlap in windows 1101 to 1270 pixels wide.
  - Career: the green and red of good and bad scores show again.
  - Prospects and Top Performers: clearing the date no longer breaks the page.
  - Season lists end at the current season by themselves, and the 2027 All-Star date is in.
- **Archetype notes** (`Burner`, `Glove Guy`) quoted cutoffs the rules don't use. The notes were corrected, not the rules.

## 3. Automated processes

The real scheduler and pull code was run on a simulated clock for every night from December 28 2026 to March 31 2028,
then again after the fixes, with a missed Sunday and a failed night added.

| Process | When | Verdict |
|---|---|---|
| Nightly pull, restart, warm-up | 4 AM Toronto, every night | Fires every night, both clock changes included |
| Pitches, players, games, search list | Daily in season, Mondays otherwise | Fires; Opening Night fixed |
| Team stats, remaining schedule | Daily in season | Fires; Opening Night fixed |
| Season stats | Daily in season, Mondays in winter | Fires; short answers no longer overwrite |
| Upcoming schedule and starters | Daily, spring to October | Fires; moved games now get their new date |
| Injured list | Daily in spring and season | Fires; an empty answer in season no longer wipes it |
| Rosters, news, moves, birth dates, sizes | Daily | Fires; a news failure is now reported |
| Awards | Daily in season and to December 15 | Fires |
| Prospects | Mondays | Fires; a missed Monday is now made up the next night |
| Model rescore | Sundays in season, site closed | 27 Sundays, the first night and the last night of 2027 |
| Source audit | Daily in season, Mondays otherwise | Fires; one that is killed part-way is now reported |
| Tunneling+ pairs | After new pitches | Fires; a failure is now emailed |
| Season change, year-turn emails | Once a year each | Each fires once |
| "Back by" screen | While refreshing | Fixed: it could lift early if a start-up refresh was still running |
| Visit email | 7 AM | Works (yesterday's arrived) |
| Laptop copy of the database | Sundays 4:30 AM | **Has never finished yet.** Next try January 3; needs the laptop on and plugged in |

Commit `77f1aec`. Also fixed there: a failed night now rebuilds the pages from the stored data instead of leaving them
cold, March game times were an hour late, and rosters ask for today's year (last season's year returned last season's
roster in a test with 2025).

**By hand before Opening Day, March 24 2027:** rebuild the two past-season files so 2026 is in them
(`tools/precompute_career_aggregates.py`, `tools/precompute_past_season_pitcher_page.py`), or 2026 pages will be slow.

## 4. Numbers

Not every number on the site was compared one by one. Each type of number was compared for all players where the source
gives a full table, and on random samples where it has to be asked player by player.

**Wrong, and fixed** (`bd6eb29`)
- **Pitch usage did not add up to 100%.** Pitches MLB never labelled were counted in the total. In 2017, 205 of 553
  pitchers were off by more than 1%. Kershaw 2017: fastball 45.1%, now 46.4%, the same as Savant.
- **Location+ page, 2020.** It asked for 300 pitches in the 60-game season; every other page asks for 111. All six
  pitchers checked were different or missing there. All six now agree.

**Checked against MLB or Savant**

| Page | Compared | Result |
|---|---|---|
| Standings | 360 team seasons, 9 columns | Match, except last 30 for four 2016 teams (one game each) |
| Career | 411 seasons, 60 players | wOBA, HR, IP, ERA, starts and pitcher K all match. A few PA, K or BB totals are one or two off |
| Hitters' games played | 187 seasons, 40 hitters | All match |
| Player page and Compare percentiles | 7,265 player seasons | Exit velocity, K%, BB%, whiff, chase, zone, sprint speed, xFIP, arm strength match |
| Outing page | 40 starts, 15 numbers each, 2020-2026 | All match |
| Trends | 3,365 games, 40 players | K, BB, PA and pitch counts all match |
| Playoff rosters | 51 hitters, 4 teams | PA, HR and OPS match, except one hitter who is one PA short |
| Playoff series | 124 series | Scores agree with the winners |

**Checked between pages**

| Number | Compared | Result |
|---|---|---|
| Probable Pitchers scores against the player page | 40 pitchers, 4 scores each | Match after rounding |
| Stuff+, Tunneling+, Deception+, Location+ across pages | 25 pitcher seasons | Match, apart from Location+ 2020 above |
| 2026 WAR on player page, Career and Rosters | 30 players | 29 match. Ohtani differs on purpose: Rosters adds his hitting and pitching |

**Small differences left as they are**
- xwOBA: 229 of 7,265 seasons are off by more than .0015, at most .008.
- Bat speed: 156 of 1,006 are off by more than 0.1 mph, at most 1.5. We work it out ourselves.
- Trends exit velocity runs up to 1.3 mph under the player page for hitters who bunt. Savant leaves bunts out, and our
  database does not mark bunt hits. Trends barrel % uses a formula, so it can be about a point off.
- Savant relabels some pitches later. In 32 player seasons, 50 pitches have a newer label there.
- Before 2017, intentional balls show as a pitch type, "IN", in hitters' pitch tables.

**Not checked**: pitchers' lines on playoff rosters, WAR on other pages before 2026, prospects, winter league numbers,
and figures typed by hand into the model pages and articles.

## 5. The Fly machine

**How much is free** (Fly's own readings every 5 minutes, about two weeks; 965 MB in total, no swap)

| | Free memory |
|---|---|
| Typical (median) | 371 MB |
| Low end (1 reading in 20 is below this) | 300 MB |
| Lowest | 45 MB, December 20 at 12:45 AM |

- The lows come from restarts, deploys and the warm-up after them, not from visitors. The app uses about 378 MB at rest
  and reached 748 MB during today's warm-up. It has not run out of memory since that restart.
- Disk: 4.2 of 15 GB used.

**What uses it, and what changed**

| | Before | Now |
|---|---|---|
| App just started | 211 MB | 138 MB |
| With the score tables loaded | 272 MB | 191 MB |
| Tunneling+ table, extra at its peak | about 440 MB | under 10 MB |

- The first two rows are measured on Linux, the third on Windows. The live machine has not been measured with this version.
- **About 80 MB less at all times** (`6b3ade6`): the scoring library and what it brings along now load only when
  something is scored, which on the server is the Sunday rescore, in its own process.
- **The Tunneling+ table** reads saved totals instead of 700,000 pitches (`40a06b5`).
- Tried and left out: a different memory manager for reading score files (6 MB).
- Only about 70 MB is cached results. The rest is Python and its libraries, so further savings would be small.

**Shorter closures, for free (not done, needs your OK).** A deploy closes the site for about 17 minutes because it
pulls all data again, unless the last pull was under 2 hours ago; then it takes about 4. The data only changes
overnight, so raising that limit to 20 hours would make nearly every deploy a 4-minute closure.

## 6. Tests

- All 389 tests pass, run in parts. One failed in the first full run: it looked for the Tunneling+ pair table in the
  project folder, while the update writes it next to the database. The test was corrected and passes (`2f2b787`).
- Every page was opened at 1440 and 375 pixels wide with no script errors. The only failed loads were player photos and
  team logos MLB does not have.
- Laptop temperature peaked at 99 C during the tests. A guard slowed the work down each time it got hot.

## 7. Needs you

1. **Merge and deploy** this branch, with the one-time load on the live server (24 requests to MLB, about 40 seconds,
   then a restart so the pages pick it up).
2. **Attack Direction** (done: the page now uses Savant's, and shows it from 2023 on, like the other three gauges) on batter
   pages was not Savant's number. It showed where a batter's hits landed. The real one is in
   the database from 2023.
   - 914 of 1,006 batter seasons differ by more than a degree. In 2025, Juan Soto shows -7.4 (pull); Savant's method
     gives +3.8.
   - Switching would change the label ("Pull-Side Pop", "Spray Hitter", "Gets It Deep") for about 4 in 10 batters.
     The other way out is to keep the number and rename the gauge.
3. **The 20-hour limit** for deploys (section 5). Done differently: a start of the app pulls only when the last 4 AM run
   is missing.

Smaller things I left alone:
- First-pitch strike % is not exactly Savant's: the largest gap is 2 points in 2016 and 1.2 since 2017. We leave
  intentional walks out of the count. Counting them matches 2016 exactly, but makes every season from 2019 on worse. I did
  not find what Savant does since 2017.
- The archetype badge divides expected average by plate appearances instead of at-bats. Fixing it changes 44 of 1,006
  labels (Trout 2023: "Three True Outcomes" to "5-Tool"). It needs the same rebuild of saved files as item 2, so they
  belong together.
- Text contrast in a few places is a design change and needs a mockup.
- News summaries have never run on the server: there is no key for them, so the feed's own text is used.
