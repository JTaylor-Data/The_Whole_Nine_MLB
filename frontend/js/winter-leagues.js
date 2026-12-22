// Winter league scores on the Games tab during the offseason. The server
// decides when (see api/routers/winter_leagues.py); probable-pitchers.js calls
// showWinterLeagues() first and only loads the MLB view if it returns false.
// All text from the API goes in through textContent.

const WL_BATTING = [["AB", "atBats"], ["R", "runs"], ["H", "hits"], ["RBI", "rbi"], ["BB", "baseOnBalls"],
  ["SO", "strikeOuts"], ["HR", "homeRuns"], ["OPS", "season"]];
const WL_PITCHING = [["IP", "inningsPitched"], ["H", "hits"], ["R", "runs"], ["ER", "earnedRuns"],
  ["BB", "baseOnBalls"], ["SO", "strikeOuts"], ["HR", "homeRuns"], ["ERA", "season"]];

let wlBase = "/api/winter-leagues"; // spring-games.js points this at /api/spring-games
let wlSeason = null; // the status response of wlBase
let wlLoad = null;   // this page's loader for one day
let wlEmptyText = "No LIDOM, LVBP or LMP games on this date.";

function wlEl(tag, className, children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...[].concat(children ?? []).map((c) => (c instanceof Node ? c : String(c))));
  return node;
}

function wlButton(className, children, onClick) {
  const btn = wlEl("button", className, children);
  btn.type = "button";
  btn.addEventListener("click", onClick);
  return btn;
}

// Small PNG logos: the team-logos SVGs the MLB pages use run past 1 MB for some
// of these teams, and that address would also open the MLB team card on click.
function wlLogo(team) {
  const img = wlEl("img", "wl-logo");
  img.src = `https://midfield.mlbstatic.com/v1/team/${encodeURIComponent(team.team_id)}/spots/72`;
  img.alt = "";
  img.addEventListener("error", () => { img.style.visibility = "hidden"; });
  return img;
}

function wlTable(head, rows) {
  const table = wlEl("table", "data-table wl-table", [
    wlEl("thead", "", wlEl("tr", "", head.map((h) => wlEl("th", "", h)))),
    wlEl("tbody", "", rows),
  ]);
  return wlEl("div", "wl-table-scroll", table);
}

function wlLineScore(game) {
  const innings = Math.max(9, game.away.innings.length);
  const numbers = Array.from({ length: innings }, (_, i) => i + 1);
  const row = (team) => wlEl("tr", "", [
    wlEl("td", "wl-name", team.abbr || team.name),
    ...numbers.map((n) => {
      // The home half that was never needed is blank in the feed
      const skipped = game.state === "final" && n <= game.away.innings.length;
      return wlEl("td", "", team.innings[n - 1] ?? (skipped ? "x" : ""));
    }),
    ...["runs", "hits", "errors"].map((k) => wlEl("td", "wl-total", team[k] ?? "")),
  ]);
  return wlTable(["", ...numbers, "R", "H", "E"], [row(game.away), row(game.home)]);
}

function wlPlayerTable(label, players, columns, role) {
  const rows = players.map((p) => {
    let name = p.name;
    if (p.player_id) {
      name = wlEl("a", "", p.name);
      name.href = `index.html?player_id=${p.player_id}&role=${role}`;
    }
    const cell = wlEl("td", p.substitute ? "wl-name wl-sub" : "wl-name", name);
    // Batting notes are footnote markers ("a-"); pitching notes are "(W, 3-1)"
    const extra = role === "batter" ? p.position : p.note;
    if (extra) cell.append(" ", wlEl("span", "muted", extra));
    return wlEl("tr", "", [cell, ...columns.map(([, key]) => wlEl("td", "", p[key] ?? "-"))]);
  });
  return wlTable([label, ...columns.map(([title]) => title)], rows);
}

function wlBoxScore(game, box) {
  const side = (key) => wlEl("div", "wl-box-team", [
    wlEl("h3", "", game[key].name),
    wlPlayerTable("Batting", box[key].batting, WL_BATTING, "batter"),
    wlPlayerTable("Pitching", box[key].pitching, WL_PITCHING, "pitcher"),
  ]);
  return [wlLineScore(game), wlEl("div", "wl-box-teams", [side("away"), side("home")])];
}

async function wlToggleBox(game, day, card, header) {
  const open = card.classList.toggle("open");
  header.setAttribute("aria-expanded", open);
  const existing = card.querySelector(".wl-box");
  if (existing) {
    existing.hidden = !open;
    return;
  }
  const body = wlEl("div", "wl-box", wlEl("div", "muted", "Loading box score..."));
  card.append(body);
  try {
    body.replaceChildren(...wlBoxScore(game, await getJSON(`${wlBase}/games/${game.game_pk}?date=${day}`)));
  } catch (err) {
    body.remove(); // so the next click tries again
    card.classList.remove("open");
    header.setAttribute("aria-expanded", "false");
    if (!card.querySelector(".wl-error")) {
      card.append(wlEl("div", "wl-error muted", "Couldn't load this box score. Try again in a minute."));
    }
    return;
  }
  card.querySelector(".wl-error")?.remove();
}

function wlGameCard(game, day) {
  const played = game.state === "live" || game.state === "final";
  const teamRow = (team, opponent) => {
    const won = game.state === "final" && team.runs > opponent.runs;
    return wlEl("span", `wl-team${won ? " won" : ""}`, [
      wlLogo(team), wlEl("span", "wl-team-name", team.name),
      wlEl("span", "wl-score", played ? team.runs ?? "" : ""),
    ]);
  };
  const details = [game.round, game.game_number && `Game ${game.game_number}`, game.venue].filter(Boolean).join(" · ");
  const content = [
    wlEl("span", "wl-card-top", [
      wlEl("span", "wl-league", game.league), wlEl("span", `wl-status ${game.state}`, game.status),
    ]),
    teamRow(game.away, game.home),
    teamRow(game.home, game.away),
    wlEl("span", "wl-card-foot", [wlEl("span", "", details), wlEl("span", "wl-toggle", played ? "Box score" : "")]),
  ];
  const card = wlEl("div", "wl-card");
  if (played) {
    const header = wlButton("wl-card-main", content, () => wlToggleBox(game, day, card, header));
    header.setAttribute("aria-expanded", "false");
    card.append(header);
  } else {
    card.append(wlEl("div", "wl-card-main", content));
  }
  return card;
}

// A message with buttons to the nearest dates that have games
function wlNoGames(day, message) {
  const before = wlSeason.game_days.filter((d) => d < day).pop();
  const after = wlSeason.game_days.find((d) => d > day);
  const jump = (label, d) => (d ? [wlButton("wl-nav-btn", `${label}: ${formatDateLabel(d)}`, () => wlLoad(d))] : []);
  return wlEl("div", "no-games", [
    wlEl("p", "", message),
    wlEl("div", "wl-jumps", [...jump("Previous games", before), ...jump("Next games", after)]),
  ]);
}

function wlUnavailable(day) {
  return wlEl("div", "no-games", [
    wlEl("p", "", "Winter league scores come straight from MLB's stats service, which isn't responding right now. Try again in a minute."),
    wlButton("wl-nav-btn", "Try again", () => wlLoad(day)),
  ]);
}

async function wlLoadGames(day) {
  const mount = document.getElementById("games-mount");
  const heading = wlEl("div", "date-section-label", formatDateLabel(day));
  try {
    const { games } = await getJSON(`${wlBase}/games?date=${day}`);
    const sections = wlSeason.leagues.flatMap((league) => {
      const own = games.filter((g) => g.league === league.abbr);
      return own.length ? [
        wlEl("h2", "wl-league-title", [league.abbr, " ", wlEl("span", "muted", league.country)]),
        wlEl("div", "wl-grid", own.map((g) => wlGameCard(g, day))),
      ] : [];
    });
    mount.replaceChildren(heading, ...(sections.length ? sections : [wlNoGames(day, wlEmptyText)]));
  } catch (err) {
    mount.replaceChildren(heading, wlUnavailable(day));
  }
}

// Turns the page's date picker into the winter one, if the winter view is on.
// loadDay(day) fills the page for a date.
async function wlStart(loadDay) {
  try {
    wlSeason = await getJSON(wlBase);
  } catch (err) {
    return false;
  }
  if (!wlSeason.active) return false;

  document.body.classList.add("winter-view");
  wlLoad = (day) => {
    beginLoad();
    input.value = day;
    prev.disabled = day <= wlSeason.first_date;
    next.disabled = day >= wlSeason.last_date;
    return loadDay(day);
  };

  const input = document.getElementById("date-input");
  input.min = wlSeason.first_date;
  input.max = wlSeason.last_date;
  input.addEventListener("change", () => {
    if (input.value && input.validity.valid) wlLoad(input.value);
  });
  const step = (days) => () => wlLoad(dateOffsetStr(input.value || wlSeason.today, days));
  const prev = wlButton("wl-nav-btn", "‹", step(-1));
  const next = wlButton("wl-nav-btn", "›", step(1));
  prev.setAttribute("aria-label", "Previous day");
  next.setAttribute("aria-label", "Next day");
  input.before(prev);
  input.after(next, wlButton("wl-nav-btn", "Today", () => wlLoad(wlSeason.today)));
  return true;
}

async function showWinterLeagues() {
  if (!(await wlStart(wlLoadGames))) return false;
  document.title = document.title.replace("Probable Pitchers", "Winter Leagues");
  document.querySelector("h1").textContent = "Winter Leagues";
  const tab = document.querySelector("#subnav a.active");
  if (tab) tab.textContent = "Winter Leagues";
  document.getElementById("freshness-note").textContent =
    "Dominican (LIDOM), Venezuelan (LVBP) and Mexican Pacific (LMP) leagues. Times are Eastern. Click a game for its box score.";

  // Once the leagues are done (February), open on the last day that had games
  const lastGames = wlSeason.game_days[wlSeason.game_days.length - 1];
  wlLoad(lastGames && lastGames < wlSeason.today ? lastGames : wlSeason.today);
  return true;
}
