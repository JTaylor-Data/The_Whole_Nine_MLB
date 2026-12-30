# Roster board and player ages

An offseason roster board page in the dashboard: field graphic with the
lineup, rotation/bullpen/bench, 40-man depth and IL, plus free agent and
trade panels with drag and drop. Edits stay in the visitor's browser.

## Roster board
- `api/routers/roster_board.py`: one router, reads existing tables
  (current 40-man rows, players, pitcher roles, WAR, Stuff+, birth dates).
  Results cached by `ttl_cache`.
- `frontend/roster-board.html`, `frontend/js/roster-board.js`,
  `frontend/css/roster-board.css`.
- The approved design is in `docs/methodology/archive/roster_board_mockup/`.

Unplug: delete the `roster_board` import and its `include_router` line in
`api/main.py`, the two `_roster_boards` lines in `api/warmup.py`, and the
"Rosters" line in `frontend/js/nav.js`.

## Moves tab
`pulls/daily/pull_team_moves.py` fills `team_moves` from the MLB transactions
feed, one request a night as its own step in `api/pull.py`. It re-reads the last
two weeks each time. The tab reads `/api/roster-board/teams/{id}/moves`.

## Player ages (shared, independent of the roster board)
- `pulls/daily/pull_birth_dates.py`: fills `player_birth_dates`. Only looks
  up players with no birth date stored, so after the first run it is one or
  two API calls. Runs as its own step in the nightly pull (`api/pull.py`).
- `analytics/ages.py`: `ages_for(conn, ids)` returns `{player_id: age}`.
  Returns nothing if the table doesn't exist yet, so pages just omit age.
- Used by the player page header (`api/routers/players.py`, `player-card.js`)
  and the roster board cards.
- Table also listed in `schema.sql`.

First run after merging (optional; the nightly run does it otherwise):

    python pulls/daily/pull_birth_dates.py

## Player card height and weight, and the year buttons
- `pulls/daily/pull_player_body.py`: fills `player_body` (inches, pounds and MLB debut year). Looks up only players with
  nothing stored; the weekly run also re-reads everyone on a roster, since weights change. Its own step
  in the nightly pull (`api/pull.py`).
- `analytics/player_body.py`: `body_for(conn, id)` gives `{"height": "6'7\"", "weight": 282}`, empty if
  nothing is stored. The player card header (`player-card.js`) leaves out whatever is missing.
- `/api/players/{id}/career-seasons?role=`: the seasons a player has pitch data in as that role. The
  player page's year buttons (`js/season-buttons.js`) show only those years: the two newest, then a
  third year with its own arrow that lists the older ones. The other pages keep `season-select.js`.

First run after merging (optional; the nightly run does it otherwise):

    python pulls/daily/pull_player_body.py
