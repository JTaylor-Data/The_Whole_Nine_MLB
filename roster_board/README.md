# Roster board (branch `roster-board`)

An offseason roster board page in the dashboard: field graphic with the
lineup, rotation/bullpen/bench, 40-man depth and IL, plus free agent and
trade panels with drag and drop. Edits stay in the visitor's browser.

Pieces:
- `api/routers/roster_board.py`: one router, reads existing tables only
  (current 40-man rows, players, pitcher roles, WAR, Stuff+). No new tables
  or nightly steps; results cached by `ttl_cache`.
- `frontend/roster-board.html`, `frontend/js/roster-board.js`,
  `frontend/css/roster-board.css`.

Unplug: delete the `roster_board` import and its `include_router` line in
`api/main.py`, and the "Roster Board" line in `frontend/js/nav.js`.

`mockup/` holds the approved design reference.
