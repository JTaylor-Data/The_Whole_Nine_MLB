// Prospects page: Top 100, team lists, farm rankings, yesterday's best minor-league lines and the scouting card.
const state = { view: "league", teamId: null, position: "", prospects: [], allProspects: [], selectedMlbId: null };

const viewToggle = document.getElementById("view-toggle");
const teamSelectWrap = document.getElementById("team-select-wrap");
const teamSelect = document.getElementById("team-select");
const positionFilterWrap = document.getElementById("position-filter-wrap");
const positionFilter = document.getElementById("position-filter");
const dateWrap = document.getElementById("date-wrap");
const dateInput = document.getElementById("performers-date-input");
const searchWrap = document.getElementById("search-wrap");
const searchInput = document.getElementById("prospect-search-input");
const searchDropdown = document.getElementById("prospect-search-dropdown");
const prospectsMount = document.getElementById("prospects-mount");
const detailMount = document.getElementById("detail-mount");

const PERFORMER_RANK_BG = { 1: "#e3c48c", 2: "#ecd7ab", 3: "#f3e6cb" };

function formatOPS(v) {
  if (v == null) return "-";
  const s = v.toFixed(3);
  return v < 1 ? s.replace(/^0\./, ".") : s;
}
function formatPct(v) {
  return v == null ? "-" : `${v.toFixed(1)}%`;
}
function foldText(s) {
  return s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
}

// The stored address asks MLB for a 360px photo; ask for about twice the size it is shown at.
const headshot = (p, width) => (p.headshot_url || "").replace("/w_360/", `/w_${width}/`);

/* ---------- League Wide / Team Specific player list ---------- */

function statCells(p) {
  const hand = p.is_pitcher ? p.throws : p.bats;
  const statLabel = p.is_pitcher ? "ERA" : "OPS";
  const statValue = p.is_pitcher ? (p.era != null ? p.era.toFixed(2) : "-") : formatOPS(p.ops);
  const defs = [
    [p.level || "-", "Level"],
    [hand || "-", "Hand"],
    [p.position || "-", "Pos"],
    [p.gp ?? "-", "GP"],
    [formatPct(p.k_pct), "K%"],
    [formatPct(p.bb_pct), "BB%"],
    [statValue, statLabel],
  ];
  return defs
    .map(([v, l]) => `<div class="prospect-cell"><div class="prospect-cell-value">${v}</div><div class="prospect-cell-label">${l}</div></div>`)
    .join("");
}

function subLineHtml(p) {
  if (state.view === "league") {
    const logo = `https://www.mlbstatic.com/team-logos/${p.team_id}.svg`;
    return `<img class="team-logo" alt="" loading="lazy" src="${logo}" onerror="this.style.visibility='hidden'" /> <span class="team-card-link" data-teamcard-id="${p.team_id}">${p.team_name || ""}</span> &nbsp;&#183;&nbsp; ETA ${p.eta ?? "-"}`;
  }
  return `Age ${p.age ?? "-"} &nbsp;&#183;&nbsp; ETA ${p.eta ?? "-"}`;
}

function plaqueHtml(p) {
  if (p.top100_rank == null) return `<div></div>`;
  return `
    <div class="top100-plaque">
      <div class="top100-plaque-label">Top 100</div>
      <div class="top100-plaque-value">#${p.top100_rank}</div>
    </div>
  `;
}

function prospectRowHtml(rank, p) {
  const classes = ["prospect-row"];
  if (p.top100_rank != null) classes.push("top100");
  if (p.mlb_id === state.selectedMlbId) classes.push("selected");
  return `
    <div class="${classes.join(" ")}" tabindex="0" role="button" data-mlb-id="${p.mlb_id}">
      <div class="prospect-rank">${rank}</div>
      <img class="prospect-headshot" src="${headshot(p, 96)}" alt="${escHtml(p.name)}" loading="lazy" onerror="this.style.visibility='hidden'" />
      <div class="prospect-name-block">
        <div class="prospect-name">${p.name}</div>
        <div class="prospect-sub">${subLineHtml(p)}</div>
      </div>
      ${statCells(p)}
      ${plaqueHtml(p)}
    </div>
  `;
}

// "SS" also matches a multi-position tag like "SS/2B" or "3B/SS" - a
// prospect listed either way is still a shortstop for filtering purposes.
// "INF" is its own distinct, unspecified-infield tag (Pipeline uses it for
// prospects not pinned to one infield spot), not a stand-in for any of
// C/1B/2B/3B/SS individually.
function matchesPosition(p, token) {
  if (!token) return true;
  const pos = p.position || "";
  return token === "INF" ? pos === "INF" : pos.split("/").includes(token);
}

function renderList(prospects, rankKey) {
  state.allProspects = prospects;
  state.rankKey = rankKey;
  const filtered = prospects.filter((p) => matchesPosition(p, state.position));
  state.prospects = filtered;
  // The Top 100 comes from a weekly pull, so say so above the list rather than
  // leaving visitors to wonder whether it is current.
  const refreshNote = rankKey === "top100_rank"
    ? `<div class="muted" style="font-size:13px; margin-bottom:10px;">Updated every Monday.</div>`
    : "";
  if (!filtered.length) {
    prospectsMount.innerHTML = `${refreshNote}<div class="empty-state">No prospects found${state.position ? ` at ${state.position}` : ""}.</div>`;
    return;
  }
  prospectsMount.innerHTML = `${refreshNote}<div class="prospects-list">${filtered.map((p) => prospectRowHtml(p[rankKey], p)).join("")}</div>`;
}

async function loadTeamOptions() {
  const data = await getJSON("/api/prospects/teams");
  teamSelect.innerHTML = data.teams.map((t) => `<option value="${t.team_id}">${t.name}</option>`).join("");
  if (state.teamId == null && data.teams.length) state.teamId = data.teams[0].team_id;
  if (state.teamId != null) teamSelect.value = state.teamId;
}

async function loadLeagueWide() {
  const data = await getJSON("/api/prospects/top100");
  renderList(data.prospects, "top100_rank");
}

async function loadTeamSpecific() {
  if (state.teamId == null) await loadTeamOptions(); // the list of teams failed to load earlier
  if (state.teamId == null) return;
  const data = await getJSON(`/api/prospects/team?team_id=${state.teamId}`);
  renderList(data.prospects, "org_rank");
}

/* ---------- Farm Rankings ---------- */

async function loadFarmRankings() {
  state.prospects = [];
  const data = await getJSON("/api/prospects/farm-rankings");
  const rows = data.teams
    .map((t) => {
      const logo = `https://www.mlbstatic.com/team-logos/${t.team_id}.svg`;
      const chips = t.top100_prospects
        .map((p) => `<span class="farm-chip">#${p.rank} ${p.name}</span>`)
        .join("");
      return `
        <tr class="farm-row ${t.farm_rank === 1 ? "farm-best" : ""}" tabindex="0" data-team-id="${t.team_id}">
          <td class="center-col"><span class="farm-rank-badge">${t.farm_rank}</span></td>
          <td><img class="team-logo" alt="" loading="lazy" src="${logo}" onerror="this.style.visibility='hidden'" /></td>
          <td class="farm-team-cell"><span class="team-card-link" data-teamcard-id="${t.team_id}">${t.team_name}</span></td>
          <td class="center-col farm-score-cell">${t.score}</td>
          <td class="center-col">${t.top100_count}</td>
          <td class="center-col">${t.best_rank ?? "-"}</td>
          <td><div class="farm-chips-cell">${chips || '<span class="muted">&#8212;</span>'}</div></td>
        </tr>
      `;
    })
    .join("");
  prospectsMount.innerHTML = `
    <div class="farm-table-wrap">
      <table class="farm-table">
        <thead>
          <tr>
            <th class="center-col">Rank</th><th></th><th>Org</th>
            <th class="center-col">Score</th><th class="center-col"># Top 100</th>
            <th class="center-col">Best Rank</th><th>Top 100 Prospects</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>
    </div>
  `;
  detailMount.innerHTML = "";
}

/* ---------- Top Performers (points-based, since MiLB games have no WPA) ---------- */

function prospectPerformerStatCells(entry) {
  const l = entry.line;
  const defs = entry.is_pitcher
    ? [["IP", l.ip], ["K", l.k], ["H", l.h], ["ER", l.er], ["BB", l.bb], ["W", l.w]]
    : [["AB", l.ab], ["H", l.h], ["HR", l.hr], ["RBI", l.rbi], ["SB", l.sb], ["R", l.r]];
  return defs
    .map(([label, value]) => `<div class="stat-cell"><div class="stat-cell-value">${value}</div><div class="stat-cell-label">${label}</div></div>`)
    .join("");
}

function prospectPerformerRowHtml(rank, entry) {
  const bg = PERFORMER_RANK_BG[rank] || (rank % 2 ? "#fff" : "#fbf7ef");
  const roleTag = entry.is_pitcher ? "PITCHER" : "BATTER";
  const logo = entry.team_id ? `https://www.mlbstatic.com/team-logos/${entry.team_id}.svg` : "";
  const seasonStatLabel = entry.is_pitcher ? "ERA" : "OPS";
  const seasonStatValue = entry.is_pitcher
    ? (entry.season_era != null ? entry.season_era.toFixed(2) : "-")
    : formatOPS(entry.season_ops);
  return `
    <div class="performer-row prospect-row" tabindex="0" role="button" data-mlb-id="${entry.mlb_id}" style="background:${bg}; cursor:pointer;">
      <div class="performer-rank">${rank}</div>
      <img class="prospect-headshot" style="width:42px; height:42px;" src="${headshot(entry, 96)}" alt="${escHtml(entry.name)}" loading="lazy" onerror="this.style.visibility='hidden'" />
      <div>
        <div class="performer-name">${entry.name}</div>
        <div class="performer-sub">
          <img class="team-logo" alt="" loading="lazy" src="${logo}" onerror="this.style.visibility='hidden'" />
          ${roleTag} &nbsp;&#183;&nbsp; ${entry.level || "-"} &nbsp;&#183;&nbsp; ${entry.opponent}
        </div>
      </div>
      ${prospectPerformerStatCells(entry)}
      <div class="wpa-cell">
        <div class="stat-cell-label">${seasonStatLabel}</div>
        <div class="stat-cell-value">${seasonStatValue}</div>
      </div>
    </div>
  `;
}

async function loadProspectTopPerformers() {
  if (!dateInput.value) dateInput.value = dateInput.defaultValue; // emptied before this tab was opened again
  const day = dateInput.value;
  const data = await getJSON(`/api/prospects/top-performers?date=${day}`);
  // Populated (was always []) so selectProspect()'s own state.prospects
  // lookup succeeds when a performer row is clicked - the click delegation
  // in prospectsMount's listener below is role-agnostic (.prospect-row +
  // data-mlb-id, same as every other view), it just didn't have anything
  // to find before.
  state.prospects = data.entries;
  if (!data.entries.length) {
    prospectsMount.innerHTML = `<div class="empty-state">No standout prospect games on ${day}.</div>`;
    detailMount.innerHTML = "";
    return;
  }
  prospectsMount.innerHTML = `<div class="performers-list">${data.entries.map((e, i) => prospectPerformerRowHtml(i + 1, e)).join("")}</div>`;
  detailMount.innerHTML = "";
}

/* ---------- Scouting detail card ---------- */

function gradeRowHtml(label, value) {
  const pct = Math.max(0, Math.min(100, ((value - 20) / 60) * 100));
  const color = pct >= 50 ? "#1a7f37" : "#c9302c";
  return `
    <div class="grade-row">
      <div class="grade-label">${label}</div>
      <div class="grade-track">
        <div class="grade-fill" style="width:${pct}%; background:${color};"></div>
        <div class="grade-badge" style="left:${pct}%; background:${color};">${value}</div>
      </div>
    </div>
  `;
}

// Every season and level played, newest first. ops, avg, era and whip arrive as MLB formats them.
const STAT_COLUMNS = {
  batter: [["g", "G"], ["ab", "AB"], ["h", "H"], ["2b", "2B"], ["hr", "HR"], ["rbi", "RBI"], ["sb", "SB"], ["bb", "BB"], ["k", "K"], ["avg", "AVG"], ["ops", "OPS"]],
  pitcher: [["g", "G"], ["gs", "GS"], ["ip", "IP"], ["w", "W"], ["l", "L"], ["sv", "SV"], ["h", "H"], ["hr", "HR"], ["bb", "BB"], ["k", "K"], ["era", "ERA"], ["whip", "WHIP"]],
};
// Columns with a line to their right.
const GROUP_ENDS = new Set(["ab", "sb", "ip", "sv", "k"]);

function prospectStatsHtml(p, stats) {
  if (!stats.rows.length) return `<div class="empty-state">No professional stats yet.</div>`;
  const columns = STAT_COLUMNS[p.is_pitcher ? "pitcher" : "batter"];
  const lines = [...stats.rows, ...(stats.minors_total ? [stats.minors_total] : [])];
  const digits = Object.fromEntries(columns.map(([key]) => [key, Math.max(...lines.map((l) => String(l[key] ?? "-").length))]));
  const cell = (tag, key, html) => `<${tag}${GROUP_ENDS.has(key) ? ' class="group-end"' : ""}>${html}</${tag}>`;
  // Columns are centered so a line sits midway between two of them; hidden zeros keep each column's digits lined up.
  const cells = (line) => columns.map(([key]) => {
    const text = String(line[key] ?? "-");
    return cell("td", key, `<i>${"0".repeat(digits[key] - text.length)}</i>${text}`);
  }).join("");
  const rows = stats.rows.map((r) => `<tr><td>${r.season}</td><td>${r.level === "A(Short)" ? "A-" : r.level}</td>${cells(r)}</tr>`).join("");
  const total = stats.minors_total ? `<tr class="total"><td colspan="2">Minors</td>${cells(stats.minors_total)}</tr>` : "";
  return `
    <div class="prospect-stats">
      <table style="--columns:${columns.length + 2}">
        <thead><tr><th>Year</th><th>Lvl</th>${columns.map(([key, label]) => cell("th", key, label)).join("")}</tr></thead>
        <tbody>${rows}${total}</tbody>
      </table>
    </div>
  `;
}

function scoutingCardHtml(p, data) {
  const logo = `https://www.mlbstatic.com/team-logos/${p.team_id}.svg`;
  // One close button, in the shared header every entry point (league/Top
  // 100 list, team-specific list, farm rankings, search, performers) all
  // render through - closeProspectDetail() just re-clears detailMount,
  // same effect the existing view-switch/reload clears already had, now
  // also reachable without switching views.
  const closeBtn = `<button class="scouting-close-btn" type="button" onclick="closeProspectDetail()" aria-label="Close">&times;</button>`;
  const header = `
    <div class="scouting-card-header">
      ${closeBtn}
      <img class="scouting-headshot" src="${headshot(p, 144)}" alt="${escHtml(p.name)}" onerror="this.style.visibility='hidden'" />
      <div>
        <div class="prospect-name">${p.name}</div>
        <div class="prospect-sub"><img class="team-logo" alt="" src="${logo}" onerror="this.style.visibility='hidden'" /> <span class="team-card-link" data-teamcard-id="${p.team_id}">${p.team_name}</span> &nbsp;&#183;&nbsp; ${p.position}</div>
        <div class="prospect-sub">Age ${p.age} &nbsp;&#183;&nbsp; ${escHtml(p.height_weight).replace(" / ", " &nbsp;&#183;&nbsp; ")} &nbsp;&#183;&nbsp; B/T ${p.bats}/${p.throws}</div>
      </div>
    </div>
  `;

  const stats = prospectStatsHtml(p, data.stats);
  if (!data.has_grades) {
    return `<div class="card scouting-card">${header}${stats}<div class="empty-state" style="margin-top:14px;">No scouting grades available yet for this player.</div></div>`;
  }

  const overall = data.grades.Overall ?? data.overall_grade;
  const gradeRows = Object.entries(data.grades)
    .filter(([k]) => k !== "Overall")
    .map(([k, v]) => gradeRowHtml(k, v))
    .join("");
  const video = /^https?:\/\//i.test(data.video_url || "")
    ? `<a href="${escHtml(data.video_url)}" target="_blank" rel="noreferrer" class="scouting-link">Watch scouting video &rarr;</a>`
    : "";

  return `
    <div class="card scouting-card">
      ${header}
      <div class="scouting-overall">
        <div class="badge"><div class="badge-label">Overall (20-80)</div><div class="badge-value">${overall ?? "-"}</div></div>
      </div>
      <div class="grade-panel">${gradeRows}</div>
      ${stats}
      <a href="https://baseballsavant.mlb.com/savant-player/${p.mlb_id}" target="_blank" rel="noreferrer" class="scouting-link">Read the scouting report on Baseball Savant &rarr;</a>
      ${video}
      <div class="muted" style="font-size:11px; margin-top:10px;">Grades: ${data.report_label} &middot; MLB Pipeline via Baseball Savant</div>
    </div>
  `;
}

function closeProspectDetail() {
  detailMount.innerHTML = "";
  state.selectedMlbId = null;
  [...document.querySelectorAll(".prospect-row.selected")].forEach((r) => r.classList.remove("selected"));
}

async function selectProspect(mlbId) {
  state.selectedMlbId = mlbId;
  [...document.querySelectorAll(".prospect-row")].forEach((r) =>
    r.classList.toggle("selected", Number(r.dataset.mlbId) === mlbId)
  );

  const p = state.prospects.find((x) => x.mlb_id === mlbId);
  if (!p) return;
  detailMount.innerHTML = `<div class="card scouting-card"><div class="empty-state">Loading...</div></div>`;
  let html;
  try {
    html = scoutingCardHtml(p, await getJSON(`/api/prospects/${mlbId}/scouting`));
  } catch (err) {
    html = `<div class="card scouting-card"><div class="empty-state">${LOAD_ERROR}</div></div>`;
  }
  if (state.selectedMlbId === mlbId) detailMount.innerHTML = html; // unless another prospect was picked meanwhile
}

/* ---------- Search (scoped to whatever list is currently loaded) ---------- */

function renderSearchMatches(query) {
  const q = foldText(query.trim());
  if (!q) {
    searchDropdown.style.display = "none";
    return;
  }
  const matches = state.prospects.filter((p) => foldText(p.name).includes(q)).slice(0, PLAYER_SEARCH_RESULTS); // in rank order
  if (!matches.length) {
    searchDropdown.innerHTML = `<div class="player-search-empty">No matches on this list</div>`;
    searchDropdown.style.display = "block";
    return;
  }
  searchDropdown.innerHTML = matches
    .map((p) => {
      const [height, weight] = (p.height_weight || "").replace("' ", "'").replace("lbs", "lb").split(" / ");
      const rank = p.top100_rank != null ? `Top 100 #${p.top100_rank}` : `Team #${p.org_rank}`;
      return playerSearchCard(p.team_id, p.name, [p.position, `${p.bats || "?"}/${p.throws || "?"}`, height, weight, rank],
        `data-mlb-id="${p.mlb_id}"`);
    })
    .join("");
  searchDropdown.style.display = "block";
}

function goToProspect(mlbId) {
  searchInput.value = "";
  searchDropdown.style.display = "none";
  selectProspect(mlbId);
  const row = document.querySelector(`.prospect-row[data-mlb-id="${mlbId}"]`);
  if (row) row.scrollIntoView({ behavior: "smooth", block: "center" });
}

searchInput.addEventListener("input", () => renderSearchMatches(searchInput.value));
searchInput.addEventListener("focus", () => renderSearchMatches(searchInput.value));
searchInput.addEventListener("blur", () => setTimeout(() => { searchDropdown.style.display = "none"; }, 150));
searchDropdown.addEventListener("mousedown", (e) => {
  const item = e.target.closest(".player-search-item");
  if (!item) return;
  e.preventDefault();
  goToProspect(Number(item.dataset.mlbId));
});

/* ---------- View switching ---------- */

async function switchToTeamView(teamId) {
  state.view = "team";
  state.teamId = teamId;
  [...viewToggle.querySelectorAll("button")].forEach((b) => b.classList.toggle("active", b.dataset.value === "team"));
  teamSelectWrap.style.display = "block";
  searchWrap.style.display = "block";
  // Was missing - the viewToggle click handler shows this for "team" view
  // (line ~380) but this alternate entry point (clicking a farm-rankings
  // row) never did, so a click from Farm Rankings landed on Team Specific
  // with the position filter dropdown stuck hidden until the user manually
  // clicked a top-nav view button.
  positionFilterWrap.style.display = "block";
  teamSelect.value = teamId;
  await loadProspects();
}

prospectsMount.addEventListener("click", (e) => {
  const prospectRow = e.target.closest(".prospect-row");
  if (prospectRow) {
    selectProspect(Number(prospectRow.dataset.mlbId));
    return;
  }
  const farmRow = e.target.closest(".farm-row");
  if (farmRow) switchToTeamView(Number(farmRow.dataset.teamId));
});

async function loadProspects() {
  beginLoad();
  prospectsMount.innerHTML = `<div class="empty-state">Loading...</div>`;
  try {
    if (state.view === "league") await loadLeagueWide();
    else if (state.view === "team") await loadTeamSpecific();
    else if (state.view === "performers") await loadProspectTopPerformers();
    else await loadFarmRankings();
  } catch (err) {
    state.prospects = []; // nothing on screen to search
    prospectsMount.innerHTML = `<div class="empty-state">${LOAD_ERROR}</div>`;
  }
}

viewToggle.addEventListener("click", async (e) => {
  const btn = e.target.closest("button");
  if (!btn || btn.dataset.value === state.view) return;
  state.view = btn.dataset.value;
  state.selectedMlbId = null;
  detailMount.innerHTML = "";
  [...viewToggle.querySelectorAll("button")].forEach((b) => b.classList.toggle("active", b.dataset.value === state.view));
  teamSelectWrap.style.display = state.view === "team" ? "block" : "none";
  positionFilterWrap.style.display = (state.view === "league" || state.view === "team") ? "block" : "none";
  dateWrap.style.display = state.view === "performers" ? "block" : "none";
  searchWrap.style.display = (state.view === "farm" || state.view === "performers") ? "none" : "block";
  await loadProspects();
});

teamSelect.addEventListener("change", async () => {
  state.teamId = Number(teamSelect.value);
  state.selectedMlbId = null;
  detailMount.innerHTML = "";
  await loadProspects();
});

positionFilter.addEventListener("change", () => {
  state.position = positionFilter.value;
  state.selectedMlbId = null;
  detailMount.innerHTML = "";
  renderList(state.allProspects, state.rankKey);
});

dateInput.addEventListener("change", () => { if (dateInput.value) loadProspects(); });

(async function init() {
  await loadTeamOptions().catch(() => {}); // the Team view asks again
  const meta = await getMeta().catch(() => ({}));
  dateInput.defaultValue = meta.latest_game_date || todayStr();
  await loadProspects();
})();
