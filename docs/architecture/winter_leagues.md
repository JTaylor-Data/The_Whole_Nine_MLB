# Winter leagues on Games, Top Performers, Standings and Playoffs

In the offseason the Games tab shows scores and box scores from the Dominican
(LIDOM), Venezuelan (LVBP) and Mexican Pacific (LMP) leagues. The rest of the
year it is the Probable Pitchers page, unchanged. Top Performers switches on the
same dates to a top 10 of hitters and pitchers together, with tabs for all leagues
or one. Standings gains tabs for each league, Puerto Rico and, once it starts, the
Caribbean Series; the MLB standings stay as the first tab. Playoffs gains a Winter
Leagues sub-tab with the LIDOM round robin and final, and the Caribbean Series. It is
a page of its own and shares no code with the MLB bracket.

## When it is on
From the day after the World Series ends until two weeks before Opening Day
(America/Toronto dates). For this winter: Oct 29, 2026 to Mar 9, 2027, with
the MLB page back on Mar 10. Both dates come from the Stats API `seasons`
endpoint. If a lookup fails, or a date isn't published yet, that end falls back
to Nov 5 or Mar 10. April to September is always off, with no lookup.
The window comes from the season clock (`config/season_calendar.py`).

## How it works
- `api/routers/winter_leagues.py`: everything is fetched live from the Stats API
  (`sportId=17`, league ids 131, 135, 132). No tables, no nightly step.
  - `GET /api/winter-leagues`: on or off, date range, dates that have games
  - `GET /api/winter-leagues/games?date=YYYY-MM-DD`: one day's games
  - `GET /api/winter-leagues/games/{game_pk}?date=YYYY-MM-DD`: box score, only for
    a game played on that date in these leagues
  - `GET /api/winter-leagues/top-performers?date=YYYY-MM-DD`: top 10 overall and per
    league from finished games, scored by the same functions as the MLB page
    (`api/routers/top_performers.py`). Kept 6 hours, rebuilt when another game ends.
  - `GET /api/winter-leagues/standings`: every league's table, kept 10 minutes. The
    January round robins of LIDOM and LVBP are added up from game results, because
    MLB's own table for that stage is unreliable.
  - `GET /api/winter-leagues/playoffs`: LIDOM (regular season race until the round robin is
    scheduled, then its table and games, plus the best-of-seven final) and the Caribbean Series (table,
    semifinals, finals). Kept 10 minutes. `current` says which one to open first. Unknown
    teams have `team_id` null.
- Scores and box scores are cached for 60 seconds, at most 40 of each. Requests
  time out after 6 seconds, and after a failure no request is sent for 30 seconds
  so an MLB outage can't tie up the server. The page then says so.
- `frontend/js/winter-leagues.js`, `frontend/css/winter-leagues.css`.
  `probable-pitchers.js` calls `showWinterLeagues()` first and loads the MLB view
  only if it returns false. `frontend/js/winter-top-performers.js` does the same for
  `top-performers.js` with `showWinterPerformers()`,
  and `frontend/js/winter-standings.js` adds the tabs to `standings.js`.
- `frontend/winter-playoffs.html` with its own js and css. `nav.js` shows its sub-tab only
  while the winter view is on. The projected playoff Rosters sub-tab uses the same switch:
  it shows from August 1 until the winter view starts.
- Player names link to the player page only if the player is in `players`.
- Logos come from `midfield.mlbstatic.com` (small PNGs; listed in the CSP in
  `api/main.py`). The usual `team-logos` SVGs are over 1 MB for some teams, and
  clicking one opens the MLB team card.

## Unplug
1. `api/main.py`: delete the `winter_leagues` import and `include_router` lines.
2. `frontend/js/probable-pitchers.js`: delete the `showWinterLeagues()` line.
3. `frontend/probable-pitchers.html`: delete the `winter-leagues` css and js tags,
   and bump `?v=` on `probable-pitchers.js`.
4. `frontend/js/top-performers.js`: delete the `showWinterPerformers()` line.
5. `frontend/top-performers.html`: delete the three winter css and js tags, and bump
   `?v=` on `top-performers.js`.
6. `frontend/js/standings.js`: delete the `showWinterStandings()` line.
7. `frontend/standings.html`: delete the three winter css and js tags, and bump
   `?v=` on `standings.js`.
8. `frontend/js/nav.js`: delete the Winter Leagues entry, then delete `frontend/winter-playoffs.html`.
   The Rosters entry's `when` reads the same endpoint, so delete that and the code that
   handles it too.

Then the router, its js/css and `tests/test_winter_leagues.py` can be deleted.
