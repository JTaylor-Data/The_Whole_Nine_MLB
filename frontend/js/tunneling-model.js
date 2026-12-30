/*
 * Tunneling+ model-internals page: a hand-built, pair-type-normalized
 * geometric composite (analytics/tunneling_pair_composite.py) - NOT a
 * trained model, so there is no SHAP, no CV, no lag slots here. Renders a
 * live, season-driven leaderboard and a per-pitcher per-pitch-type-pair
 * breakdown from /api/tunneling/v3/*, which is the SAME composite (and, via
 * the server's cached pair table, the same underlying computation) that
 * feeds the pair comparison table on each pitcher's own Overview page.
 */
function leaderboardRows(rows) {
  if (!rows.length) return `<tr><td colspan="3" class="muted">No qualified pitchers for this season.</td></tr>`;
  return rows
    .map((r) => `<tr><td>${r.name || "#" + r.pitcher_id}${r.team_abbrev ? ` <span class="muted">(${r.team_abbrev})</span>` : ""}</td><td>${r.score.toFixed(1)}</td><td>${r.total_pitches.toLocaleString()}</td></tr>`)
    .join("");
}

function renderLeaderboard(report) {
  const lb = report.leaderboard;
  const header = `<thead><tr><th>Pitcher</th><th>Tunneling+</th><th>Pitches</th></tr></thead>`;
  document.getElementById("tn-top-table").innerHTML = header + `<tbody>${leaderboardRows(lb.top)}</tbody>`;
  document.getElementById("tn-bottom-table").innerHTML = header + `<tbody>${leaderboardRows(lb.bottom)}</tbody>`;
}

function renderPitcherDetail(detail, name, season) {
  const mount = document.getElementById("tn-pitcher-mount");
  const rows = detail.pairs.map((p) => `<tr>
    <td>${p.type_a}/${p.type_b}</td>
    <td>${p.commit_distance.toFixed(1)}" <span class="muted">(${p.commit_distance_plus.toFixed(0)})</span></td>
    <td>${p.plate_distance.toFixed(1)}" <span class="muted">(${p.plate_distance_plus.toFixed(0)})</span></td>
    <td>${p.divergence.toFixed(1)}"</td>
    <td>${p.shape_break_plus.toFixed(1)}</td>
    <td class="${p.composite_score >= 100 ? "plus-pos" : "plus-neg"}">${p.composite_score.toFixed(1)}</td>
  </tr>`).join("");
  mount.innerHTML = `
    <div class="tn-arsenal-head">
      <b>${name}</b> - Tunneling+ <b style="color:var(--forest-dark);">${detail.tunneling_plus.toFixed(0)}</b>
      (${detail.n_pairs} qualifying pair${detail.n_pairs === 1 ? "" : "s"} of ${(detail.total_pitches || 0).toLocaleString()} pitches, ${season})
    </div>
    <div style="overflow-x:auto;"><table class="data-table tn-table" id="tn-pitcher-pairs-table">
      <thead><tr>
        <th>Pair</th>
        <th>Commit dist.</th><th>Plate dist.</th><th>Divergence</th><th>Shape break</th><th>Tunneling+</th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table></div>
    <div class="tn-note">
      <b>Commit</b>: distance apart when the hitter decides (closer is better).
      <b>Plate</b>: distance apart at the plate (farther is better). In brackets, 100 is league average.
      <b>Divergence</b>: plate minus commit.
      <b>Shape break</b>: how far the pair strays from a straight line before the decision.
      <b>Tunneling+</b> combines commit, divergence and shape break.
    </div>
  `;
}

let detailRequestId = 0; // a late answer for an earlier choice is dropped
async function loadPitcherDetail(playerId, name, season) {
  const requestId = ++detailRequestId;
  const status = document.getElementById("tn-status");
  const loadingBar = document.getElementById("tn-loading");
  const mount = document.getElementById("tn-pitcher-mount");
  status.textContent = "";
  if (loadingBar) loadingBar.classList.add("active");
  mount.innerHTML = "";
  try {
    const detail = await getJSON(`/api/tunneling/v3/pitcher/${playerId}?season=${season}`);
    if (requestId !== detailRequestId) return;
    renderPitcherDetail(detail, name, season);
  } catch (err) {
    if (requestId !== detailRequestId) return;
    status.textContent = "No Tunneling+ this season. It needs two pitch types thrown 100+ times each, one of them a fastball.";
  } finally {
    if (loadingBar && requestId === detailRequestId) loadingBar.classList.remove("active");
  }
}

let reportRequestId = 0;
async function loadReport(season) {
  const requestId = ++reportRequestId;
  try {
    const report = await getJSON(`/api/tunneling/v3/report?season=${season}`);
    if (requestId === reportRequestId) renderLeaderboard(report);
  } catch (err) {
    // Handled here so a failed leaderboard can't stop the search being set up.
    if (requestId !== reportRequestId) return;
    document.getElementById("tn-top-table").innerHTML = `<tbody><tr><td>${LOAD_ERROR}</td></tr></tbody>`;
    document.getElementById("tn-bottom-table").innerHTML = "";
  }
}

async function init() {
  let selectedPlayer = null;
  let reportSeason; // the season the leaderboard shows

  const seasonSelect = createSeasonSelect(document.getElementById("season-select"), () => {
    setParams({ season: seasonSelect.value }, true);
    reportSeason = seasonSelect.value;
    loadReport(seasonSelect.value);
    if (selectedPlayer) loadPitcherDetail(selectedPlayer.player_id, selectedPlayer.name, seasonSelect.value);
  });
  const defaultSeason = await seasonSelect.load();
  reportSeason = defaultSeason;
  await loadReport(defaultSeason);

  const search = createPlayerSearch(
    document.getElementById("player-search-input"),
    document.getElementById("player-search-dropdown"),
    (player) => {
      selectedPlayer = player;
      setParams({ pitcher_id: player.player_id, season: seasonSelect.value }, true);
      loadPitcherDetail(player.player_id, player.name, seasonSelect.value);
    },
    { roleFilter: "pitcher" }
  );
  await search.load(defaultSeason);

  // Rebuilds the page from the address: a shared link, or Back and Forward.
  function showFromUrl() {
    const season = Number(getParam("season")) || defaultSeason;
    seasonSelect.set(season);
    if (season !== reportSeason) loadReport(season);
    reportSeason = season;
    const id = Number(getParam("pitcher_id"));
    if (!id) {
      selectedPlayer = null;
      detailRequestId++; // drops a pitcher still loading
      document.getElementById("player-search-input").value = "";
      document.getElementById("tn-status").textContent = "";
      document.getElementById("tn-pitcher-mount").innerHTML = "";
      document.getElementById("tn-loading").classList.remove("active");
      return;
    }
    const found = search.find((p) => p.player_id === id);
    const remembered = PlayerContext.getCurrent();
    selectedPlayer = found || (remembered && remembered.player_id === id ? remembered : { player_id: id, name: "" });
    if (selectedPlayer.name) search.setValue(selectedPlayer);
    else document.getElementById("player-search-input").value = "";
    if (found) PlayerContext.setCurrent(found);
    loadPitcherDetail(id, selectedPlayer.name, season);
  }

  const remembered = PlayerContext.getCurrent();
  if (!getParam("pitcher_id") && remembered && remembered.role === "pitcher") {
    setParams({ pitcher_id: remembered.player_id, season: Number(getParam("season")) || defaultSeason });
  }
  window.addEventListener("popstate", showFromUrl);
  showFromUrl();
}

document.addEventListener("DOMContentLoaded", init);
