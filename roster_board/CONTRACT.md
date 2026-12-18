# Roster Board — build contract

Speculative feature on branch `roster-board`. Nothing here may change how the
live dashboard behaves. Everything new lives under `roster_board/`. Existing
dashboard files (`api/`, `analytics/`, `pulls/`, `frontend/`, `config/`,
`fly.toml`, `Dockerfile`, `start.sh`, `requirements.txt`) are **read-only**:
import from them, never edit them.

The board must work two ways:
1. **Standalone:** `python -m roster_board.serve` serves the page and its JSON
   on 127.0.0.1 with no dashboard app running.
2. **Pluggable later:** one FastAPI `APIRouter` (`roster_board/api.py`) and
   one static page folder (`roster_board/web/`) that the dashboard could mount.
   Do not mount it now.

## Layout

```
roster_board/
  CONTRACT.md            this file
  mockup/                approved design (v3): template.html + data.json
  core/                  shared roster process (agent A)
    roster_core.py       builds every team's board from the DB
    free_agents.py       free-agent pool
    build.py             writes data/board.json; CLI entry
  moves/                 transactions feed (agent B)
    transactions.py      pulls + stores league moves, writes data/moves.json
  api.py                 APIRouter: GET /api/roster-board, /api/roster-board/moves
  serve.py               standalone server (static web/ + api router)
  web/                   the page (agent C)
    index.html  board.css  board.js
  data/                  generated JSON (gitignored)
  tests/                 pytest for core + moves
```

## Shared roster process (the key design rule)

`roster_core` is **the** source of "who is on each team and in what role".
It must not depend on the playoff roster page existing. It may *reuse*
helper logic from `analytics/playoffs.py` (`projected_roster` and its
helpers) by importing, but if the board needs different behaviour (5-man
rotation, current 40-man only) it wraps or re-implements locally rather than
editing `playoffs.py`. Later, the playoff page can be switched to read from
`roster_core` so both pages are fed by one process. Record in a short
`roster_board/core/README.md` exactly what a later switch-over would change.

### Data facts to respect
- `rosters` table never deletes rows: players who left stay with an old
  `pulled_at`. **Current** 40-man = rows whose `pulled_at` date equals the
  latest `pulled_at` date for that team and `roster_type='40Man'`.
- IL comes from 40-man `status_code` (`D7`, `D10`, `D15`, `D60`), not from
  `il_status` (that table is only filled by a manual yearly script).
- B/T from `players`. Stuff+ from `pitcher_model_scores` (latest season).
  WAR from the same helper the playoff page uses.
- Age needs birthdates: one batched MLB Stats API `people?personIds=` call
  (many ids per call), cached in a new table `rb_player_bio` created by
  roster_board code only. No other schema changes.
- Free agents: try the MLB Stats API free-agent list first; if it is empty or
  unreliable, fall back to "played in the latest season, on no current
  40-man", with `ex_team` = last team in `players`. Document which one won.

## board.json shape

```json
{
  "generated_at": "ISO time", "season": 2026,
  "teams": {
    "141": {
      "team_id": 141, "name": "Toronto Blue Jays", "abbr": "TOR",
      "lineup":   [Player + "slot": "C|1B|2B|3B|SS|LF|CF|RF|DH"],
      "rotation": [Player],      // up to 5, ordered
      "bullpen":  [Player],      // up to 8
      "bench":    [Player],      // up to 4
      "depth":    [Player],      // rest of current 40-man, healthy
      "il":       [Player]       // 40-man players with D* status
    }
  },
  "free_agents": [Player + "ex_team_id", "ex_abbr"]
}
```

`Player` = `{player_id, name, position, bats, throws, age, war, stuff_plus,
status_code}`; unknown values are `null`.

## moves.json shape

```json
{"generated_at": "...", "moves": [{"date": "YYYY-MM-DD", "team_id": 141,
  "player_id": 123, "type_code": "SFA", "description": "Toronto Blue Jays signed ..."}]}
```
Last 14 days, league-wide, from the Stats API transactions endpoint.

## Front end rules (from Josh)
- Matches the v3 mockup: site palette, secondary colours (bark / bark-tint /
  cream) used for structure, colour kept minimal (only metric dots, logos).
- The **field graphic is the biggest thing on screen**; staff column beside
  it, free agents / trade / moves rail on the right.
- Drag and drop everywhere, motion muted (≈1 px lift, soft shadow, dashed
  bark outline on targets, no bounce).
- Prominent **Reset** button; edits persist in `localStorage` per team.
- Team logos used generously (header, field watermark, origin-team badge on
  every card from another team, partner header).
- No service time, no save-as-image.
- No new runtime dependencies for the dashboard; the page is vanilla JS.

## Machine limits
The live box is a 1 GB shared-cpu Fly machine. The build step must be cheap:
one pass over the DB, a handful of API calls, small JSON out. No per-visitor
server work beyond serving cached JSON.

## Done means
- `python -m roster_board.core.build` and `python -m roster_board.moves.transactions`
  run against a copy of `mlb_data.db` and write `data/*.json`.
- `pytest roster_board/tests` passes.
- `python -m roster_board.serve` shows the working board.
- Each piece committed on `roster-board` with a clear message.
