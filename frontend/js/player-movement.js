// Player page, pitchers: movement plot, approach angle, Tunnel+ pairs and the plot's height alignment.

// Arm-side-adjusted HB (positive = arm side, for EITHER hand, per Savant's
// own convention - see caption) makes a RHP and a LHP plot identically,
// which is exactly the "looks the same" complaint. Mirroring HB back to an
// absolute/catcher's-eye view for lefties specifically (negate hb here, and
// only here - the raw data/summary table stay arm-side-adjusted, matching
// Savant) is what actually makes them look different, the way a real
// scatter of pitch shapes would if you were standing behind the plate.
function buildMovementPlotSVG(points, armAngle, throws, peerMovement) {
  const size = 440, pad = 40;
  const plotSize = size - pad * 2;
  const domain = 25;
  const mirror = throws === "L" ? -1 : 1;

  const toSvgX = (hb) => pad + ((hb + domain) / (2 * domain)) * plotSize;
  const toSvgY = (ivb) => pad + ((domain - ivb) / (2 * domain)) * plotSize;

  let armLine = "";
  if (armAngle !== null && armAngle !== undefined) {
    // A normal arm angle is 0 (sidearm) to 90 (pure overhand) - both cos and
    // sin are non-negative in that range, so the line only ever needs to run
    // from the origin OUT to that one point - the old version also drew the
    // mirrored ray into the opposite (meaningless) quadrant.
    const rad = (armAngle * Math.PI) / 180;
    const r = domain;
    const x1 = toSvgX(0), y1 = toSvgY(0);
    const x2 = toSvgX(mirror * r * Math.cos(rad)), y2 = toSvgY(r * Math.sin(rad));
    const labelAnchor = x2 > x1 ? "start" : "end";
    const labelDx = x2 > x1 ? 6 : -6;
    armLine = `
      <line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="#aaa" stroke-width="3" stroke-dasharray="6,4"/>
      <text x="${x2 + labelDx}" y="${y2 - 4}" font-size="12" font-weight="700" fill="#888" text-anchor="${labelAnchor}">${armAngle.toFixed(0)}&#176;</text>
    `;
  }

  const circles = points
    .map((p) => {
      const color = pitchColor(p.pitch_type);
      return `<circle cx="${toSvgX(mirror * p.hb)}" cy="${toSvgY(p.ivb)}" r="3.6" fill="${color}" fill-opacity="0.9" stroke="rgba(0,0,0,0.45)" stroke-width="0.75"/>`;
    })
    .join("");

  // One big translucent "average movement" circle per pitch type, drawn
  // UNDER the individual dots - centered on the REAL LEAGUE-WIDE average
  // movement for that pitch type among OTHER pitchers whose own arm angle
  // is within +/-3deg of this pitcher's (peerMovement, from
  // similar_arm_angle_movement() - a real delivery-comparable peer group,
  // not this pitcher's own self-referential mean, which is what this used
  // to show). Falls back to this pitcher's own average for a pitch type
  // with no qualifying peer data (rare - only if nobody else in the league
  // throws it from a similar slot). Radius still scaled to THIS pitcher's
  // own point spread (a tight pitch gets a small circle, a slider with more
  // break-to-break variance a bigger one) - the peer group only moves the
  // circle's CENTER, not its size. Sized up ~30% from the original per
  // direction.
  const byType = {};
  points.forEach((p) => (byType[p.pitch_type] ||= []).push(p));
  const pxPerInch = plotSize / (2 * domain);
  const avgCircles = Object.entries(byType)
    .map(([pt, pts]) => {
      const n = pts.length;
      const ownHb = pts.reduce((s, p) => s + p.hb, 0) / n;
      const ownIvb = pts.reduce((s, p) => s + p.ivb, 0) / n;
      const peer = peerMovement && peerMovement[pt];
      const mHb = peer ? peer.hb : ownHb;
      const mIvb = peer ? peer.ivb : ownIvb;
      const varHb = pts.reduce((s, p) => s + (p.hb - ownHb) ** 2, 0) / n;
      const varIvb = pts.reduce((s, p) => s + (p.ivb - ownIvb) ** 2, 0) / n;
      const spreadIn = Math.sqrt((varHb + varIvb) / 2);
      const r = Math.max(18.2, Math.min(62.4, spreadIn * pxPerInch * 1.82));
      const color = pitchColor(pt);
      const title = peer
        ? `<title>League average at a similar arm angle (${peer.n_pitchers} pitchers, ${peer.n_pitches} pitches)</title>`
        : "";
      return `<circle cx="${toSvgX(mirror * mHb).toFixed(1)}" cy="${toSvgY(mIvb).toFixed(1)}" r="${r.toFixed(1)}" fill="${color}" fill-opacity="0.16" stroke="${color}" stroke-opacity="0.4" stroke-width="1.5">${title}</circle>`;
    })
    .join("");

  // Numeric ticks every 10in across the domain on both axes, replacing the
  // old bottom pitch-type legend (removed - the summary table/usage widget
  // in the side column already identify each pitch type by color).
  const TICK_STEP = 10;
  let ticks = "";
  for (let v = -domain; v <= domain; v += TICK_STEP) {
    if (v === 0) continue;
    const tx = toSvgX(mirror * v), ty = toSvgY(v);
    ticks += `
      <line x1="${tx}" y1="${toSvgY(0) - 4}" x2="${tx}" y2="${toSvgY(0) + 4}" stroke="#999" stroke-width="1"/>
      <text x="${tx}" y="${toSvgY(0) + 16}" font-size="10" text-anchor="middle" fill="var(--text-muted)">${v}</text>
      <line x1="${toSvgX(0) - 4}" y1="${ty}" x2="${toSvgX(0) + 4}" y2="${ty}" stroke="#999" stroke-width="1"/>
      <text x="${toSvgX(0) - 8}" y="${ty + 3}" font-size="10" text-anchor="end" fill="var(--text-muted)">${v}</text>
    `;
  }

  // Bottom margin tightened (was size+26, a 60px+ gap below the plot's own
  // bottom edge for one line of axis-title text) - moved the "Horizontal
  // Break" title up closer to the plot instead, freeing real vertical
  // footprint for the Similar Players section below this card's row (see
  // renderRightPanel) without touching the card's own overall height.
  const bottomMargin = 16;
  return `
    <svg viewBox="0 0 ${size} ${size + bottomMargin}" width="100%" height="100%" preserveAspectRatio="xMidYMid meet" style="display:block;">
      <rect x="0" y="0" width="${size}" height="${size + bottomMargin}" fill="transparent"/>
      <line x1="${toSvgX(-domain)}" y1="${toSvgY(0)}" x2="${toSvgX(domain)}" y2="${toSvgY(0)}" stroke="#999" stroke-width="1"/>
      <line x1="${toSvgX(0)}" y1="${toSvgY(-domain)}" x2="${toSvgX(0)}" y2="${toSvgY(domain)}" stroke="#999" stroke-width="1"/>
      ${ticks}
      ${armLine}
      ${avgCircles}
      ${circles}
      <text x="${size / 2}" y="${size + 11}" font-size="12" text-anchor="middle" fill="var(--text-muted)">Horizontal Break (in)</text>
      <text x="12" y="${size / 2}" font-size="12" text-anchor="middle" fill="var(--text-muted)" transform="rotate(-90 12 ${size / 2})">Induced Vertical Break (in)</text>
    </svg>
  `;
}

// Rubber-position indicator: a simple mound-rubber bar viewed from the
// catcher/umpire's perspective, with the "foot" highlighted at his real
// average release position (raw, field-relative release_pos_x - NOT
// arm-side-adjusted, since "which side of the rubber" is a fixed physical
// fact shared by every pitcher regardless of throwing hand - some pitchers
// deliberately work from the extreme edge of the rubber for a better angle
// against a given batter hand, independent of which arm they throw with).
//
// Sign convention CORRECTED after a real bug: NEGATIVE plate_x/release_pos_x
// is the 3B side, POSITIVE is the 1B side - the opposite of what was first
// assumed here from a misread of the Statcast docs. Confirmed against real
// data, not just documentation: RHP sinkers (textbook "tail in on a RHH's
// hands") average plate_x=-0.17 vs RHH, RHP sliders (textbook "run away
// from a same-side hitter") average plate_x=+0.52 - only consistent if
// negative is the 3B/RHH side. Matches the canonical PITCHf/x definition
// too (origin at the catcher facing the pitcher, negative = catcher's left
// = 3B side). Clamped to a generous +/-3ft range since release point (arm
// reach/extension) spans wider than actual foot placement on the 24in
// rubber - a rough, honest indicator, not a precise foot-plant measurement.
// Top-down "approach angle" cartoon: mound at top, plate at bottom,
// dotted straight line from pitcher's season-avg release_pos_x to plate
// center. release_pos_x is field-relative (negative = 3B side, positive =
// 1B side). This is a simplified visual — NOT the physics HAA from
// compute_haa(); that's a per-pitch trajectory number. This widget stays
// what it's always been (season-avg lateral release position), just drawn
// honestly as a straight release-to-plate line.
//
// ViewBox reuses GAUGE_VB (140×90) so it scales and aligns like every
// gauge in player-swing.js.
const APPROACH_RANGE_FT = 3; // clamp range ±3 ft

// Tertile cutoffs on |angle| (degrees, atan2(release_pos_x, 55ft)) across all
// qualified (>=100 pitches) pitchers in the 2026 season, both hands pooled:
// 33rd pct ~= 1.7°, 67th pct ~= 2.3° - rounded to one decimal. Splits the
// league into three roughly-even, honestly-labeled groups instead of an
// arbitrary round number.
const APPROACH_STRAIGHT_MAX_DEG = 1.7;
const APPROACH_STEEP_MAX_DEG = 2.3;

function buildApproachAngleSVG(releasePosX, throws, angleDeg, percentile) {
  if (releasePosX === null || releasePosX === undefined) return "";
  const v = Math.max(-APPROACH_RANGE_FT, Math.min(APPROACH_RANGE_FT, releasePosX));

  // Layout within 140×90 viewBox:
  // Mound row at y=18, plate row at y=76, field spans x=15..125 (110px wide)
  const fieldX1 = 15, fieldX2 = 125, fieldMid = (fieldX1 + fieldX2) / 2;
  const fieldW = fieldX2 - fieldX1;
  const moundY = 18, plateY = 76;

  // Map release_pos_x to SVG x: negative (3B side) → left of center
  // raw field-relative: 0 ft = center (x=fieldMid), +3ft = 1B = right
  const releaseX = fieldMid + (v / APPROACH_RANGE_FT) * (fieldW / 2);

  // Three-tier descriptive label, mapped off the real |angle| tertiles above.
  // Direction (3B/1B side) comes from the sign of release_pos_x itself.
  const side = releasePosX < 0 ? "3B" : "1B";
  const absAngle = angleDeg !== null && angleDeg !== undefined ? Math.abs(angleDeg) : null;
  let sideLabel;
  if (absAngle === null) sideLabel = "";
  else if (absAngle < APPROACH_STRAIGHT_MAX_DEG) sideLabel = "Straight Up";
  else if (absAngle < APPROACH_STEEP_MAX_DEG) sideLabel = `Steep ${side}`;
  else sideLabel = `Extreme ${side}`;

  const angleLabel = angleDeg !== null && angleDeg !== undefined ? `${angleDeg >= 0 ? "+" : ""}${angleDeg.toFixed(1)}°` : "";
  const pctLabel = percentile !== null && percentile !== undefined
    ? `${ordinal(Math.round(percentile))} percentile`
    : "";

  // Mound: filled circle (at the release point) + a separate rubber
  // rectangle fixed at true dead-center of the mound - the rubber doesn't
  // move with the pitcher's release point, the circle does.
  const moundR = 7;
  const rubberW = 9, rubberH = 2.5;
  // Home plate: simple pentagon approximation (flat top, pointed bottom)
  const pw = 10, ph = 8, px = fieldMid, py = plateY;
  const platePath = `M${px - pw/2},${py - ph/2} L${px + pw/2},${py - ph/2} L${px + pw/2},${py} L${px},${py + ph/2} L${px - pw/2},${py} Z`;

  // Angle text at the line's midpoint, pushed perpendicular off the line
  // itself (not just nudged up) so the dashes never run through the digits.
  const lineX1 = releaseX, lineY1 = moundY + moundR, lineX2 = fieldMid, lineY2 = plateY - ph / 2;
  const midX = (lineX1 + lineX2) / 2, midY = (lineY1 + lineY2) / 2;
  const dx = lineX2 - lineX1, dy = lineY2 - lineY1;
  const len = Math.hypot(dx, dy) || 1;
  const perpOffset = 9;
  const labelX = midX + (-dy / len) * perpOffset;
  const labelY = midY + (dx / len) * perpOffset;

  return `
    <div class="rubber-widget">
      <div class="pitch-usage-title">Approach Angle${throws ? ` (${throws}HP)` : ""}</div>
      <svg viewBox="${GAUGE_VB}" width="100%" style="max-width:220px; display:block; margin:0 auto;">
        <text x="${fieldX1}" y="10" font-size="8" fill="var(--text-muted)" font-weight="700">3B</text>
        <text x="${fieldX2 - 10}" y="10" font-size="8" fill="var(--text-muted)" font-weight="700">1B</text>
        <circle cx="${releaseX.toFixed(1)}" cy="${moundY}" r="${moundR}" fill="var(--text-muted)" fill-opacity="0.25" stroke="var(--text-muted)" stroke-width="1.5"/>
        <rect x="${(fieldMid - rubberW / 2).toFixed(1)}" y="${(moundY - rubberH / 2).toFixed(1)}" width="${rubberW}" height="${rubberH}" rx="0.5" fill="var(--text-muted)"/>
        <line x1="${releaseX.toFixed(1)}" y1="${moundY + moundR}" x2="${fieldMid}" y2="${plateY - ph/2}"
              stroke="var(--accent)" stroke-width="2" stroke-dasharray="4,3"/>
        ${angleLabel ? `<text x="${labelX.toFixed(1)}" y="${labelY.toFixed(1)}" font-size="8" fill="var(--accent)" font-weight="700" text-anchor="middle">${angleLabel}</text>` : ""}
        <path d="${platePath}" fill="var(--surface)" stroke="var(--text-muted)" stroke-width="1.5"/>
      </svg>
      <div class="gauge-avg" style="text-align:center; margin-top:2px;">${sideLabel}</div>
      ${pctLabel ? `<div style="font-size:9px; color:var(--text-muted); text-align:center; margin-top:2px;">${pctLabel}</div>` : ""}
      <div style="font-size:9px; color:var(--text-muted); text-align:center; margin-top:4px; line-height:1.3; padding:0 4px;">
        Release to the middle of the plate, ignoring movement.
      </div>
    </div>
  `;
}

function buildMovementSummaryTable(summary) {
  const rows = summary
    .map((s) => `
      <tr>
        <td class="pitch-type-cell" style="background:${pitchColor(s.pitch_type)};">${s.pitch_type}</td>
        <td>${s.ivb.toFixed(1)}</td>
        <td>${s.hb.toFixed(1)}</td>
      </tr>
    `)
    .join("");
  return `
    <table class="data-table movement-summary-table">
      <thead><tr><th>Pitch</th><th>IVB</th><th>HB</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

function buildTunnelingPairsTable(pairs) {
  if (!pairs || !pairs.length) return "";
  // Display-only: drops the Divergence/Break columns. Capped at the top 8 pairs by composite_score
  // (already sorted desc by the backend), regardless of usage.
  const shown = pairs.slice(0, 8);
  const rows = shown.map((p) => {
    const dot = (type) => `<span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${pitchColor(type)};"></span>`;
    return `<tr title="${pitchFullName(p.type_a)} / ${pitchFullName(p.type_b)}">
      <td style="padding:4px 0;white-space:nowrap;font-size:13px;">${dot(p.type_a)} ${p.type_a}<span style="margin:0 4px;color:var(--text-muted);">/</span>${dot(p.type_b)} ${p.type_b}</td>
      <td style="padding:4px 5px;text-align:right;font-weight:600;">${p.composite_score.toFixed(0)}</td>
    </tr>`;
  }).join("");
  return `
    <div class="tunneling-pairs-widget rubber-widget">
      <div class="pitch-usage-title">TUNNEL+ PAIRS</div>
      <table style="width:100%;border-collapse:collapse;font-size:16px;">
        <thead>
          <tr style="border-bottom:1px solid var(--border);">
            <th style="text-align:left;padding:4px 0;">Pair</th>
            <th style="text-align:right;padding:4px 5px;" title="Tunnel+ composite score (plus-scale; higher = better tunnel)">Tunnel+</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>
    </div>
  `;
}

// The Movement Plot (row = SVG + side column) otherwise sizes itself off
// `.movement-plot-card`'s own 400px min-height, which is taller than Last 5
// Outings naturally needs - shrink the ROW down to Last 5's real height
// instead of padding something to stretch up to it, so the SVG itself (and
// the whole card) actually gets shorter, not just the space below it.
// Skipped below the 900px breakpoint where the layout stacks to one column
// and the two cards are no longer side-by-side.
function _alignMovementPlotToLast5() {
  if (window.innerWidth <= 900) return;
  const last5 = document.getElementById("last-5-mount");
  const row = document.querySelector(".movement-plot-row");
  const sideCol = document.querySelector(".movement-plot-side-col");
  if (!last5 || !row || !sideCol) return;

  // Reset any previous forcing before measuring natural positions/sizes.
  row.style.height = "";
  row.style.flex = "";
  last5.style.paddingBottom = "";

  const rowTop = row.getBoundingClientRect().top;
  const last5Rect = last5.getBoundingClientRect();

  // Side column's own real content need (summary table + Approach Angle +
  // however many Tunnel+ Pairs rows survived) - read off its first/last
  // child's own box, which stays true to the content's natural size even
  // while the column itself is being stretched or shrunk by its flex
  // parent, unlike sideCol's own getBoundingClientRect().
  const kids = sideCol.children;
  const sideColContent = kids.length
    ? kids[kids.length - 1].getBoundingClientRect().bottom - kids[0].getBoundingClientRect().top
    : 0;

  // Normally the plot shrinks DOWN to Last 5's bottom edge (the common
  // case - Last 5 is fixed at 5 rows, the plot has real headroom to give
  // up). Only when the side column genuinely needs more room than that
  // (lots of pitch types/pairs) does Last 5 get padded instead, so the two
  // bottoms still land on the same pixel without the side column's content
  // spilling into Similar Players below it.
  const last5BasedHeight = last5Rect.bottom - rowTop;
  const target = Math.max(sideColContent, last5BasedHeight);
  if (target <= 0) return;
  row.style.flex = "0 0 auto";
  row.style.height = `${target}px`;
  if (target > last5BasedHeight) last5.style.paddingBottom = `${target - last5BasedHeight}px`;
}

// Last 5 Outings' bottom edge can keep drifting for a bit after the first
// call above - other async content elsewhere on the page (headshots, team
// logos) still loading in and reflowing things. Re-run on a short settle
// schedule rather than once, so the final height reflects the page's
// actually-settled layout instead of a mid-reflow snapshot.
function _scheduleAlignSettle() {
  [0, 300, 700, 1200, 2000, 3500].forEach((ms) => setTimeout(_alignMovementPlotToLast5, ms));
}
