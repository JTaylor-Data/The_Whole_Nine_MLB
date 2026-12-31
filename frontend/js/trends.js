// Trend Viewer v5 — multi-series, display cards, compatible-unit gating

const CHART_W = 720, CHART_H = 300; // CHART_W is the widest the drawing gets
const PAD = { top: 16, right: 28, bottom: 50, left: 60 };
const INNER_H = CHART_H - PAD.top - PAD.bottom;

const LINE_COLORS = ["#2d6a4f","#1f77b4","#e6a020","#c9302c","#8c564b","#a040c0","#17becf","#e377c2"];
const MONTH_ABBR = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sept","Oct","Nov","Dec"];

let latestSeason = null;   // newest season with pitch data (from /api/meta)

// The year picker: the latest three seasons with data, then All. Built from the
// data rather than hardcoded so it rolls over to the new season on its own.
function buildYearSelect(latest) {
  const sel = document.getElementById("year-select");
  if (!sel) return;
  const years = [latest, latest - 1, latest - 2];
  sel.innerHTML = years.map((y) => `<option value="${y}">${y}</option>`).join("") + '<option value="all">All</option>';
  sel.value = String(latest);
}

function fmtDate(iso) {
  // "2026-09-06" → "Sept 6"
  const parts = iso.split("-");
  const m = parseInt(parts[1], 10) - 1;
  const d = parseInt(parts[2], 10);
  return `${MONTH_ABBR[m]} ${d}`;
}

let state = {
  role: "pitcher",
  season: null,   // set to the latest season with data on load
  activeCat: "Physical",
  horizon: "days365",   // e.g. "games5", "days180", "pa50", "career"
  showLgAvg: true,
  showTrendline: false,
  playerId: null,
  playerName: null,
  data: null,
  lgAvgs: null,
  pitchType: null,
  activeDisplays: [], // [{key, label, unit, decimals, weight, color}]
  compatibleUnit: null,
  rolling: true,         // the "Rolling / Per game" toggle
  needsDefault: false,   // a player was just loaded: pick a metric for them once the data is in
  wantedMetrics: null,   // metric keys named in the address, shown once the data is in
};

// The metric a player opens on, and how many games the rolling line covers.
const DEFAULT_METRIC = { batter: "xwoba", pitcher: "fb_avg_velo" };
const ROLLING_WINDOW = { batter: 15, pitcher: 5 };

function displayOf(meta, color) {
  return { key: meta.key, label: meta.label, unit: meta.unit, decimals: meta.decimals ?? 1, weight: meta.weight, color };
}

function setCategory(cat) {
  state.activeCat = cat;
  document.querySelectorAll(".cat-tab").forEach(t => t.classList.toggle("active", t.dataset.cat === cat));
}

// Opens on the default metric for the role, or the first metric this player has data for.
function selectDefaultMetric(data) {
  const hasData = (m) => data.games.some(g => g[m.key] != null);
  const meta = data.metrics.find(m => m.key === DEFAULT_METRIC[state.role] && hasData(m)) || data.metrics.find(hasData);
  if (!meta) return;
  setCategory(meta.category);
  state.activeDisplays = [displayOf(meta, LINE_COLORS[0])];
  state.compatibleUnit = meta.unit;
}

// The metrics named in the address. Ones this player or unit can't show are left out.
function showMetrics(data, keys) {
  const metas = keys.map(k => data.metrics.find(m => m.key === k)).filter(Boolean);
  if (!metas.length) return;
  setCategory(metas[0].category);
  state.activeDisplays = metas.filter(m => m.unit === metas[0].unit).map((m, i) => displayOf(m, LINE_COLORS[i % LINE_COLORS.length]));
  state.compatibleUnit = metas[0].unit;
}

// The view in the address. Without a player only the role is kept.
function writeUrl(push) {
  const shown = !!state.playerId;
  setParams({
    role: state.role,
    player_id: state.playerId,
    season: shown ? state.season : null,
    metrics: shown ? state.activeDisplays.map(d => d.key).join(",") : null,
    pitch: shown ? state.pitchType : null,
    horizon: shown ? state.horizon : null,
  }, push);
}

// ── rolling line ──────────────────────────────────────────────────────────

// Replaces each metric that has a denominator with its rolling value: total over the last `window` games,
// each game counted by its own denominator (a 5 PA game counts more than a 1 PA game), never an average
// of game averages. Runs on the full list, before the time horizon, and drops the opening games that
// don't have a full window behind them.
function rollingGames(games, displays, window) {
  return games.slice(window - 1).map((game, i) => {
    const out = { ...game };
    for (const d of displays) {
      if (!d.weight) continue;
      let total = 0, weights = 0;
      for (const g of games.slice(i, i + window)) {
        const w = g[d.key] == null ? 0 : g.weights[d.weight] || 0;
        total += w ? g[d.key] * w : 0;
        weights += w;
      }
      out[d.key] = weights ? total / weights : null;
    }
    return out;
  });
}

// ── player search ─────────────────────────────────────────────────────────

let _trendsSearch = null;

async function initTrendsSearch(role) {
  if (_trendsSearch) _trendsSearch.destroy();
  const inputEl = document.getElementById("player-input");
  const dropdownEl = document.getElementById("player-datalist-dropdown");
  _trendsSearch = createPlayerSearch(inputEl, dropdownEl, (p) => {
    state.playerId = p.player_id;
    state.playerName = p.name;
    state.role = p.role || role;
    document.querySelectorAll(".pill-btn[data-role]").forEach(b =>
      b.classList.toggle("active", b.dataset.role === state.role));
    state.activeDisplays = [];
    state.compatibleUnit = null;
    state.pitchType = null;
    state.needsDefault = true;
    state.wantedMetrics = null;
    writeUrl(true);
    render();
  }, { roleFilter: role });
  const season = state.season === "all" ? String(latestSeason) : state.season;
  await _trendsSearch.load(season);
}

// ── horizon filter ────────────────────────────────────────────────────────

// horizon codes: "games5", "days180", "days365", "days1095", "career",
//                "pa50", "pa150", "pa250"
function filterByHorizon(games, horizon) {
  if (!games || !games.length || !horizon || horizon === "career") return games;

  // PA-based (batters): keep last N plate appearances by going backwards
  const paMatch = horizon.match(/^pa(\d+)$/);
  if (paMatch) {
    const target = parseInt(paMatch[1], 10);
    let accum = 0;
    let cutIdx = 0;
    for (let i = games.length - 1; i >= 0; i--) {
      accum += games[i].n_pa || 0;
      if (accum >= target) { cutIdx = i; break; }
    }
    const filtered = games.slice(cutIdx);
    return filtered.length >= 2 ? filtered : games;
  }

  // Game-count based (pitchers): last N games
  const gamesMatch = horizon.match(/^games(\d+)$/);
  if (gamesMatch) {
    const n = parseInt(gamesMatch[1], 10);
    const filtered = games.slice(-n);
    return filtered.length >= 1 ? filtered : games;
  }

  // Days-based — anchor to last game date so past seasons work correctly
  const daysMatch = horizon.match(/^days(\d+)$/);
  if (daysMatch) {
    const days = parseInt(daysMatch[1], 10);
    const refDate = new Date(games[games.length - 1].game_date + "T12:00:00");
    refDate.setDate(refDate.getDate() - days);
    const cutStr = refDate.toISOString().slice(0, 10);
    const filtered = games.filter(g => g.game_date >= cutStr);
    return filtered.length >= 2 ? filtered : games;
  }

  return games;
}

// ── chart rendering ───────────────────────────────────────────────────────

let drawnWidth = CHART_W;

// On a narrow screen the chart is drawn at its real width: a 720 wide drawing scaled into a phone makes
// the labels too small to read.
function chartWidth() {
  return Math.min(CHART_W, document.getElementById("chart-mount").clientWidth || CHART_W);
}

// The chart as SVG text: axes, one line per metric, league averages and trend lines when switched on.
function buildChart(allGames, displays, horizon, lgAvgs, showLgAvg, showTrendline) {
  const games = filterByHorizon(allGames, horizon);
  if (!games || !games.length) {
    return `<div class="trend-empty">No data for this player / period.</div>`;
  }
  if (!displays.length) {
    return `<div class="trend-empty">Select a metric to view.</div>`;
  }

  // Collect all values for Y scale
  let allVals = [];
  for (const d of displays) {
    const vs = games.map(g => g[d.key]).filter(v => v != null);
    allVals = allVals.concat(vs);
    if (showLgAvg && lgAvgs && lgAvgs[d.key] != null) allVals.push(lgAvgs[d.key]);
  }
  if (!allVals.length) {
    return `<div class="trend-empty">No data in this period.</div>`;
  }

  let yMin = Math.min(...allVals), yMax = Math.max(...allVals);
  const span = yMax - yMin;
  const yPad = span * 0.15 || Math.abs(yMax) * 0.05 || 1;
  yMin -= yPad; yMax += yPad;

  drawnWidth = chartWidth();
  const innerW = drawnWidth - PAD.left - PAD.right;
  const xStep = games.length > 1 ? innerW / (games.length - 1) : innerW;
  function xPos(i) { return PAD.left + i * xStep; }
  function yPos(v) { return PAD.top + INNER_H - ((v - yMin) / (yMax - yMin)) * INNER_H; }

  // Y ticks
  const yTicks = [];
  for (let t = 0; t <= 4; t++) {
    const v = yMin + (yMax - yMin) * (t / 4);
    yTicks.push({ v, y: yPos(v) });
  }

  // X-axis: adapt to date range — year markers for spans > ~14 months, month markers otherwise
  const xTicks = [];
  if (games.length >= 1) {
    const firstYear = parseInt(games[0].game_date.slice(0, 4), 10);
    const lastYear  = parseInt(games[games.length - 1].game_date.slice(0, 4), 10);
    const spanMonths = (lastYear - firstYear) * 12
      + parseInt(games[games.length - 1].game_date.slice(5, 7), 10)
      - parseInt(games[0].game_date.slice(5, 7), 10);
    const multiYear = spanMonths > 14;

    xTicks.push({ i: 0, label: fmtDate(games[0].game_date), anchor: "start" });
    if (games.length >= 2) {
      if (multiYear) {
        // Year boundaries: find first game of each new year
        let prevYear = games[0].game_date.slice(0, 4);
        for (let i = 1; i < games.length - 1; i++) {
          const y = games[i].game_date.slice(0, 4);
          if (y !== prevYear) {
            xTicks.push({ i, label: y, anchor: "middle" });
            prevYear = y;
          }
        }
      } else {
        // Month boundaries
        let prevMonth = games[0].game_date.slice(0, 7);
        for (let i = 1; i < games.length - 1; i++) {
          const m = games[i].game_date.slice(0, 7);
          if (m !== prevMonth) {
            const parts = games[i].game_date.split("-");
            xTicks.push({ i, label: MONTH_ABBR[parseInt(parts[1], 10) - 1], anchor: "middle" });
            prevMonth = m;
          }
        }
      }
      xTicks.push({ i: games.length - 1, label: fmtDate(games[games.length - 1].game_date), anchor: "end" });
    }
  }

  // Filter x-axis ticks: remove boundary ticks too close to their neighbors.
  // Start tick uses anchor="start" (text extends right), end tick uses anchor="end"
  // (text extends left ~50px), so the end-gap threshold is larger to avoid visual overlap.
  const MIN_TICK_PX = 46;
  const END_TICK_BUFFER = 50; // extra clearance for end-anchored label extending leftward
  const filteredXTicks = [];
  for (let k = 0; k < xTicks.length; k++) {
    if (k === 0) { filteredXTicks.push(xTicks[k]); continue; }
    const prevKept = filteredXTicks[filteredXTicks.length - 1];
    const gap = (xTicks[k].i - prevKept.i) * xStep;
    if (k === xTicks.length - 1) {
      if (gap < MIN_TICK_PX + END_TICK_BUFFER && filteredXTicks.length > 1) filteredXTicks.pop();
      filteredXTicks.push(xTicks[k]);
    } else if (gap >= MIN_TICK_PX) {
      filteredXTicks.push(xTicks[k]);
    }
  }

  const decimals = displays[0]?.decimals ?? 1;
  const unit = displays[0]?.unit ?? "";

  function fmtVal(v, dec) {
    if (v == null) return "—";
    return unit === "%" ? v.toFixed(dec) + "%" : v.toFixed(dec) + (unit ? " " + unit : "");
  }

  const yTickEls = yTicks.map(t => {
    const label = fmtVal(t.v, decimals);
    return `<text x="${PAD.left - 6}" y="${t.y + 4}" text-anchor="end" font-size="10" fill="var(--text-muted)">${label}</text>
      <line x1="${PAD.left}" y1="${t.y}" x2="${PAD.left + innerW}" y2="${t.y}" stroke="var(--border)" stroke-width="0.5"/>`;
  }).join("");

  const xTickEls = filteredXTicks.map(t => {
    const x = xPos(t.i);
    const anchor = t.anchor || "middle";
    return `<text x="${x}" y="${PAD.top + INNER_H + 15}" text-anchor="${anchor}" font-size="10" fill="var(--text-muted)">${t.label}</text>`;
  }).join("");

  // Build line path
  function linePath(vals) {
    let d = "", prev = true;
    vals.forEach((v, i) => {
      if (v == null) { prev = true; return; }
      const x = xPos(i), y = yPos(v);
      d += prev ? `M${x},${y}` : ` L${x},${y}`;
      prev = false;
    });
    return d;
  }

  // Series lines
  const seriesEls = displays.map(disp => {
    const vals = games.map(g => g[disp.key]);
    const path = linePath(vals);
    return `<path d="${path}" fill="none" stroke="${disp.color}" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>`;
  }).join("");

  // League avg lines
  let lgAvgEls = "";
  if (showLgAvg && lgAvgs) {
    for (const disp of displays) {
      const lgv = lgAvgs[disp.key];
      if (lgv == null) continue;
      const ly = yPos(lgv);
      lgAvgEls += `<line x1="${PAD.left}" y1="${ly}" x2="${PAD.left + innerW}" y2="${ly}"
        stroke="#f09a00" stroke-width="1.5" stroke-dasharray="6,4" opacity="0.85"/>`;
    }
  }

  // Trendline (linear regression) for each series
  let trendlineEls = "";
  if (showTrendline) {
    for (const disp of displays) {
      const pts = games.map((g, i) => ({ i, v: g[disp.key] })).filter(p => p.v != null);
      if (pts.length < 2) continue;
      const n = pts.length;
      const sumX = pts.reduce((s, p) => s + p.i, 0);
      const sumY = pts.reduce((s, p) => s + p.v, 0);
      const sumXY = pts.reduce((s, p) => s + p.i * p.v, 0);
      const sumX2 = pts.reduce((s, p) => s + p.i * p.i, 0);
      const denom = n * sumX2 - sumX * sumX;
      if (!denom) continue;
      const slope = (n * sumXY - sumX * sumY) / denom;
      const intercept = (sumY - slope * sumX) / n;
      const y0 = intercept + slope * 0;
      const y1 = intercept + slope * (games.length - 1);
      trendlineEls += `<line x1="${xPos(0).toFixed(1)}" y1="${yPos(y0).toFixed(1)}" x2="${xPos(games.length - 1).toFixed(1)}" y2="${yPos(y1).toFixed(1)}" stroke="${disp.color}" stroke-width="1.5" stroke-dasharray="5,3" opacity="0.7"/>`;
    }
  }

  // Hover rects for first series only (tooltip shows all)
  const hovRects = games.map((g, i) => {
    const parts = displays.map(d => {
      const v = g[d.key];
      return v != null ? `${d.label}: ${fmtVal(v, d.decimals)}` : null;
    }).filter(Boolean).join(" | ");
    if (!parts) return "";
    const x = xPos(i);
    return `<rect class="tr-hr" x="${x - Math.max(xStep/2, 4)}" y="${PAD.top}" width="${Math.max(xStep, 8)}" height="${INNER_H}"
      fill="transparent" data-cx="${x}" data-cy="${yPos(displays[0] && g[displays[0].key] != null ? g[displays[0].key] : (yMin + yMax)/2)}" data-label="${fmtDate(g.game_date)}: ${parts}"></rect>`;
  }).join("");

  return `
    <svg class="trend-svg" role="img" aria-label="${escHtml(`Line chart of ${displays.map(d => d.label).join(", ")} by game, ${state.playerName || "player"}`)}" viewBox="0 0 ${drawnWidth} ${CHART_H}" xmlns="http://www.w3.org/2000/svg" preserveAspectRatio="xMidYMid meet">
      ${yTickEls}
      <line x1="${PAD.left}" y1="${PAD.top + INNER_H}" x2="${PAD.left + innerW}" y2="${PAD.top + INNER_H}" stroke="var(--border)" stroke-width="1"/>
      ${xTickEls}
      ${lgAvgEls}
      ${seriesEls}
      ${trendlineEls}
      ${hovRects}
      <g id="tr-tt" style="display:none;">
        <rect id="tr-tt-bg" rx="4" fill="var(--surface)" stroke="var(--border)" stroke-width="1"/>
        <text id="tr-tt-txt" font-size="11" fill="var(--text)"></text>
      </g>
    </svg>`;
}

// The tooltip that follows the mouse along the chart.
function initHover() {
  const svg = document.querySelector(".trend-svg");
  if (!svg) return;
  const ttg = document.getElementById("tr-tt");
  const ttbg = document.getElementById("tr-tt-bg");
  const tttxt = document.getElementById("tr-tt-txt");
  if (!ttg || !ttbg || !tttxt) return;

  svg.querySelectorAll(".tr-hr").forEach(rect => {
    rect.addEventListener("mouseenter", () => {
      const label = rect.dataset.label;
      const cx = parseFloat(rect.dataset.cx);
      const cy = parseFloat(rect.dataset.cy);
      tttxt.textContent = label;
      const tw = label.length * 6.2 + 14;
      ttbg.setAttribute("width", tw);
      ttbg.setAttribute("height", 20);
      let tx = cx + 8, ty = cy - 28;
      if (tx + tw > drawnWidth - PAD.right) tx = Math.max(0, cx - tw - 8);
      if (ty < PAD.top) ty = cy + 8;
      ttbg.setAttribute("x", tx); ttbg.setAttribute("y", ty);
      tttxt.setAttribute("x", tx + 6); tttxt.setAttribute("y", ty + 14);
      ttg.style.display = "";
    });
    rect.addEventListener("mouseleave", () => { ttg.style.display = "none"; });
  });
}

// ── metric grid ───────────────────────────────────────────────────────────

function getMetricsForCat(cat) {
  return (window._trendsMetrics || []).filter(m => m.category === cat);
}

function buildMetricGrid() {
  const metrics = getMetricsForCat(state.activeCat);
  const grid = document.getElementById("metric-grid");

  if (state.activeCat === "Pitch Type") {
    renderPitchTypeSelector();
  } else {
    document.getElementById("pitch-type-selector").style.display = "none";
  }

  if (!metrics.length) {
    grid.innerHTML = `<div style="font-size:12px;color:var(--text-muted);padding:4px 0;">No metrics in this category.</div>`;
    return;
  }

  grid.innerHTML = metrics.map(m => {
    const isActive = state.activeDisplays.some(d => d.key === m.key);
    const isIncompat = state.compatibleUnit !== null && m.unit !== state.compatibleUnit && !isActive;
    return `<button class="metric-btn${isActive ? " active" : ""}${isIncompat ? " incompatible" : ""}" data-key="${m.key}" data-unit="${m.unit}">${m.label}</button>`;
  }).join("");

  grid.querySelectorAll(".metric-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      if (btn.classList.contains("incompatible")) return;
      toggleDisplay(btn.dataset.key);
    });
  });
}

function renderPitchTypeSelector() {
  const sel = document.getElementById("pitch-type-selector");
  const ptypes = (state.data && state.data.pitch_types) || [];
  if (!ptypes.length) {
    sel.style.display = "none";
    return;
  }
  sel.style.display = "";
  sel.innerHTML = `<div style="font-size:9px;font-weight:700;text-transform:uppercase;letter-spacing:0.6px;color:var(--text-muted);margin-bottom:4px;">Pitch Type</div>
    <div class="pitch-type-row">` +
    ptypes.map(pt => `<button class="pt-filter-btn${state.pitchType === pt ? " active" : ""}" data-pt="${pt}">${pt}</button>`).join("") +
    `</div>`;

  sel.querySelectorAll(".pt-filter-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      state.pitchType = state.pitchType === btn.dataset.pt ? null : btn.dataset.pt;
      // Don't clear activeDisplays — render() will filter stale keys; keeps metric selection
      state.compatibleUnit = state.activeDisplays.length ? state.compatibleUnit : null;
      sel.querySelectorAll(".pt-filter-btn").forEach(b => b.classList.toggle("active", b === btn && state.pitchType !== null));
      render();
    });
  });
}

// ── display card management ───────────────────────────────────────────────

function toggleDisplay(key) {
  const existing = state.activeDisplays.findIndex(d => d.key === key);
  if (existing >= 0) {
    // Remove it
    state.activeDisplays.splice(existing, 1);
    if (!state.activeDisplays.length) state.compatibleUnit = null;
    buildMetricGrid();
    renderChart();
    return;
  }

  const meta = (window._trendsMetrics || []).find(m => m.key === key);
  if (!meta) return;

  // Check compatibility
  if (state.compatibleUnit !== null && meta.unit !== state.compatibleUnit) return;

  // The first colour not on the chart: counting the lines would repeat one after a removal.
  const color = LINE_COLORS.find(c => !state.activeDisplays.some(d => d.color === c))
    || LINE_COLORS[state.activeDisplays.length % LINE_COLORS.length];
  state.activeDisplays.push(displayOf(meta, color));
  state.compatibleUnit = meta.unit;

  buildMetricGrid();
  renderChart();
}

function removeDisplay(key) {
  const idx = state.activeDisplays.findIndex(d => d.key === key);
  if (idx < 0) return;
  state.activeDisplays.splice(idx, 1);
  if (!state.activeDisplays.length) state.compatibleUnit = null;
  buildMetricGrid();
  renderChart();
}

// ── main render ───────────────────────────────────────────────────────────

let renderRequestId = 0; // a late answer for an earlier choice is dropped
// Loads the player's games, then draws the chart. renderChart() alone is enough when only a display option changed.
async function render() {
  const requestId = ++renderRequestId;
  if (!state.playerId) return;
  beginLoad();
  const chartMount = document.getElementById("chart-mount");
  chartMount.innerHTML = `<div class="trend-empty">Loading…</div>`;
  clearActiveChips();

  try {
    const apiSeason = state.season;
    let url = `/api/players/${state.playerId}/trends?role=${state.role}&season=${apiSeason}`;
    if (state.pitchType && state.activeCat === "Pitch Type") {
      url += `&pitch_type=${encodeURIComponent(state.pitchType)}`;
    }
    const data = await getJSON(url);
    if (requestId !== renderRequestId) return;
    state.data = data;
    window._trendsMetrics = data.metrics;

    // Reset active displays if they reference stale metrics
    state.activeDisplays = state.activeDisplays.filter(d =>
      data.metrics.some(m => m.key === d.key));
    if (!state.activeDisplays.length) state.compatibleUnit = null;
    if (state.wantedMetrics) showMetrics(data, state.wantedMetrics);
    state.wantedMetrics = null;
    if (state.needsDefault && !state.activeDisplays.length) selectDefaultMetric(data);
    state.needsDefault = false;

    // Ensure active category has metrics
    const catMetrics = data.metrics.filter(m => m.category === state.activeCat);
    if (!catMetrics.length) {
      setCategory(data.metrics[0]?.category || "Physical");
    }

    await fetchLgAvg();
    if (requestId !== renderRequestId) return;

    // Gate batter Full Yr button: only show when player has 250+ PA this season
    const fullYrBtn = document.getElementById("batter-full-yr");
    if (fullYrBtn) {
      const totalPA = state.role === "batter" && state.season !== "all"
        ? (data.games || []).reduce((s, g) => s + (g.n_pa || 0), 0)
        : 0;
      fullYrBtn.style.display = totalPA >= 250 ? "" : "none";
    }

    buildMetricGrid();
    renderChart();
  } catch (err) {
    if (requestId !== renderRequestId) return;
    chartMount.innerHTML = `<div class="trend-empty">${LOAD_ERROR}</div>`;
  }
}

async function fetchLgAvg() {
  try {
    state.lgAvgs = await getJSON(
      `/api/trends/league-averages?role=${state.role}&season=${state.season === "all" ? latestSeason : state.season}`
    );
  } catch {
    state.lgAvgs = null;
  }
}

function clearActiveChips() {
  document.getElementById("active-chips").innerHTML = "";
}

function renderChart() {
  if (!state.data) return;
  writeUrl();
  const chartMount = document.getElementById("chart-mount");
  const legendMount = document.getElementById("legend-mount");
  const chipsEl = document.getElementById("active-chips");
  const titleEl = document.getElementById("chart-title");

  // Chips — pitch type filter chip first (if active), then metric chips
  // Rendered before the early-return so the PT chip shows even with no metrics selected
  let chipsHtml = "";
  if (state.pitchType) {
    chipsHtml += `<span class="active-chip" style="background:var(--accent);">vs ${state.pitchType}<span class="active-chip-x" data-pt-remove="1">×</span></span>`;
  }
  chipsHtml += state.activeDisplays.map(d =>
    `<span class="active-chip" style="background:${d.color};">${d.label}<span class="active-chip-x" data-key="${d.key}">×</span></span>`
  ).join("");
  chipsEl.innerHTML = chipsHtml;
  chipsEl.querySelectorAll(".active-chip-x[data-key]").forEach(x => {
    x.addEventListener("click", () => removeDisplay(x.dataset.key));
  });
  const ptRemoveBtn = chipsEl.querySelector(".active-chip-x[data-pt-remove]");
  if (ptRemoveBtn) {
    ptRemoveBtn.addEventListener("click", () => {
      state.pitchType = null;
      render();
    });
  }

  if (!state.data.games.length) {
    const what = state.pitchType ? `${state.pitchType} data` : "data for this player";
    const when = state.season === "all" ? "" : ` in ${state.season}`;
    titleEl.textContent = state.playerName || "";
    document.getElementById("rolling-toggle").style.display = "none";
    chartMount.innerHTML = `<div class="trend-empty">No ${what}${when}.</div>`;
    legendMount.innerHTML = "";
    return;
  }

  // Rolling or per game. Maximums and counts can't be rolled, so the toggle hides for them.
  const windowSize = ROLLING_WINDOW[state.role];
  const canRoll = state.activeDisplays.some(d => d.weight);
  const enoughGames = state.data.games.length >= windowSize;
  const rolled = state.rolling && canRoll && enoughGames;
  document.getElementById("rolling-toggle").style.display = canRoll && enoughGames ? "" : "none";
  const games = rolled ? rollingGames(state.data.games, state.activeDisplays, windowSize) : state.data.games;

  // Title
  const span = !canRoll ? "" : rolled ? `${windowSize}-game rolling`
    : enoughGames ? "per game" : `per game (fewer than ${windowSize} games)`;
  if (state.activeDisplays.length) {
    const labels = state.activeDisplays.map(d => d.weight || !rolled ? d.label : `${d.label} (per game)`).join(", ");
    titleEl.textContent = `${state.playerName || "Player"} — ${labels}${span ? `, ${span}` : ""}`;
  } else {
    titleEl.textContent = state.playerName || "";
  }

  if (!state.activeDisplays.length) {
    chartMount.innerHTML = state.pitchType
      ? `<div class="trend-empty">Pitch type filter active (${state.pitchType}). Select a metric to view.</div>`
      : `<div class="trend-empty">Select a metric to view.</div>`;
    legendMount.innerHTML = "";
    return;
  }

  chartMount.innerHTML = buildChart(games, state.activeDisplays, state.horizon, state.lgAvgs, state.showLgAvg, state.showTrendline);

  // Legend
  let legendHtml = state.activeDisplays.map(d =>
    `<div class="legend-item"><div class="legend-swatch" style="background:${d.color};"></div><span class="legend-label">${d.label}</span></div>`
  ).join("");

  if (state.showLgAvg && state.lgAvgs) {
    const hasLgAvg = state.activeDisplays.some(d => state.lgAvgs[d.key] != null);
    if (hasLgAvg) {
      legendHtml += `<div class="legend-item"><div class="legend-swatch" style="background:#f09a00; border-top: 2px dashed #f09a00;"></div><span class="legend-label-lgavg">League avg</span></div>`;
    }
  }
  legendMount.innerHTML = legendHtml;

  // lg avg toggle label
  const lgLabel = document.getElementById("lg-avg-label");
  if (lgLabel) {
    const hasAny = state.showLgAvg && state.lgAvgs && state.activeDisplays.some(d => state.lgAvgs[d.key] != null);
    lgLabel.classList.toggle("has-value", hasAny);
  }

  initHover();
}

// Back to the state before any player was picked.
function clearView() {
  state.activeCat = "Physical";
  state.playerId = null; state.playerName = null; state.data = null;
  renderRequestId++;
  beginLoad();
  state.activeDisplays = []; state.compatibleUnit = null; state.pitchType = null; state.wantedMetrics = null;
  document.getElementById("player-input").value = "";
  document.getElementById("chart-mount").innerHTML = `<div class="trend-empty">Select a player and metric to view trends.</div>`;
  document.getElementById("metric-grid").innerHTML = "";
  document.getElementById("pitch-type-selector").style.display = "none";
  document.getElementById("rolling-toggle").style.display = "none";
  document.getElementById("chart-title").textContent = "";
  document.getElementById("legend-mount").innerHTML = "";
  document.getElementById("active-chips").innerHTML = "";
  document.querySelectorAll(".cat-tab").forEach(t =>
    t.classList.toggle("active", t.dataset.cat === "Physical"));
}

function showRole(role) {
  document.querySelectorAll(".pill-btn[data-role]").forEach(b =>
    b.classList.toggle("active", b.dataset.role === role));
}

// ── controls wiring ───────────────────────────────────────────────────────

document.addEventListener("DOMContentLoaded", async () => {
  latestSeason = await getLatestSeason();
  buildYearSelect(latestSeason);
  state.season = String(latestSeason);
  state.horizon = "days365";
  document.getElementById("lg-avg-toggle").checked = true;

  // Role toggle
  document.querySelectorAll(".pill-btn[data-role]").forEach(btn => {
    btn.addEventListener("click", async () => {
      if (state.role === btn.dataset.role) return;
      state.role = btn.dataset.role;
      clearView();
      showRole(state.role);
      syncHorizonGroup();
      writeUrl(true);
      await initTrendsSearch(state.role);
    });
  });

  // Year select
  document.getElementById("year-select").addEventListener("change", async (e) => {
    // "All" shows every season; picking one year again goes back to the usual horizon.
    const wasAll = state.season === "all";
    state.season = e.target.value;
    if (wasAll !== (state.season === "all")) syncHorizonGroup();
    state.activeDisplays = []; state.compatibleUnit = null;
    state.needsDefault = true;
    state.wantedMetrics = null;
    if (!state.playerId) return;
    writeUrl(true);
    await render();
  });

  // Horizon toggle — shared handler for both pitcher and batter groups
  function wireHorizonButtons() {
    document.querySelectorAll(".pill-btn[data-horizon]").forEach(btn => {
      btn.addEventListener("click", () => {
        state.horizon = btn.dataset.horizon;
        document.querySelectorAll(".pill-btn[data-horizon]").forEach(b => {
          const inActiveGroup = !b.closest(".horizon-group") || b.closest(".horizon-group").style.display !== "none";
          b.setAttribute("aria-pressed", String(b === btn && inActiveGroup));
        });
        // Multi-year horizons need a fresh API fetch (season=all); single-year can reuse data
        if (state.playerId) render(); else renderChart();
      });
    });
  }
  wireHorizonButtons();

  // Show the right horizon group for the current role and reset active button
  function syncHorizonGroup(wanted) {
    const isPitcher = state.role === "pitcher";
    const pitcherGroup = document.getElementById("horizon-pitcher");
    const batterGroup  = document.getElementById("horizon-batter");
    if (pitcherGroup) pitcherGroup.style.display = isPitcher ? "" : "none";
    if (batterGroup)  batterGroup.style.display  = isPitcher ? "none" : "";
    // default horizon per role
    state.horizon = wanted || (state.season === "all" ? "career" : isPitcher ? "days365" : "pa150");
    document.querySelectorAll(".pill-btn[data-horizon]").forEach(b => {
      const inActiveGroup = !b.closest(".horizon-group") || b.closest(".horizon-group").style.display !== "none";
      b.setAttribute("aria-pressed", String(inActiveGroup && b.dataset.horizon === state.horizon));
    });
  }

  // Category tabs
  document.querySelectorAll(".cat-tab").forEach(tab => {
    tab.addEventListener("click", () => {
      if (state.activeCat !== tab.dataset.cat) {
        state.activeCat = tab.dataset.cat;
        state.activeDisplays = []; state.compatibleUnit = null;
        const wasFiltered = state.pitchType !== null;
        state.pitchType = null; // the filter belongs to the Pitch Type tab
        document.querySelectorAll(".cat-tab").forEach(t =>
          t.classList.toggle("active", t === tab));
        if (wasFiltered) { render(); return; } // the games on hand cover one pitch type only
        buildMetricGrid();
        renderChart();
      }
    });
  });

  // League avg toggle
  document.getElementById("lg-avg-toggle").addEventListener("change", async (e) => {
    state.showLgAvg = e.target.checked;
    if (state.showLgAvg && !state.lgAvgs && state.playerId) {
      await fetchLgAvg();
    }
    renderChart();
  });

  // Trendline toggle
  document.getElementById("trendline-toggle").addEventListener("change", (e) => {
    state.showTrendline = e.target.checked;
    renderChart();
  });

  // Rolling / per game toggle
  document.querySelectorAll("#rolling-toggle .pill-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      state.rolling = btn.dataset.rolling === "1";
      document.querySelectorAll("#rolling-toggle .pill-btn").forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
      renderChart();
    });
  });

  window.addEventListener("resize", () => { if (chartWidth() !== drawnWidth) renderChart(); });

  // Rebuilds the page from the address: a shared link, or Back and Forward.
  async function showFromUrl() {
    const role = getParam("role") === "batter" ? "batter" : "pitcher";
    const id = Number(getParam("player_id")) || null;
    const newSearch = !_trendsSearch || role !== state.role;
    state.role = role;
    clearView();
    showRole(role);
    const yearSelect = document.getElementById("year-select");
    yearSelect.value = getParam("season") || String(latestSeason);
    if (!yearSelect.value) yearSelect.value = String(latestSeason); // a year the menu doesn't offer
    state.season = yearSelect.value;
    syncHorizonGroup(id ? getParam("horizon") : null); // after the role is known, so a hitter gets the hitter horizons
    if (newSearch) await initTrendsSearch(role);
    if (!id || state.role !== role) return;

    const found = _trendsSearch.find(p => p.player_id === id);
    // A two-way player can be listed under his other role only: the remembered one still has his name.
    const remembered = PlayerContext.getCurrent();
    const player = found || (remembered && remembered.player_id === id ? remembered : null);
    state.playerId = id;
    state.playerName = player ? player.name : null;
    if (player) _trendsSearch.setValue(player);
    if (found) PlayerContext.setCurrent(found);
    state.pitchType = getParam("pitch");
    if (state.pitchType) setCategory("Pitch Type");
    const keys = (getParam("metrics") || "").split(",").filter(Boolean);
    state.wantedMetrics = keys.length ? keys : null;
    state.needsDefault = !keys.length && !state.pitchType;
    render();
  }

  // A link names the player; otherwise the one open on the other tabs.
  const ctx = PlayerContext.getCurrent();
  if (!getParam("player_id") && ctx) setParams({ player_id: ctx.player_id, role: ctx.role || "pitcher" });
  window.addEventListener("popstate", showFromUrl);
  await showFromUrl();
});
