/**
 * Deception+ v2 page (rebuilt 2026-10-03).
 * Reads all scores from /api/deception/* — no hardcoded numbers.
 *
 * Sections:
 *   1. Leaderboard (season selector, top-10 / bottom-10)
 *   2. Pitcher lookup (score, percentile, career table)
 *   3. Under the hood (4 validation cards + version history)
 */

// ──────────────────────────────────────────────────────── color helpers
function scoreColor(v) {
  if (v == null) return "var(--text-muted)";
  if (v >= 120) return "#1a7f37";
  if (v >= 110) return "#2da44e";
  if (v >=  90) return "var(--text)";
  if (v >=  80) return "#b45309";
  return "#c9302c";
}

function pctileLabel(p) {
  if (p == null) return "";
  return `${ordinal(Math.round(p))} percentile`;
}

function fmtScore(v) {
  if (v == null) return "—";
  return Math.round(v).toString();
}

// ──────────────────────────────────────────────────────── URL state
const params = new URLSearchParams(location.search);
function setParam(k, v) {
  if (v == null || v === "") params.delete(k); else params.set(k, String(v));
  const url = location.pathname + (params.toString() ? "?" + params.toString() : "");
  history.replaceState(null, "", url);
}
function getParam(k) { return params.get(k); }

// ──────────────────────────────────────────────────────── state
let _leaderboard = null;   // { season, available_seasons, pitchers }
let _currentSeason = null;
let _currentPitcher = null;
let _playerNames = {};     // pitcher_id → name

// ──────────────────────────────────────────────────────── load player names
async function loadPlayerNames(season) {
  try {
    const data = await getJSON(`/api/players/all?season=${season}`);
    if (Array.isArray(data)) {
      for (const p of data) {
        if (p.player_id && p.name) _playerNames[p.player_id] = p.name;
      }
    }
  } catch(e) { /* non-fatal */ }
}

function playerName(id) {
  return _playerNames[id] || `Pitcher #${id}`;
}

// ──────────────────────────────────────────────────────── leaderboard
async function loadLeaderboard(season) {
  const url = season ? `api/deception/leaderboard?season=${season}` : "api/deception/leaderboard";
  _leaderboard = await getJSON(url);
  return _leaderboard;
}

function buildLeaderboardRow(p, rank) {
  const row = document.createElement("div");
  row.className = "dc-lb-row";
  row.tabIndex = 0;
  row.setAttribute("role", "button");
  row.dataset.pitcherId = p.pitcher_id;
  const col = scoreColor(p.deception_plus);
  row.innerHTML = `
    <div class="dc-lb-rank">${rank}</div>
    <div class="dc-lb-name">${playerName(p.pitcher_id)}</div>
    <div class="dc-lb-n">${p.n_pitches ?? ""}p</div>
    <div class="dc-lb-val" style="color:${col}">${fmtScore(p.deception_plus)}</div>
  `;
  row.addEventListener("click", () => {
    selectPitcher(p.pitcher_id);
    document.getElementById("dc-pitcher-input").value = playerName(p.pitcher_id);
  });
  return row;
}

function renderLeaderboard(lb) {
  if (!lb || !lb.pitchers) return;
  const sorted = [...lb.pitchers].sort((a, b) => b.deception_plus - a.deception_plus);
  const top10 = sorted.slice(0, 10);
  const bot10 = [...sorted].reverse().slice(0, 10);

  const topEl = document.getElementById("dc-lb-top");
  const botEl = document.getElementById("dc-lb-bot");
  topEl.innerHTML = "";
  botEl.innerHTML = "";
  top10.forEach((p, i) => topEl.appendChild(buildLeaderboardRow(p, i + 1)));
  bot10.forEach((p, i) => botEl.appendChild(buildLeaderboardRow(p, sorted.length - i)));

  const cap = document.getElementById("dc-lb-caption");
  cap.textContent = `${lb.season} • ${sorted.length} qualified pitchers (≥300 pitches)`;
}

// A failure is shown here and returns null, so it can't stop the rest of the page.
async function showLeaderboard(season) {
  try {
    const lb = await loadLeaderboard(season);
    renderLeaderboard(lb);
    return lb;
  } catch (e) {
    console.error("Deception+ leaderboard load failed:", e);
    document.getElementById("dc-lb-top").innerHTML = `<div class="dc-lookup-status">${LOAD_ERROR}</div>`;
    document.getElementById("dc-lb-bot").innerHTML = "";
    document.getElementById("dc-lb-caption").textContent = "";
    return null;
  }
}

// ──────────────────────────────────────────────────────── season selector
function buildSeasonSelector(available, current, selId, onChange) {
  const sel = document.getElementById(selId);
  sel.innerHTML = "";
  for (const s of [...available].reverse()) {
    const opt = document.createElement("option");
    opt.value = s;
    opt.textContent = s;
    if (s === String(current)) opt.selected = true;
    sel.appendChild(opt);
  }
  sel.onchange = () => onChange(sel.value); // replaces the previous pitcher's
}

// ──────────────────────────────────────────────────────── pitcher lookup
let _pitcherRequestId = 0; // a late answer for an earlier pitcher is dropped
async function selectPitcher(pitcherId, season) {
  const requestId = ++_pitcherRequestId;
  _currentPitcher = pitcherId;
  // The season menu belongs to one pitcher; picking another year of the same one keeps it.
  const seasonSel = document.getElementById("dc-pitcher-season-sel");
  if (seasonSel.dataset.pitcher !== String(pitcherId)) {
    seasonSel.parentElement.style.display = "none";
    seasonSel.innerHTML = "";
    seasonSel.onchange = null;
  }
  const mount = document.getElementById("dc-pitcher-mount");
  const status = document.getElementById("dc-pitcher-status");
  const loadingBar = document.getElementById("dc-loading");
  status.textContent = "";
  if (loadingBar) loadingBar.classList.add("active");
  mount.style.display = "none";

  // Get available seasons for this pitcher
  const url = `api/deception/pitcher/${pitcherId}` + (season ? `?season=${season}` : "");
  let data;
  try {
    data = await getJSON(url);
  } catch(e) {
    if (requestId !== _pitcherRequestId) return;
    status.textContent = `No Deception+ data for this pitcher.`;
    if (loadingBar) loadingBar.classList.remove("active");
    return;
  }

  if (requestId !== _pitcherRequestId) return;
  if (!data) {
    status.textContent = "No data found.";
    if (loadingBar) loadingBar.classList.remove("active");
    return;
  }
  if (loadingBar) loadingBar.classList.remove("active");
  mount.style.display = "block";
  setParam("pitcher", pitcherId);
  setParam("season", data.season);

  // Update season selector for pitcher
  if (data.available_seasons) {
    buildSeasonSelector(data.available_seasons, data.season, "dc-pitcher-season-sel",
      (s) => selectPitcher(pitcherId, s));
    seasonSel.dataset.pitcher = pitcherId;
    seasonSel.parentElement.style.display = "";
  }

  // Score headline
  const score = data.deception_plus ?? null;
  const scoreEl = document.getElementById("dc-score-val");
  scoreEl.textContent = fmtScore(score);
  scoreEl.style.color = scoreColor(score);

  document.getElementById("dc-pct-val").textContent = pctileLabel(data.percentile);
  document.getElementById("dc-pitches-val").textContent = `${data.n_pitches ?? "—"} pitches`;

  const unqMsg = document.getElementById("dc-unqualified-msg");
  unqMsg.style.display = data.qualified ? "none" : "block";

  // Career/season table — fetch all seasons this pitcher has
  await renderCareerTable(pitcherId, data.season, data.available_seasons || [data.season]);
}

async function renderCareerTable(pitcherId, currentSeason, availableSeasons) {
  const requestId = _pitcherRequestId;
  const tbody = document.getElementById("dc-career-tbody");
  tbody.innerHTML = "";
  for (const s of [...availableSeasons].sort().reverse()) {
    let row_data;
    try {
      row_data = await getJSON(`api/deception/pitcher/${pitcherId}?season=${s}`);
    } catch(e) { continue; }
    if (requestId !== _pitcherRequestId) return;
    if (!row_data) continue;
    const tr = document.createElement("tr");
    if (s === String(currentSeason)) tr.className = "dc-current-row";
    const score = row_data.deception_plus ?? null;
    const pct = row_data.percentile != null ? Math.round(row_data.percentile) : "—";
    tr.innerHTML = `
      <td>${s}</td>
      <td style="color:${scoreColor(score)};font-weight:800;">${fmtScore(score)}</td>
      <td>${pct !== "—" ? ordinal(pct) : "—"}</td>
      <td>${row_data.n_pitches ?? "—"}</td>
    `;
    tbody.appendChild(tr);
  }
}

// ──────────────────────────────────────────────────────── version badge
async function loadVersionMeta() {
  try {
    const meta = await getJSON("api/deception/meta");
    if (!meta) return;
    const badge = document.getElementById("dc-version-badge");
    const v = meta.version || "2";
    badge.textContent = v.startsWith("v") ? v : "v" + v;
  } catch(e) { /* non-fatal */ }
}

// ──────────────────────────────────────────────────────── player search wiring
async function wirePlayerSearch() {
  const input = document.getElementById("dc-pitcher-input");
  const dropdown = document.getElementById("dc-pitcher-dropdown");
  const search = createPlayerSearch(input, dropdown, (p) => {
    selectPitcher(p.player_id);
  }, { roleFilter: "pitcher" });
  await search.load();
  return search;
}

// ──────────────────────────────────────────────────────── main init
(async function init() {
  const initSeason = Number(getParam("season")) || await getLatestSeason();
  await loadPlayerNames(initSeason);
  loadVersionMeta();

  // Load leaderboard
  const lb = await showLeaderboard(getParam("season"));
  const available = lb ? lb.available_seasons || [lb.season] : [];
  _currentSeason = lb ? lb.season : null;

  buildSeasonSelector(available, _currentSeason, "dc-season-sel", (s) => {
    _currentSeason = s;
    setParam("season", s);
    showLeaderboard(s);
  });

  // Also wire pitcher lookup season selector initially
  buildSeasonSelector(available, _currentSeason, "dc-pitcher-season-sel", (s) => {
    if (_currentPitcher) selectPitcher(_currentPitcher, s);
  });

  // Deep-link support
  const search = await wirePlayerSearch();
  const pitcherParam = getParam("pitcher");
  const remembered = PlayerContext.getCurrent();
  if (pitcherParam) {
    const sParam = getParam("season");
    const name = _playerNames[Number(pitcherParam)];
    if (name) search.setValue({ player_id: Number(pitcherParam), name, role: "pitcher" });
    await selectPitcher(parseInt(pitcherParam), sParam || undefined);
  } else if (remembered && remembered.role === "pitcher") {
    search.setValue(remembered);
    await selectPitcher(remembered.player_id);
  }
})();
