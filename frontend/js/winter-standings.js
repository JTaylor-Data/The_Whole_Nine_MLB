// Winter league tabs on the Standings page in the offseason, next to the MLB
// standings. The server decides when (api/routers/winter_leagues.py); outside the
// offseason, or if MLB's service is down, the page stays as it is. Uses the wl*
// helpers from winter-leagues.js.

const WL_STANDINGS_COLUMNS = ["", "Team", "W", "L", "Win%", "GB", "Run Diff", "1-Run", "Last 10", "Streak"];

function wlStandingsRow(team, index) {
  const diff = wlEl("td", "", team.run_diff > 0 ? `+${team.run_diff}` : team.run_diff);
  diff.style.cssText = `font-weight:600; color:${team.run_diff > 0 ? "var(--diff-up)" : team.run_diff < 0 ? "var(--diff-down)" : "var(--text-muted)"}`;
  const gamesBack = team.games_back === 0 ? "-" : team.games_back.toFixed(1);
  return wlEl("tr", index === 0 && team.wins ? "best-record" : "", [
    wlEl("td", "", wlLogo(team)), wlEl("td", "team-cell", team.name),
    wlEl("td", "", team.wins), wlEl("td", "", team.losses), wlEl("td", "", team.win_pct.toFixed(3)),
    wlEl("td", "", gamesBack), diff,
    ...[team.one_run, team.last_10, team.streak].map((value) => wlEl("td", "", value ?? "-")),
  ]);
}

function wlLeagueStandings(league) {
  return league.tables.flatMap((table) => [
    wlEl("h2", "", [league.country ? `${league.abbr} ` : league.abbr,
      wlEl("span", "muted wl-standings-sub", league.country ? `${league.country} · ${table.name}` : "")]),
    wlEl("div", "wl-table-scroll", wlEl("table", "data-table division-table", [
      wlEl("thead", "", wlEl("tr", "", WL_STANDINGS_COLUMNS.map((title) => wlEl("th", "", title)))),
      wlEl("tbody", "", table.teams.map(wlStandingsRow)),
    ])),
  ]);
}

// In winter, adds the winter-league tables and opens on them. A failed request leaves the MLB standings.
async function showWinterStandings() {
  let data;
  try {
    data = await getJSON("/api/winter-leagues/standings", { persist: true });
  } catch (err) {
    return;
  }
  if (!data.active || !data.leagues.length) return;

  const mlb = document.getElementById("mlb-standings");
  const winter = wlEl("div");
  winter.hidden = true;
  const tabs = wlEl("div", "toggle-group wl-standings-tabs");
  const addTab = (label, open) => {
    const tab = wlButton("", label, () => {
      [...tabs.children].forEach((other) => other.classList.toggle("active", other === tab));
      open();
    });
    tabs.append(tab);
    return tab;
  };
  addTab("MLB", () => { mlb.hidden = false; winter.hidden = true; }).classList.add("active");
  for (const league of data.leagues) {
    addTab(league.abbr, () => {
      winter.replaceChildren(...wlLeagueStandings(league));
      mlb.hidden = true;
      winter.hidden = false;
    });
  }
  mlb.before(tabs, winter);
}
