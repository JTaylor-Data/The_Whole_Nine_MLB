// Player page: the right panel (movement plot or swing and field) and Similar Players.

// The right column: movement plot for a pitcher, batted-ball directions and swing gauges for a hitter.
function renderRightPanel(data) {
  const mount = document.getElementById("right-panel-mount");

  if (state.mode === "pitcher") {
    const mv = data.movement_plot;
    if (!mv.points.length) {
      mount.innerHTML = `<div class="empty-state">No pitch data for this selection.</div>`;
      return;
    }
    const rp = data.rubber_position || {};
    mount.innerHTML = `
      <div class="card movement-plot-card">
        <div class="movement-plot-row">
          <div class="movement-plot-svg-wrap">
            ${buildMovementPlotSVG(mv.points, mv.arm_angle, rp.throws, mv.peer_avg_movement)}
            ${data.babip_against ? `<div class="babip-overlay"><div class="pitch-usage-title">BABIP Against</div><div class="gauge-value">${data.babip_against.value_str}</div></div>` : ""}
          </div>
          <div class="movement-plot-side-col">
            ${buildMovementSummaryTable(mv.summary)}
            ${buildApproachAngleSVG(rp.release_pos_x, rp.throws, rp.angle_deg, rp.percentile)}
            <div id="tunneling-pairs-mount"></div>
          </div>
        </div>
        <div id="similar-players-mount"></div>
      </div>
      <div class="movement-plot-caption">Dashed line: arm angle. Shaded circles: league average for pitchers within 3&#176; of it. Shows the middle 50% of pitches, against all batters. Positive HB is ${rp.throws === "L" ? "glove" : "arm"} side.</div>
    `;
  } else {
    const sf = data.swing_field;
    const sw = data.swing_3d;
    const lg = sw.league_avg;
    // All four gauges come from bat tracking, which the data only has from
    // 2023; an empty gauge reading "Not qualified" in earlier seasons would
    // mislead, so they are left out when there's no data.
    const gauges = [
      sw.attack_angle != null ? buildAttackAngleGauge(sw.attack_angle, lg.attack_angle, sw.attack_angle_pct) : "",
      sw.attack_direction != null ? buildAttackDirectionGauge(sw.attack_direction, lg.attack_direction, sw.attack_direction_pct) : "",
      sw.swing_length != null ? buildSwingLengthGauge(sw.swing_length, lg.swing_length, sw.swing_length_pct) : "",
      sw.swing_path_tilt != null ? buildSwingTiltGauge(sw.swing_path_tilt, lg.swing_path_tilt, sw.swing_path_tilt_pct) : "",
    ].join("");
    const noTracking = sw.attack_angle == null && sw.swing_length == null && sw.swing_path_tilt == null;
    mount.innerHTML = `
      <div class="card swing-field-card">
        ${buildFieldSprayChart(sf.lf, sf.cf, sf.rf, sf.locations, sf.highlight_side, sf.highlight_opacity)}
        <div class="gauge-grid">
          ${gauges}
        </div>
        ${noTracking ? `<div class="movement-plot-caption">Bat tracking starts in 2023.</div>` : ""}
        <div id="similar-players-mount"></div>
      </div>
    `;
  }
}

// Similar Players - shared by both roles (Movement Plot card for pitchers,
// Swing & Field card for batters share the same #similar-players-mount id,
// mutually exclusive since only one role renders at a time). Fetched
// separately from the main player payload (its own endpoint, its own
// season-spanning pool - see api/routers/similar_players.py) rather than
// blocking the rest of the card on it; renders into the placeholder div
// left inside renderRightPanel's per-role markup above.
async function renderSimilarPlayers() {
  const mount = document.getElementById("similar-players-mount");
  if (!mount) return;
  const role = state.mode === "pitcher" ? "pitcher" : "batter";
  // Doesn't vary with split at all (no split param in the URL) - cached
  // separately from the main player payload (keyed without split) so
  // toggling ALL/L/R never re-fetches an answer that can't have changed.
  const cacheKey = `${state.playerId}|${role}|${state.season}`;
  let d = similarPlayersCache.get(cacheKey);
  if (!d) {
    try {
      d = await getJSON(`/api/player/${state.playerId}/similar?role=${role}&season=${state.season}`);
    } catch (err) {
      mount.innerHTML = `<div class="sp-title">SIMILAR PLAYERS</div><div class="sp-empty">${LOAD_ERROR}</div>`;
      return;
    }
    similarPlayersCache.set(cacheKey, d);
  }
  if (!mount.isConnected) return; // another player's card has replaced this one
  if (!d.qualified || !d.comps.length) {
    mount.innerHTML = `
      <div class="sp-title">SIMILAR PLAYERS</div>
      <div class="sp-empty">Not enough playing time this season to compare.</div>
    `;
    return;
  }
  const cards = d.comps
    .map((c) => {
      const teamLogo = c.team_id ? `<img class="sp-team-logo" src="https://www.mlbstatic.com/team-logos/${c.team_id}.svg" onerror="this.style.visibility='hidden'" />` : "";
      const headshot = c.player_id
        ? `<img class="sp-headshot" src="https://img.mlbstatic.com/mlb-photos/image/upload/d_people:generic:headshot:67:current.png/w_120,q_auto:best/v1/people/${c.player_id}/headshot/67/current" alt="${c.name || ""}" />`
        : "";
      const url = `index.html?player_id=${c.player_id}&season=${c.season}&role=${role}`;
      return `
        <div class="sp-comp" role="button" tabindex="0" onclick="location.href='${url}'">
          ${headshot}
          ${teamLogo}
          <a class="sp-comp-name" href="${url}" onclick="event.stopPropagation()">${c.name || "Unknown"}</a>
          <div class="sp-comp-season">${c.season}</div>
        </div>
      `;
    })
    .join("");
  mount.innerHTML = `
    <div class="sp-title">SIMILAR PLAYERS <span class="sp-subtitle">closest career comps, any season</span></div>
    <div class="sp-row">${cards}</div>
  `;
}
