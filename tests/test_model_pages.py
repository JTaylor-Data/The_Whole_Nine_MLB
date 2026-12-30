"""Compare, Trends, Career, the model pages and player search. No server, network or database file:
the JavaScript runs in node (tests/js_harness.js)."""
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pandas as pd
import pytest

from api.routers import analysis

TESTS = Path(__file__).resolve().parent


def run_js(body):
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    script = 'const assert = require("assert"); const { load, element } = require("./js_harness.js");\n'
    script += "(async () => {" + body + "})().catch((e) => { console.error(e); process.exit(1); });"
    done = subprocess.run(["node", "-"], input=script, cwd=TESTS, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr


def test_compare_tells_not_playing_from_not_qualifying(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE players (player_id INTEGER, name TEXT, team_id TEXT);
        CREATE TABLE games (game_id INTEGER, home_team TEXT, away_team TEXT);
        CREATE TABLE pitches (game_id INTEGER, season INTEGER, pitcher_id INTEGER, batter_id INTEGER, inning_topbot TEXT);
        INSERT INTO players VALUES (1, 'Played A Bit', '141'), (2, 'Sat Out', '141');
        INSERT INTO games VALUES (10, '141', '147');
        INSERT INTO pitches VALUES (10, 2025, 99, 1, 'Bot');
    """)
    monkeypatch.setattr(analysis, "_batter_pool", lambda *a: pd.DataFrame())
    data = analysis.compare_players(1, 2, role="batter", split="ALL", season=2025, conn=conn)
    assert [(p["played"], p["qualified"]) for p in data["players"]] == [(True, False), (False, False)]

    run_js("""
      const c = load(["js/compare.js"], {
        createSeasonSelect: () => ({ load: () => new Promise(() => {}) }), createPlayerSearch: () => null,
      });
      assert.equal(c.noBarsText({ played: false }, "batter", 2025), "This player didn't bat in 2025.");
      assert.equal(c.noBarsText({ played: false }, "pitcher", 2025), "This player didn't pitch in 2025.");
      assert.match(c.noBarsText({ played: true }, "batter", 2025), /didn't get enough PAs/);
    """)


def test_failed_lookup_drops_the_previous_pitchers_season_menu():
    run_js("""
      const fail = { getJSON: () => Promise.reject(new Error("no data")) };
      const stuff = load(["js/stuff-model.js"], fail);
      const menu = stuff.document.getElementById("sp-lookup-season");
      const wrap = stuff.document.getElementById("sp-lookup-season-wrap");
      Object.assign(menu, { innerHTML: "<option>2025</option>", onchange: () => {} });
      menu.dataset.pitcher = "1";
      await stuff.loadPitcherLookup(2, 2025, "Next Pitcher", {});
      assert.deepStrictEqual([menu.innerHTML, menu.onchange, wrap.style.display], ["", null, "none"]);

      const dc = load(["js/deception-model.js"], { ...fail, getLatestSeason: () => new Promise(() => {}) });
      const sel = dc.document.getElementById("dc-pitcher-season-sel");
      sel.parentElement = element();
      Object.assign(sel, { innerHTML: "<option>2025</option>", onchange: () => {} });
      await dc.selectPitcher(2);
      assert.deepStrictEqual([sel.innerHTML, sel.onchange, sel.parentElement.style.display], ["", null, "none"]);
    """)
