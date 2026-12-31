// Winter Playoffs page: the LIDOM round robin and final, then the Caribbean Series.
// The server decides when and which comes first (api/routers/winter_leagues.py).
// Uses the wl* helpers from winter-leagues.js.

function wpDate(day) {
  return new Date(`${day}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

function wpStage(kind, title, children) {
  return wlEl("div", `wp-stage ${kind}`, [wlEl("div", "wp-stage-title", title), wlEl("div", "wp-stage-body", children)]);
}

// Shapes from left to right: "flat" line, "fork" into two, "join" from two.
function wpLine(...shapes) {
  return wlEl("div", "wp-line", shapes.map((shape) => wlEl("i", shape)));
}

function wpTable(rows, qualifiers) {
  const head = ["", "Team", "W", "L", "GB", "Run Diff"];
  if (!rows.some((team) => team.wins)) qualifiers = rows.length; // no order yet, so no cut line
  return wlEl("table", "wp-table", [
    wlEl("thead", "", wlEl("tr", "", head.map((title) => wlEl("th", "", title)))),
    wlEl("tbody", "", rows.map((team, i) => wlEl(
      "tr", `${i >= qualifiers ? "out" : rows.length > qualifiers ? "in" : ""}${i === qualifiers - 1 && rows.length > qualifiers ? " cut" : ""}`, [
        wlEl("td", "", i + 1), wlEl("td", "wp-team", [wlLogo(team), team.name]),
        wlEl("td", "", team.wins), wlEl("td", "", team.losses),
        wlEl("td", "", team.games_back > 0 ? team.games_back.toFixed(1) : "-"),
        wlEl("td", "", team.run_diff > 0 ? `+${team.run_diff}` : team.run_diff),
      ]))),
  ]);
}

// sides: two of {team_id, name, won}, or {label} while the team isn't known yet.
function wpMatch(sides, score, note, live) {
  const match = wlEl("div", `wp-match${sides.every((s) => s.team_id) ? "" : " undecided"}`, sides.map((side) => (
    side.team_id
      ? wlEl("div", `wp-match-team${side.won ? " won" : ""}`, [wlLogo(side), wlEl("span", "", side.name), wlEl("b", "", score(side) ?? "")])
      : wlEl("div", "wp-match-team tbd", wlEl("span", "", side.label)))));
  return [match, wlEl("p", `wp-note${live ? " live" : ""}`, note)];
}

// A single knockout game; labels name who will fill each empty spot.
function wpGameMatch(game, labels) {
  const sides = [game.away, game.home].map((side, i) => ({ ...side, label: labels[i] }));
  const live = game.state === "live";
  return wpMatch(sides, (side) => side.score, live ? "Live" : wpDate(game.date), live);
}

function wpChampion(team) {
  return wpStage("champion", "Champion", wlEl("div", "wp-champion", team
    ? [wlEl("div", "wp-champion-slot", wlLogo(team)), team.name]
    : wlEl("div", "wp-champion-slot tbd", "Champion")));
}

// Small score cards under the bracket; label(game, i) is the line above the two teams.
function wpGames(title, games, label) {
  return wlEl("div", "", [wlEl("h2", "", title), wlEl("div", "wp-games", games.map((game, i) => (
    wlEl("div", "wp-game", [
      wlEl("div", "wp-game-date", `${label(game, i)}${game.state === "live" ? " · Live" : ""}`),
      ...[game.away, game.home].map((side) => wlEl("div", side.won ? "won" : "", [wlEl("span", "", side.name), wlEl("span", "", side.score ?? "")])),
    ]))))]);
}

// Dominican league: a round robin, then a final between its top two. The other leagues use a normal bracket.
function wpLidom(data) {
  const roundRobin = data.stage === "Round robin";
  const finalists = [0, 1].map((i) => data.finalists[i] || { label: roundRobin ? `Round robin ${i ? "2nd" : "1st"} place` : "Round robin top two" });
  const live = data.final_games.some((game) => game.state === "live");
  const nodes = [
    wlEl("p", "muted", roundRobin
      ? "Four teams play a round robin. The top two meet in a best-of-seven final."
      : "The regular season's top four play a round robin. Its top two meet in a best-of-seven final."),
    wlEl("div", "wp-flow", [
      wpStage("table", data.stage, wpTable(data.table, data.qualifiers)),
      wpLine("flat"),
      wpStage("round", "Final", wpMatch(finalists, (side) => side.wins, live ? "Live · Best of seven" : "Best of seven", live)),
      wpLine("flat"),
      wpChampion(data.finalists.find((team) => team.won)),
    ]),
  ];
  const games = data.final_games.filter((game) => game.away.team_id && game.home.team_id);
  if (games.length) nodes.push(wlEl("div", "wp-extra", wpGames("Final, game by game", games, (game, i) => `Game ${i + 1} · ${wpDate(game.date)}`)));
  const played = data.round_robin_games.filter((game) => game.state !== "scheduled").slice(-4).reverse();
  const next = data.round_robin_games.filter((game) => game.state === "scheduled").slice(0, 4);
  const lists = [["Latest round robin results", played], ["Next round robin games", next]].filter(([, list]) => list.length);
  if (lists.length) nodes.push(wlEl("div", "wp-extra", lists.map(([title, list]) => wpGames(title, list, (game) => wpDate(game.date)))));
  return nodes;
}

function wpCaribbean(data) {
  const place = (seed) => ({ 1: "1st place", 2: "2nd place", 3: "3rd place", 4: "4th place" }[seed] || "To be determined");
  const nodes = [
    wlEl("p", "muted", "Every team plays each other once. The top four reach the semifinals, and each round is a single game."),
    wlEl("div", "wp-flow", [
      wpStage("table", "Round robin", wpTable(data.table, data.qualifiers)),
      wpLine("flat", "fork"),
      wpStage("round", "Semifinals", data.semifinals.map((game) => (
        wlEl("div", "wp-half", wpGameMatch(game, [place(game.away.seed), place(game.home.seed)]))))),
      wpLine("join", "flat"),
      wpStage("round", "Final", data.final ? wpGameMatch(data.final, ["Semifinal winner", "Semifinal winner"]) : []),
      wpLine("flat"),
      wpChampion(data.final && [data.final.away, data.final.home].find((side) => side.won)),
    ]),
  ];
  if (data.third_place) {
    nodes.push(wlEl("div", "wp-extra", wlEl("div", "wp-third", [
      wlEl("h2", "", "Third-place game"), ...wpGameMatch(data.third_place, ["Semifinal loser", "Semifinal loser"])])));
  }
  return nodes;
}

async function loadWinterPlayoffs() {
  const mount = document.getElementById("winter-playoffs");
  setPageLoading(true);
  try {
    const data = await getJSON("/api/winter-leagues/playoffs");
    if (!data.active) {
      mount.replaceChildren(wlEl("p", "muted", "The winter leagues are back after the World Series."));
      return;
    }
    const views = [["lidom", "LIDOM", wpLidom], ["caribbean", "Caribbean Series", wpCaribbean]].filter(([key]) => data[key]);
    const body = wlEl("div");
    const tabs = wlEl("div", "toggle-group wl-standings-tabs");
    const open = (key) => views.forEach(([view, , draw], i) => {
      tabs.children[i].classList.toggle("active", view === key);
      if (view === key) body.replaceChildren(...draw(data[view]));
    });
    tabs.append(...views.map(([key, label]) => wlButton("", label, () => open(key))));
    mount.replaceChildren(tabs, body);
    open(data.current);
  } catch (err) {
    mount.replaceChildren(wlEl("p", "muted", "Winter results are not available right now. Please try again in a few minutes."));
  } finally {
    setPageLoading(false);
  }
}

loadWinterPlayoffs();
