// Winter league view of Top Performers: hitters and pitchers in one top 10, with
// a tab per league. top-performers.js calls showWinterPerformers() first and only
// loads the MLB view if it returns false. Uses the wl* helpers from winter-leagues.js.

let wlLeague = "ALL";

function wlPerformerRow(entry, index) {
  const rank = index + 1;
  let name = wlEl("span", "performer-name", entry.name);
  if (entry.player_id) {
    name = wlEl("a", "performer-name", entry.name);
    name.href = `index.html?player_id=${entry.player_id}&role=${entry.role}`;
  }
  const row = wlEl("div", "performer-row", [
    wlEl("div", "performer-rank", rank),
    wlLogo(entry),
    wlEl("div", "", [name, wlEl("div", "performer-sub", `${entry.role.toUpperCase()} · ${entry.league} · ${entry.opponent}`)]),
    ...performerStats(entry).map(([label, value]) =>
      wlEl("div", "stat-cell", [wlEl("div", "stat-cell-value", value), wlEl("div", "stat-cell-label", label)])),
    wlEl("div", "wpa-cell", [wlEl("div", "stat-cell-label", "Score"), wlEl("div", "stat-cell-value", entry.score.toFixed(1))]),
  ]);
  row.style.background = performerRowBg(rank);
  return row;
}

function wlRenderPerformers(day, data) {
  const tabs = ["ALL", ...wlSeason.leagues.map((l) => l.abbr)].map((league) =>
    wlButton(league === wlLeague ? "active" : "", league === "ALL" ? "All" : league, () => {
      wlLeague = league;
      wlRenderPerformers(day, data);
    }));
  const leaders = data.leaders[wlLeague];
  const count = data.finished < data.games ? ` · ${data.finished} of ${data.games} games final` : "";
  document.getElementById("performers-mount").replaceChildren(
    wlEl("div", "performer-role-toggle", tabs),
    wlEl("div", "date-section-label", formatDateLabel(day) + count),
    leaders.length
      ? wlEl("div", "performers-list", leaders.map(wlPerformerRow))
      : wlNoGames(day, `No finished ${wlLeague === "ALL" ? "LIDOM, LVBP or LMP" : wlLeague} games on this date.`));
}

async function wlLoadPerformers(day) {
  try {
    wlRenderPerformers(day, await getJSON(`/api/winter-leagues/top-performers?date=${day}`));
  } catch (err) {
    document.getElementById("performers-mount").replaceChildren(wlUnavailable(day));
  }
}

async function showWinterPerformers() {
  if (!(await wlStart(wlLoadPerformers))) return false;
  document.getElementById("performers-note").textContent =
    "The Dominican (LIDOM), Venezuelan (LVBP) and Mexican Pacific (LMP) leagues, ranked by points. Hitters: 4 per HR, "
      + "3 per H, 2 per RBI, 1 per SB. Pitchers: 3 per inning, 2 per K, -4 per ER, -1 per H. OPS and ERA are this winter's.";
  // Games are mostly at night, so open on the last day before today that had some
  const played = wlSeason.game_days.filter((d) => d < wlSeason.today).pop();
  wlLoad(played || wlSeason.today);
  return true;
}
