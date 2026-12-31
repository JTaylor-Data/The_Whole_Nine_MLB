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
      const stuff = load(["js/url-state.js", "js/stuff-model.js"], fail);
      const menu = stuff.document.getElementById("sp-lookup-season");
      const wrap = stuff.document.getElementById("sp-lookup-season-wrap");
      Object.assign(menu, { innerHTML: "<option>2025</option>", onchange: () => {} });
      menu.dataset.pitcher = "1";
      await stuff.loadPitcherLookup(2, 2025, "Next Pitcher", {});
      assert.deepStrictEqual([menu.innerHTML, menu.onchange, wrap.style.display], ["", null, "none"]);

      const dc = load(["js/url-state.js", "js/deception-model.js"], { ...fail, getLatestSeason: () => new Promise(() => {}) });
      const sel = dc.document.getElementById("dc-pitcher-season-sel");
      sel.parentElement = element();
      Object.assign(sel, { innerHTML: "<option>2025</option>", onchange: () => {} });
      await dc.selectPitcher(2);
      assert.deepStrictEqual([sel.innerHTML, sel.onchange, sel.parentElement.style.display], ["", null, "none"]);
    """)


TRENDS = """
  const c = load(["js/api.js", "js/url-state.js", "js/trends.js"]);
  const el = (id) => c.document.getElementById(id);
"""


def test_trends_line_colours_stay_distinct_after_a_removal():
    run_js(TRENDS + """
      c.buildMetricGrid = c.renderChart = () => {};
      c._trendsMetrics = ["a", "b", "c"].map((key) => ({ key, label: key, unit: "%" }));
      c.run('toggleDisplay("a"); toggleDisplay("b"); toggleDisplay("a"); toggleDisplay("c")');
      assert.equal(new Set(c.run("state.activeDisplays.map((d) => d.color)")).size, 2);
    """)


def test_trends_says_when_a_season_has_no_data():
    run_js(TRENDS + """
      c.run('state.data = { games: [], metrics: [] }; state.season = "2024"; state.playerName = "A"; renderChart()');
      assert.match(el("chart-mount").innerHTML, /No data for this player in 2024/);
    """)


def test_career_totals_clear_while_the_next_player_loads():
    run_js("""
      const c = load(["js/api.js", "js/url-state.js", "js/career.js"], { fetch: () => new Promise(() => {}) });
      const el = (id) => c.document.getElementById(id);
      el("career-summary").style.display = "block";
      c.run("careerState.playerId = 2; renderCareer()");
      assert.equal(el("career-summary").style.display, "none");
    """)


def test_failed_leaderboard_does_not_stop_the_model_pages():
    run_js("""
      const fail = { getJSON: () => Promise.reject(new Error("down")), LOAD_ERROR: "failed", console: { error() {} } };
      const tn = load(["js/url-state.js", "js/tunneling-model.js"], fail);
      await tn.loadReport(2026);
      assert.match(tn.document.getElementById("tn-top-table").innerHTML, /failed/);

      const dc = load(["js/url-state.js", "js/deception-model.js"], { ...fail, getLatestSeason: () => new Promise(() => {}) });
      assert.equal(await dc.showLeaderboard(2026), null);
      assert.match(dc.document.getElementById("dc-lb-top").innerHTML, /failed/);
    """)


def test_trends_chart_is_drawn_at_the_width_it_gets_on_a_phone():
    run_js(TRENDS + """
      const games = [{ game_date: "2026-04-01", v: 1 }, { game_date: "2026-05-01", v: 2 }];
      const shown = [{ key: "v", label: "V", unit: "", decimals: 1 }];
      const draw = (width) => { el("chart-mount").clientWidth = width; return c.buildChart(games, shown, "career", null, false, false); };
      assert.match(draw(300), /viewBox="0 0 300 300"/);
      assert.match(draw(1200), /viewBox="0 0 720 300"/);
      assert.match(draw(300), /role="img" aria-label="Line chart of V by game/);
    """)


def test_player_search_tells_screen_readers_when_its_list_is_open():
    run_js("""
      const c = load(["js/player-search.js"]);
      const input = element(), list = Object.assign(element(), { id: "drop" });
      c.createPlayerSearch(input, list, () => {});
      assert.deepStrictEqual([input.attrs.role, input.attrs["aria-controls"], input.attrs["aria-expanded"], list.attrs.role],
        ["combobox", "drop", "false", "listbox"]);
      input.listeners.focus();
      assert.equal(input.attrs["aria-expanded"], "true");
      input.listeners.keydown({ key: "Escape" });
      assert.equal(input.attrs["aria-expanded"], "false");
    """)


def test_address_keeps_other_values_and_only_adds_history_when_something_changes():
    run_js("""
      const calls = [], location = { search: "?season=2025", pathname: "/c.html" };
      const history = Object.fromEntries(["pushState", "replaceState"].map((kind) =>
        [kind, (s, t, url) => { calls.push([kind, url]); location.search = url.slice(url.indexOf("?")); }]));
      const c = load(["js/url-state.js"], { location, history });
      c.setParams({ player_id: 5, split: null }, true);
      c.setParams({ player_id: 5 }, true);
      c.setParam("season", 2024);
      assert.deepStrictEqual(calls, [["pushState", "/c.html?season=2025&player_id=5"],
        ["replaceState", "/c.html?season=2024&player_id=5"]]);
    """)


def test_trends_restores_the_metrics_named_in_the_address():
    run_js("""
      const c = load(["js/api.js", "js/url-state.js", "js/trends.js"]);
      const metrics = [["a", "%"], ["b", "mph"], ["c", "%"]].map(([key, unit]) => ({ key, unit, label: key, category: "Process" }));
      c.showMetrics({ metrics }, ["a", "gone", "b", "c"]);
      assert.deepStrictEqual([...c.run("state.activeDisplays.map((d) => d.key)")], ["a", "c"]);
      assert.equal(c.run("state.activeCat"), "Process");
    """)


def test_a_new_seasons_empty_leaderboards_say_so():
    run_js("""
      const tun = load(["js/url-state.js", "js/tunneling-model.js"], { getJSON: () => new Promise(() => {}) });
      assert.match(tun.leaderboardRows([]), /No qualified pitchers/);

      const stuff = load(["js/url-state.js", "js/stuff-model.js"], { getJSON: async () => ({ top: [], bottom: [] }) });
      await stuff.loadPitchTypeLeaderboard(2027, "FF", 10, {});
      assert.strictEqual(stuff.document.getElementById("sp-pt-lb-top-title").textContent, "Top 10, Four-seam (FF)");
    """)
