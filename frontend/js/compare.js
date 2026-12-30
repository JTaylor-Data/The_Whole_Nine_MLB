// Compare page: two players side by side (same percentiles as the player page), from /api/compare.
let state = { role: "batter", split: "ALL", playerA: null, playerB: null, season: 2026 };

const splitToggle = document.getElementById("split-toggle");
const roleToggle = document.getElementById("role-toggle");
const seasonSelect = createSeasonSelect(document.getElementById("season-select"), async (season) => {
  state.season = season;
  writeUrl(true);
  await loadCompare();
});
let latestSeason;

function writeUrl(push) {
  setParams({
    player_id: state.playerA && state.playerA.player_id,
    player_id_b: state.playerB && state.playerB.player_id,
    role: state.role,
    split: state.split === "ALL" ? null : state.split,
    season: state.season,
  }, push);
}

function setSplit(split) {
  state.split = split;
  [...splitToggle.querySelectorAll("button")].forEach((b) => b.classList.toggle("active", b.dataset.value === split));
}

splitToggle.addEventListener("click", async (e) => {
  const btn = e.target.closest("button");
  if (!btn || btn.dataset.value === state.split) return;
  setSplit(btn.dataset.value);
  writeUrl(true);
  await loadCompare();
});

// roleFilter is baked in at createPlayerSearch() construction time (not a
// live-updatable option), so switching Batters<->Pitchers rebuilds both
// search widgets from scratch rather than trying to mutate one in place.
// destroy() the previous instances first - real, confirmed bug: without
// this, every role toggle stacked a fresh set of input/focus/blur/keydown
// listeners (plus a whole new closure's worth of matches/allPlayers state)
// on the SAME input/dropdown DOM nodes, since they're never replaced, only
// re-wrapped. After a couple of toggles this meant every keystroke ran
// render() multiple times and Enter fired select()/onSelect (a real
// loadCompare() + PlayerContext write) once per stacked instance,
// including old instances still holding a stale roleFilter.
let playerSearchA, playerSearchB;
function buildPlayerSearches() {
  if (playerSearchA) playerSearchA.destroy();
  if (playerSearchB) playerSearchB.destroy();
  const inputA = document.getElementById("player-search-input-a");
  const inputB = document.getElementById("player-search-input-b");
  inputA.value = "";
  inputB.value = "";
  playerSearchA = createPlayerSearch(
    inputA, document.getElementById("player-search-dropdown-a"),
    async (p) => { state.playerA = p; writeUrl(true); await loadCompare(); },
    { roleFilter: state.role, setsCurrent: false }
  );
  playerSearchB = createPlayerSearch(
    inputB, document.getElementById("player-search-dropdown-b"),
    async (p) => { state.playerB = p; writeUrl(true); await loadCompare(); },
    { roleFilter: state.role, setsCurrent: false }
  );
}

// Emptying a search box takes that player off the page.
[["a", "playerA"], ["b", "playerB"]].forEach(([side, key]) => {
  document.getElementById(`player-search-input-${side}`).addEventListener("input", (e) => {
    if (e.target.value.trim() || !state[key]) return;
    state[key] = null;
    writeUrl(); // no history step: the box is usually emptied to type another name
    loadCompare();
  });
});

function setRole(role) {
  state.role = role;
  [...roleToggle.querySelectorAll("button")].forEach((b) => b.classList.toggle("active", b.dataset.value === role));
  document.getElementById("compare-subtitle").textContent = role === "pitcher"
    ? "The percentiles from the player page. They follow the split."
    : "Swing decisions and batted balls. Percentiles follow the split.";
  document.getElementById("split-label").textContent = role === "pitcher" ? "Split (opponent bats)" : "Split (opposing pitcher throws)";
  buildPlayerSearches();
}

roleToggle.addEventListener("click", async (e) => {
  const btn = e.target.closest("button");
  if (!btn || btn.dataset.value === state.role) return;
  state.playerA = null;
  state.playerB = null;
  setRole(btn.dataset.value);
  writeUrl(true);
  await loadPlayerLists();
  await loadCompare();
});

async function loadPlayerLists() {
  await Promise.all([playerSearchA.load(state.season), playerSearchB.load(state.season)]);
}

function barRowsHtml(rows) {
  return rows
    .map((m) => {
      const pct = m.pct !== null ? m.pct : 0;
      const color = gradientColor(pct);
      const pctLabel = m.pct !== null ? m.pct.toFixed(0) : "-";
      return `
        <div class="rt-row">
          <div class="rt-label"${m.key === "pull_air_pct" ? ' title="Balls in the air pulled more than 15&deg;, as a share of all batted balls."' : ""}>${m.label}</div>
          <div class="rt-track">
            <div class="rt-fill" style="width:${pct}%; background:${color};"></div>
            <div class="rt-badge" style="left:${pct}%; background:${color};">${pctLabel}</div>
          </div>
          <div class="rt-value">${m.value_str}</div>
        </div>
      `;
    })
    .join("");
}

// Why a side has no bars: he didn't play that season, or played too little to be ranked.
function noBarsText(player, role, season) {
  const pitcher = role === "pitcher";
  if (!player.played) return `This player didn't ${pitcher ? "pitch" : "bat"} in ${season}.`;
  return `This player ${pitcher ? "didn't face enough batters" : "didn't get enough PAs"} to qualify this season.`;
}

function playerPanelHtml(player, role, season) {
  const logo = player.team_id ? `https://www.mlbstatic.com/team-logos/${player.team_id}.svg` : "";
  const groupsHtml = player.groups
    .map((g) => `
      <div>
        <div class="rt-section-title">${g.title}</div>
        ${barRowsHtml(g.metrics)}
      </div>
    `)
    .join("");
  const body = player.qualified === false || !player.groups.length
    ? `<div style="padding:24px 16px;text-align:center;color:var(--muted,#6b7280);font-size:15px">${noBarsText(player, role, season)}</div>`
    : groupsHtml;
  return `
    <div class="compare-player-header">
      ${logo ? `<img src="${logo}" onerror="this.style.display='none'" />` : ""}
      <div class="name">${player.name}</div>
    </div>
    <div class="card rt-panel">
      ${body}
    </div>
  `;
}

// A side with no player yet, or waiting for the other one: the comparison needs both.
function promptPanelHtml(player, prompt) {
  return `
    ${player ? `<div class="compare-player-header"><div class="name">${player.name}</div></div>` : ""}
    <div class="card empty-state" style="padding:24px 16px;text-align:center">${prompt}</div>
  `;
}

let loadCompareRequestId = 0;
async function loadCompare() {
  const requestId = ++loadCompareRequestId;
  const { playerA, playerB } = state;
  if (!playerA || !playerB) {
    setPageLoading(false);
    document.getElementById("panel-a").innerHTML = promptPanelHtml(playerA, playerA ? "Pick a second player to compare" : "Pick a player");
    document.getElementById("panel-b").innerHTML = promptPanelHtml(playerB, playerB ? "Pick a player to compare" : "Pick a second player");
    return;
  }
  beginLoad();
  setPageLoading(true);
  let data;
  try {
    data = await getJSON(`/api/compare?player_id_a=${playerA.player_id}&player_id_b=${playerB.player_id}&role=${state.role}&split=${state.split}&season=${state.season}`);
  } catch (err) {
    if (requestId !== loadCompareRequestId) return; // a newer call superseded this one - its own request/render will win, not an error to surface
    document.getElementById("panel-a").innerHTML = `<div class="card"><div class="empty-state">${LOAD_ERROR}</div></div>`;
    document.getElementById("panel-b").innerHTML = "";
    return;
  } finally {
    if (requestId === loadCompareRequestId) setPageLoading(false); // only the latest in-flight request controls the bar
  }
  if (requestId !== loadCompareRequestId) return;
  document.getElementById("panel-a").innerHTML = playerPanelHtml(data.players[0], data.role, data.season);
  document.getElementById("panel-b").innerHTML = playerPanelHtml(data.players[1], data.role, data.season);
}

// Rebuilds the page from the address: a shared link, or Back and Forward.
async function showFromUrl() {
  const role = getParam("role") === "pitcher" ? "pitcher" : "batter";
  state.season = Number(getParam("season")) || latestSeason;
  seasonSelect.set(state.season);
  setSplit(["L", "R"].includes(getParam("split")) ? getParam("split") : "ALL");
  if (role !== state.role || !playerSearchA) {
    setRole(role);
    await loadPlayerLists();
  }
  [["a", "playerA", "player_id", playerSearchA], ["b", "playerB", "player_id_b", playerSearchB]].forEach(([side, key, param, search]) => {
    const id = Number(getParam(param));
    state[key] = search.find((p) => p.player_id === id) || null;
    if (state[key]) search.setValue(state[key]);
    else document.getElementById(`player-search-input-${side}`).value = "";
  });
  await loadCompare();
}

(async function init() {
  latestSeason = await seasonSelect.load();
  // With nothing in the address, Player A starts as the player already open on the other tabs; Player B is the
  // user's to pick.
  const current = PlayerContext.getCurrent();
  if (!location.search && current) setParams({ player_id: current.player_id, role: current.role });
  window.addEventListener("popstate", showFromUrl);
  await showFromUrl();
})();
