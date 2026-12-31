// Player page, left panel: hit zones (hitters) and pitch locations (pitchers).

// Hit Zones - real xwOBA per 3x3 strike-zone cell, toggleable by pitch
// type, replacing the batter's old percentile left-panel slot (percentiles
// moved to the shared full-width row below, matching pitchers). PITCHER'S
// VIEW now (was Catcher's View - switched per direction, to match the
// Pitch Locations card's own convention rather than deliberately diverge
// from it). The backend's zone_idx (row*3+col) is still computed from raw,
// unmirrored plate_x (see api/routers/hitzones.py) - the mirror is applied
// PURELY at render time here, by flipping which screen column each col
// lands in (2-col instead of col), same "mirror only in toSvgX" pattern
// buildPitchLocationsSVG already uses, so the backend's zone numbering
// never has to change. Opponent-hand split comes from the page's own main
// ALL/L/R toggle, not a separate local one. Silhouette flanks BOTH sides of
// the zone, same structural layout as the Pitch Locations card's two
// batter boxes (just the same player mirrored on each side here, not two
// different batters) - zone drawn at a fixed, roomy box rather than its
// real (very narrow) aspect ratio so per-cell numbers stay legible, shrunk
// moderately from an earlier oversized version and vertically centered on
// the silhouette's own hip height (roughly 55% of body height up from the
// feet - a standard anthropometric approximation, not this specific image's
// measured pixels) rather than the whole card's midpoint, so the zone sits
// at a visually plausible height relative to the batter it's drawn beside.
const HITZONE_W = 460, HITZONE_H = 320;
const HITZONE_IMG_ASPECT = 435 / 1262;
// Shrunk ~30% both dimensions per direction (was 150x180) - label font
// sizes below are scaled down by the same 0.7 factor to match.
const HITZONE_ZONE_W = 150, HITZONE_ZONE_H = 180;
const HITZONE_HIP_FRAC = 0.55;
// Very slight downward nudge per direction - everything else about the
// zone's position/size is unchanged from before the (reverted) shrink.
const HITZONE_ZONE_Y_SHIFT = 6;
let currentHitZonePitchType = "ALL";
const HITZONE_MIN_PA = 5; // a cell with fewer plate appearances than this gets no colour

function xwobaColor(xwoba) {
  if (xwoba === null || xwoba === undefined) return "var(--surface)";
  // .200-.500 xwOBA mapped to the full blue(bad)-grey-red(good) range - a
  // realistic span for a per-zone (often small-sample) split rather than a
  // season aggregate, which would compress almost everyone into one end.
  const pct = Math.max(0, Math.min(100, ((xwoba - 0.2) / (0.5 - 0.2)) * 100));
  return gradientColor(pct, 0.8);
}

function buildHitZonesSVG(d) {
  const groundY = HITZONE_H - 15;
  const boxW = 120, boxH = HITZONE_H - 40;
  const imgH = boxH * 0.92 * 1.10, imgW = imgH * HITZONE_IMG_ASPECT;
  const leftBoxX0 = 10, rightBoxX1 = HITZONE_W - 10;

  const zoneX0 = HITZONE_W / 2 - HITZONE_ZONE_W / 2;
  const hipY = groundY - HITZONE_HIP_FRAC * imgH;
  const zoneTopY = hipY - HITZONE_ZONE_H / 2 + HITZONE_ZONE_Y_SHIFT;
  const cellW = HITZONE_ZONE_W / 3, cellH = HITZONE_ZONE_H / 3;

  const cells = (d.cells[currentHitZonePitchType] || []);
  const cellsHtml = cells
    .map((c) => {
      const row = Math.floor(c.zone / 3), rawCol = c.zone % 3;
      const col = 2 - rawCol; // pitcher's view mirror - see module comment above
      const x = zoneX0 + col * cellW, y = zoneTopY + row * cellH;
      const label = c.xwoba !== null ? c.xwoba.toFixed(3).replace(/^0/, "") : "-";
      return `
        <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${cellW.toFixed(1)}" height="${cellH.toFixed(1)}"
              fill="${xwobaColor(c.n_pa >= HITZONE_MIN_PA ? c.xwoba : null)}" stroke="var(--surface-alt)" stroke-width="2.5" />
        <text x="${(x + cellW / 2).toFixed(1)}" y="${(y + cellH / 2 + 6).toFixed(1)}" font-size="19" font-weight="800"
              text-anchor="middle" fill="var(--forest-dark)">${label}</text>
        <text x="${(x + cellW / 2).toFixed(1)}" y="${(y + cellH / 2 + 24).toFixed(1)}" font-size="10.5"
              text-anchor="middle" fill="var(--text-muted)">${c.n_pa} PA</text>
      `;
    })
    .join("");

  // Only ONE silhouette should ever be visible - the side he batted from in
  // this selection (a switch hitter has two) - not the same image mirrored onto both sides. Same left/right-by-hand
  // convention the Pitch Locations chart uses (RHH box = right box on screen
  // under Pitcher's View), so the invisible box is opacity 0 exactly like that
  // chart's inactive side, not a second copy of the same real person.
  const lhhFile = "batter_L.png", rhhFile = "batter_R.png";
  // Dashed batter's-box outline, same visual treatment as the Pitch
  // Locations card's own batterBox() - was missing here entirely, drawn
  // regardless of which side is active (matching that card's convention of
  // showing both boxes, only the silhouette image itself toggling opacity).
  const boxTop = groundY - boxH;
  const silhouette = (x0, x1, file, active) => {
    const imgX = (x0 + x1) / 2 - imgW / 2, imgY = groundY - imgH;
    return `<image href="img/${file}" x="${imgX.toFixed(1)}" y="${imgY.toFixed(1)}" width="${imgW.toFixed(1)}" height="${imgH.toFixed(1)}" opacity="${active ? 1 : 0}" preserveAspectRatio="xMidYMax meet" />`;
  };
  return `
    <svg viewBox="0 0 ${HITZONE_W} ${HITZONE_H}" width="100%" style="max-width:500px; display:block; margin:0 auto;">
      <rect x="0" y="0" width="${HITZONE_W}" height="${HITZONE_H}" fill="var(--surface-alt)" />
      ${silhouette(leftBoxX0, leftBoxX0 + boxW, lhhFile, d.stand === "L")}
      ${silhouette(rightBoxX1 - boxW, rightBoxX1, rhhFile, d.stand !== "L")}
      <rect x="${zoneX0.toFixed(1)}" y="${zoneTopY.toFixed(1)}" width="${HITZONE_ZONE_W}" height="${HITZONE_ZONE_H}"
            fill="none" stroke="var(--forest-dark)" stroke-width="2.5" />
      ${cellsHtml}
    </svg>
  `;
}

// Hit zones and pitch locations share the left panel. An answer that arrives after another player, season or
// split was picked is for the old one, so it is not drawn. Returns null when there is nothing to draw.
let leftPanelRequestId = 0;
async function leftPanelData(cache, key, url) {
  const requestId = ++leftPanelRequestId;
  try {
    const d = cache.get(key) || await fetchShared(cache, key, url);
    return requestId === leftPanelRequestId ? d : null;
  } catch (err) {
    if (requestId === leftPanelRequestId) {
      document.getElementById("left-panel-mount").innerHTML = `<div class="card"><div class="empty-state">${LOAD_ERROR}</div></div>`;
    }
    return null;
  }
}

async function renderHitZones() {
  const mount = document.getElementById("left-panel-mount");
  const cacheKey = `${state.playerId}|${state.season}|${state.split}`;
  const d = await leftPanelData(hitzoneCache, cacheKey, `/api/hitzones/${state.playerId}?season=${state.season}&split=${state.split}`);
  if (!d) return;
  if (!d.has_data) {
    mount.innerHTML = `<div class="card"><div class="empty-state">No qualifying at-bats for this selection.</div></div>`;
    return;
  }
  if (!d.cells[currentHitZonePitchType]) currentHitZonePitchType = "ALL";
  // Order: fastballs → offspeed → breaking; filter out <1% of total pitches
  const PITCH_DISPLAY_ORDER = ["FF","SI","FA","FC","FT","CH","FS","SL","CU","ST","KC","SV","CS","SP"];
  const totalPitches = (d.cells["ALL"] || []).reduce((s, c) => s + (c.n || 0), 0);
  const filteredTypes = d.pitch_types.filter(pt => {
    const ptTotal = (d.cells[pt] || []).reduce((s, c) => s + (c.n || 0), 0);
    return totalPitches === 0 || ptTotal / totalPitches >= 0.01;
  }).sort((a, b) => {
    const ia = PITCH_DISPLAY_ORDER.indexOf(a), ib = PITCH_DISPLAY_ORDER.indexOf(b);
    return (ia < 0 ? 999 : ia) - (ib < 0 ? 999 : ib);
  });
  const pitchTypes = ["ALL", ...filteredTypes];
  // Centered (not the shared left-panel header's default flex-end) and
  // each pitch-type button tinted with a translucent wash of that pitch's
  // own color (pitchColor(), same palette the movement plot/pitch usage
  // bar use) - "ALL" gets no tint, it isn't one pitch type.
  const toggleHtml = `
    <div class="toggle-group toggle-group-sm" id="hitzone-pt-toggle">
      ${pitchTypes.map((pt) => {
        const active = pt === currentHitZonePitchType;
        const style = pt === "ALL" ? "" : `style="background:${hexToRgba(pitchColor(pt), active ? 0.85 : 0.22)}; border-color:${pitchColor(pt)}; color:${active ? "#fff" : "var(--text)"};"`;
        return `<button data-value="${pt}" class="${active ? "active" : ""}" ${style}>${pt}</button>`;
      }).join("")}
    </div>
  `;
  mount.innerHTML = `
    <div class="card pitch-locations-card">
      <div class="pitch-locations-header hitzone-header-centered">${toggleHtml}</div>
      <div class="heatmap-subtitle">Pitcher's View</div>
      <div class="heatmap-wrap">${buildHitZonesSVG(d)}</div>
      <div class="heatmap-caption">xwOBA by zone. The zone is drawn wider than it really is.</div>
    </div>
  `;
  document.getElementById("hitzone-pt-toggle").addEventListener("click", (e) => {
    const btn = e.target.closest("button");
    if (!btn || btn.dataset.value === currentHitZonePitchType) return;
    currentHitZonePitchType = btn.dataset.value;
    renderHitZones();
  });
}

// Pitch Locations - integrated into the player page's left-column slot for
// pitchers. The left/right orientation was wrong twice before; read the sign
// convention note above the pitching rubber drawing in player-movement.js before changing it. One dot
// per pitch TYPE at its own season-average (plate_x, plate_z), radius from
// its own spread. Colored via the shared pitchColor() palette so a pitch
// type reads consistently against the movement plot elsewhere on this page.
// Z_MAX_FT deliberately tight (was 6.3, full batter-height headroom left
// over from when a standing silhouette lived in this chart) - nothing
// renders above roughly the zone top plus a small margin any more, so that
// headroom was pure dead space. W/H are separate (not one square SIZE) so
// the card can be short without also cramping the two batter boxes
// horizontally.
const HEATMAP_X_RANGE_FT = 5.3, HEATMAP_Z_MIN_FT = 0, HEATMAP_Z_MAX_FT = 4.3;
const HEATMAP_W = 460, HEATMAP_H = 310, HEATMAP_PAD_X = 30, HEATMAP_PAD_TOP = 10, HEATMAP_PAD_BOTTOM = 24;
const HEATMAP_DOT_R_MIN = 5, HEATMAP_DOT_R_MAX = 13;
const HEATMAP_ABS_SPREAD_MIN_FT = 0.85, HEATMAP_ABS_SPREAD_MAX_FT = 1.5;
const HEATMAP_BOX_INNER_FT = 1.3, HEATMAP_BOX_OUTER_FT = 4.1;
const HEATMAP_TOTAL_W = HEATMAP_W;

function buildPitchLocationsSVG(d, split, usage) {
  const plotW = HEATMAP_W - HEATMAP_PAD_X * 2;
  const plotH = HEATMAP_H - HEATMAP_PAD_TOP - HEATMAP_PAD_BOTTOM;
  const padX = HEATMAP_PAD_X;
  // X is MIRRORED (negated) - pitcher-facing chart, and pitcher's view is
  // the mirror image of catcher's view. RHH (3B side, negative plate_x)
  // renders on the pitcher's RIGHT - confirmed directly, not re-derived
  // from scratch (see MEMORY for the real data + user-confirmed geometry
  // behind this).
  const toSvgX = (x) => padX + ((-x + HEATMAP_X_RANGE_FT) / (2 * HEATMAP_X_RANGE_FT)) * plotW;
  const toSvgZ = (z) => HEATMAP_PAD_TOP + plotH - ((z - HEATMAP_Z_MIN_FT) / (HEATMAP_Z_MAX_FT - HEATMAP_Z_MIN_FT)) * plotH;
  const groundY = toSvgZ(HEATMAP_Z_MIN_FT);

  const zxA = toSvgX(-d.plate_width_ft / 2), zxB = toSvgX(d.plate_width_ft / 2);
  const zx0 = Math.min(zxA, zxB), zx1 = Math.max(zxA, zxB);
  const zz0 = toSvgZ(d.sz_bot), zz1 = toSvgZ(d.sz_top);

  const rhhA = toSvgX(-HEATMAP_BOX_OUTER_FT), rhhB = toSvgX(-HEATMAP_BOX_INNER_FT);
  const rhhX0 = Math.min(rhhA, rhhB), rhhX1 = Math.max(rhhA, rhhB);
  const lhhA = toSvgX(HEATMAP_BOX_INNER_FT), lhhB = toSvgX(HEATMAP_BOX_OUTER_FT);
  const lhhX0 = Math.min(lhhA, lhhB), lhhX1 = Math.max(lhhA, lhhB);
  const BATTER_IMG_ASPECT = 435 / 1262;
  // Fit to the dashed batter box (not blown up past it to force an exact
  // knee/zone-bottom pixel match - tried that, it made the silhouette
  // dramatically bigger than the box, which looked wrong) - sized up only
  // slightly from the original (1.0x the box height, was 0.92x) and
  // anchored with its FEET on the real ground (groundY, z=0), not
  // repositioned based on the zone. Because the box itself already runs
  // from just above the real zone top down to the real ground, a figure
  // that fills it feet-to-head naturally has its knee fall in roughly the
  // right neighborhood of the zone's real bottom edge without needing to
  // override the box's own size to force an exact match.
  const boxTop = zz1 - 6;
  const boxH = groundY - boxTop;
  const imgH = boxH * 1.10;
  const imgW = imgH * BATTER_IMG_ASPECT;

  // Zone (and every pitch dot, which is positioned relative to it) shifted
  // down as a whole so the zone's real bottom edge (zz0/sz_bot) lands
  // exactly on THIS silhouette's own knee - the silhouette itself is
  // untouched (still fit-to-box, feet on the ground, per the fix above).
  // A pure vertical SHIFT (not a rescale) so the zone's real height and
  // every dot's real position relative to IT are preserved exactly -
  // this only changes where on the card that real data is drawn, not the
  // data itself (the "in zone"/chase-etc. classifications are already
  // computed server-side from the raw numbers, unaffected by this). Knee
  // height reuses the exact same KNEE_FRAC_FROM_FEET/imgH the silhouette
  // above is built from, so the two stay consistent if imgH ever changes.
  const KNEE_FRAC_FROM_FEET = 0.26;
  const kneeY = groundY - KNEE_FRAC_FROM_FEET * imgH;
  const zoneShift = kneeY - zz0;
  const zoneDrawZ0 = zz0 + zoneShift, zoneDrawZ1 = zz1 + zoneShift;

  const batterBox = (x0, x1, label, active) => {
    const imgX = (x0 + x1) / 2 - imgW / 2;
    const imgY = groundY - imgH;
    // batter_L.png is the left-handed hitter, batter_R.png the right-handed one.
    const file = label === "RHH" ? "batter_R.png" : "batter_L.png";
    const inner = `<image href="img/${file}" x="${imgX.toFixed(1)}" y="${imgY.toFixed(1)}" width="${imgW.toFixed(1)}" height="${imgH.toFixed(1)}" opacity="${active ? 1 : 0}" preserveAspectRatio="xMidYMax meet" />`;
    return inner;
  };
  const showRHH = split !== "L";

  // Pitch usage vs the CURRENT split, drawn as a rounded pill-shaped
  // stacked bar centered INSIDE the opposite/empty batter box (the one
  // whose silhouette is invisible for this split) rather than in a lane
  // outside the boxes - that box is otherwise just dead space. A clipPath
  // rounds the stacked segments together (a plain per-segment rx would
  // leave hard corners at internal segment boundaries), then a separate
  // stroked rounded-rect on top draws the white border requested.
  const usageBar = (x0, x1) => {
    if (!usage || !usage.length) return "";
    const boxTop = zz1 - 6;
    const barW = 42;
    const barX = (x0 + x1) / 2 - barW / 2;
    const barTop = boxTop + 10, barBottom = groundY - 6, barH = barBottom - barTop;
    const rx = barW / 2;
    const key = showRHH ? "vs_r" : "vs_l";
    let y = barBottom;
    const segs = usage
      .map((u) => {
        const val = u[key] || 0;
        const h = Math.max(0, (val / 100) * barH);
        const segY = y - h;
        y = segY;
        // Borderless (no stroke outline) and bigger, per direction - was a
        // dark stroke outline at 9.5px.
        const label = h > 13
          ? `<text x="${(barX + barW / 2).toFixed(1)}" y="${(segY + h / 2 + 4).toFixed(1)}" font-size="12.5" font-weight="800" text-anchor="middle" fill="#fff">${val.toFixed(0)}%</text>`
          : "";
        return `<rect x="${barX.toFixed(1)}" y="${segY.toFixed(1)}" width="${barW}" height="${h.toFixed(1)}" fill="${pitchColor(u.pitch_type)}"><title>${u.pitch_type} ${val.toFixed(0)}%</title></rect>${label}`;
      })
      .join("");
    const clipId = `usage-clip-${showRHH ? "r" : "l"}`;
    // "USAGE" label above the bar/box - same side as the bar itself, so it
    // moves with it when the active batter hand toggles.
    const usageLabel = `<text x="${(barX + barW / 2).toFixed(1)}" y="${(boxTop - 8).toFixed(1)}" font-size="10" font-weight="800" letter-spacing="0.6" text-anchor="middle" fill="var(--text-muted)">USAGE</text>`;
    return `
      ${usageLabel}
      <clipPath id="${clipId}"><rect x="${barX.toFixed(1)}" y="${barTop.toFixed(1)}" width="${barW}" height="${barH.toFixed(1)}" rx="${rx.toFixed(1)}"/></clipPath>
      <g clip-path="url(#${clipId})">
        <rect x="${barX.toFixed(1)}" y="${barTop.toFixed(1)}" width="${barW}" height="${barH.toFixed(1)}" fill="var(--surface)"/>
        ${segs}
      </g>
      <rect x="${barX.toFixed(1)}" y="${barTop.toFixed(1)}" width="${barW}" height="${barH.toFixed(1)}" rx="${rx.toFixed(1)}" fill="none" stroke="#fff" stroke-width="2.5"/>
    `;
  };
  const usageBarsHtml = showRHH ? usageBar(lhhX0, lhhX1) : usageBar(rhhX0, rhhX1);

  // Don't draw an average-location dot for a pitch type thrown less than 5%
  // of the time to the currently-active batter hand - a location built from
  // a handful of pitches isn't meaningfully "his location for this pitch
  // against this hand." Only excludes when usage data positively says
  // <5%; a pitch type with no usage entry at all still renders (better to
  // show it than silently drop real location data over a data gap).
  const usageKey = showRHH ? "vs_r" : "vs_l";
  const usageByType = Object.fromEntries((usage || []).map((u) => [u.pitch_type, u]));
  const qualifyingPitches = d.pitches.filter((p) => {
    const u = usageByType[p.pitch_type];
    return !u || (u[usageKey] ?? 0) >= 5;
  });

  const dots = [...qualifyingPitches].sort((a, b) => b.spread - a.spread)
    .map((p) => {
      const cx = toSvgX(p.mean_x), cz = toSvgZ(p.mean_z) + zoneShift;
      // Sized by league-wide command percentile for THIS pitch type when
      // there's enough of a league sample to rank it (command_pct is null
      // below MIN_PITCHES_FOR_COMMAND_PCT server-side) - smallest dot =
      // best-commanded (100th percentile) version of that pitch in the
      // league, biggest = worst (0th). Falls back to the pitcher's own raw
      // spread, scaled against a fixed absolute range, only when a real
      // league percentile isn't available for that type.
      let r;
      if (p.command_pct != null) {
        const frac = 1 - p.command_pct / 100;
        r = HEATMAP_DOT_R_MIN + (HEATMAP_DOT_R_MAX - HEATMAP_DOT_R_MIN) * frac;
      } else {
        const frac = (p.spread - HEATMAP_ABS_SPREAD_MIN_FT) / (HEATMAP_ABS_SPREAD_MAX_FT - HEATMAP_ABS_SPREAD_MIN_FT);
        r = HEATMAP_DOT_R_MIN + (HEATMAP_DOT_R_MAX - HEATMAP_DOT_R_MIN) * Math.max(0, Math.min(1, frac));
      }
      const color = pitchColor(p.pitch_type);
      const title = p.command_pct != null
        ? `<title>${p.pitch_type} command: ${ordinal(Math.round(p.command_pct))} percentile league-wide (this pitch type)</title>`
        : "";
      return `
        <circle cx="${cx.toFixed(1)}" cy="${cz.toFixed(1)}" r="${r.toFixed(1)}" fill="${color}" stroke="#fff" stroke-width="1">${title}</circle>
        <text x="${cx.toFixed(1)}" y="${(cz - r - 5).toFixed(1)}" font-size="11" font-weight="700" text-anchor="middle" fill="${color}" style="paint-order:stroke; stroke:var(--surface-alt); stroke-width:3px;">${p.pitch_type}</text>
      `;
    })
    .join("");

  return `
    <svg viewBox="0 0 ${HEATMAP_TOTAL_W} ${HEATMAP_H}" width="100%" style="max-width:500px; display:block; margin:0 auto;">
      <rect x="0" y="0" width="${HEATMAP_TOTAL_W}" height="${HEATMAP_H}" fill="var(--surface-alt)" />
      ${usageBarsHtml}
      ${batterBox(lhhX0, lhhX1, "LHH", !showRHH)}
      ${batterBox(rhhX0, rhhX1, "RHH", showRHH)}
      <rect x="${zx0.toFixed(1)}" y="${zoneDrawZ1.toFixed(1)}" width="${(zx1 - zx0).toFixed(1)}" height="${(zoneDrawZ0 - zoneDrawZ1).toFixed(1)}"
            fill="none" stroke="var(--forest-dark)" stroke-width="2" />
      <line x1="${padX}" y1="${groundY}" x2="${HEATMAP_TOTAL_W - padX}" y2="${groundY}" stroke="var(--border)" stroke-width="1.5" />
      ${dots}
    </svg>
  `;
}

let currentPitchUsage = null; // vs_l/vs_r per pitch type, set in loadPlayer() - read here since this
                               // function re-renders on its own local toggles without a fresh /api/player fetch

async function renderPitchLocations() {
  const mount = document.getElementById("left-panel-mount");
  const cacheKey = `${state.playerId}|${state.season}|${state.heatmapSplit}`;
  const d = await leftPanelData(heatmapCache, cacheKey, `/api/heatmaps/${state.playerId}?season=${state.season}&split=${state.heatmapSplit}`);
  if (!d) return;
  // Card-local toggle - independent of the page's main split toggle, but
  // the main toggle overrides it when set to a real L/R value (see
  // splitToggle's click handler). Re-bound after every render since the
  // buttons themselves get replaced.
  const toggleHtml = `
    <div class="toggle-group toggle-group-sm" id="heatmap-split-toggle">
      <button data-value="R" class="${state.heatmapSplit === "R" ? "active" : ""}">vs RHH</button>
      <button data-value="L" class="${state.heatmapSplit === "L" ? "active" : ""}">vs LHH</button>
    </div>
  `;
  mount.innerHTML = `
    <div class="card pitch-locations-card">
      <div class="pitch-locations-header">
        ${toggleHtml}
      </div>
      ${d.has_data ? `
        <div class="heatmap-subtitle">Pitcher View</div>
        <div class="heatmap-wrap">${buildPitchLocationsSVG(d, state.heatmapSplit, currentPitchUsage)}</div>
        <div class="heatmap-caption">${d.n_pitches} pitches. One dot per pitch type at its average spot. Smaller dot = better command. Types under 5% are hidden.</div>
      ` : `<div class="empty-state">No pitch-location data for this selection.</div>`}
    </div>
  `;
  document.getElementById("heatmap-split-toggle").addEventListener("click", async (e) => {
    const btn = e.target.closest("button");
    if (!btn || btn.dataset.value === state.heatmapSplit) return;
    state.heatmapSplit = btn.dataset.value;
    await renderPitchLocations();
  });
}
