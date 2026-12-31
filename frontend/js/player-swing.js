// Player page, hitters: spray chart and swing gauges.

// Real spray chart, Savant-style, HITS ONLY (outs are not plotted - this
// chart is about where the ball actually lands when he connects, not a
// full batted-ball scatter). Every hit plotted at its real field-relative
// landing spot and real distance (NOT wall-clamped - a HR by definition
// cleared the fence somewhere, and a real double can legitimately travel
// farther than this player's own shortest homer, so both are free to
// render past the drawn wall line), colored by real hit type (single/
// double/triple orange/blue/yellow, HR pink - real events string from the
// backend, not a distance guess). Every dot's ANGLE is still defensively
// clamped to +/-45 degrees so it's always within/on the foul lines, which
// are themselves drawn out to the farthest real dot rather than stopping
// at the fence corner. A thick brown wall is drawn at the edge of the field.
// The pull/oppo side the batter favors is shaded red (the ONE highlighted
// region - the field is otherwise a single uniform green, no other fill
// color variation), opacity scaled by how pronounced the lean is
// (highlight_side/highlight_opacity come from player_page.py's
// field_zone_pcts - the SAME hand-adjusted angle that drives the Attack
// Direction gauge's dot/label, so this highlight can never visually
// disagree with that gauge). Separately, whichever third has the most
// real raw batted-ball distribution (plain lf/cf/rf%, can legitimately be
// CF) gets its own bold gold OUTLINE on top (a stroke, not a fill, so it
// doesn't add a second field color). Sits at the TOP of the Swing & Field
// card, nudged down a few px from the card's own top edge.
function buildFieldSprayChart(lfPct, cfPct, rfPct, locations, highlightSide, highlightOpacity) {
  const baseSize = 440; // widened from 400 per direction
  const homeY = 372;
  const scale = 1.55;
  // Wall placed at this player's own CLOSEST real home run - every one of
  // his real homers is then guaranteed to sit on or beyond the fence by
  // construction (not just "most," which a fixed leaguewide radius could
  // never promise for every individual player). Falls back to the old
  // fixed leaguewide calibration (125, see git history for how that number
  // was derived) only for the rare case of a player with zero real HRs
  // this season, since there's nothing of his own to anchor to.
  const hrDists = (locations || [])
    .filter((p) => p.is_hr)
    .map((p) => Math.hypot(p.x, p.y));
  const fenceR = (hrDists.length ? Math.min(...hrDists) : 125) * scale;
  // Clip implausible outlier coordinates before sizing the canvas. Statcast's
  // hc_x/hc_y occasionally contains data errors that produce a distance far
  // beyond any real hit; without a cap the canvas inflates and the fence wall
  // shrinks to a pixel. 2.2× the fence radius in raw units is safe headroom:
  // the longest real hits land at ≈1.5× the shortest HR distance.
  const maxValidRaw = (fenceR / scale) * 2.2;

  // Dots are no longer wall-clamped (see the dots map below) - a real HR by
  // definition cleared the fence SOMEWHERE, and a real double can
  // legitimately have traveled farther than this player's own SHORTEST
  // homer (all fenceR really represents), so both now render at their real,
  // technical distance even past the drawn wall. That means the canvas has
  // to size itself off the farthest real dot, not just fenceR, or a deep
  // shot would get clipped outside the SVG's own viewBox - `size`/`homeX`
  // below only grow past the widened baseline when a real dot actually
  // needs the room. Outlier distances are capped at maxValidRaw.
  const allDists = (locations || []).map((p) => Math.min(Math.hypot(p.x, p.y), maxValidRaw) * scale);
  const maxDist = Math.max(fenceR, ...allDists, 0);
  const halfWidthNeeded = maxDist * Math.sin(Math.PI / 4) + 24;
  const size = Math.max(baseSize, halfWidthNeeded * 2);
  const homeX = size / 2;

  const onCircle = (deg, r) => {
    const rad = (deg * Math.PI) / 180;
    return [homeX + Math.sin(rad) * r, homeY - Math.cos(rad) * r];
  };

  const [flx, fly] = onCircle(-45, fenceR);
  const [frx, fry] = onCircle(45, fenceR);
  const [dlx, dly] = onCircle(-15, fenceR);
  const [drx, dry] = onCircle(15, fenceR);
  // Foul lines are drawn out to the farthest real dot (not just the fence
  // corners) so a HR/double plotted past the wall still visually sits
  // inside them, per direction ("all dots within or on the foul lines").
  const foulLineR = maxDist + 15;
  const [foulLx, foulLy] = onCircle(-45, foulLineR);
  const [foulRx, foulRy] = onCircle(45, foulLineR);
  let fenceArc = "";
  for (let d = -45; d <= 45; d += 5) {
    const [ax, ay] = onCircle(d, fenceR);
    fenceArc += ` L ${ax.toFixed(1)},${ay.toFixed(1)}`;
  }

  // ONE highlighted wedge only (the favored pull/oppo lean side) - the
  // field is otherwise a single uniform color per direction, so the
  // unfavored/opposite-side wedge (previously drawn in blue) was removed
  // rather than leaving two colored regions on the field.
  const wedgeArc = (side) => {
    const [d0x, d0y] = side === "lf" ? [flx, fly] : [drx, dry];
    const [d1x, d1y] = side === "lf" ? [dlx, dly] : [frx, fry];
    const from = side === "lf" ? -45 : 15;
    let arc = "";
    for (let d = from; d <= from + 30; d += 5) {
      const [ax, ay] = onCircle(d, fenceR);
      arc += ` L ${ax.toFixed(1)},${ay.toFixed(1)}`;
    }
    return `<path d="M ${homeX},${homeY} L ${d0x.toFixed(1)},${d0y.toFixed(1)}${arc} L ${d1x.toFixed(1)},${d1y.toFixed(1)} Z" fill="#dc2626" fill-opacity="${(0.12 + 0.38 * (highlightOpacity || 0)).toFixed(2)}"/>`;
  };
  let highlightWedge = "";
  if (highlightSide === "lf" || highlightSide === "rf") highlightWedge += wedgeArc(highlightSide);

  // Whichever third actually has the most real batted-ball distribution
  // (plain lf/cf/rf%, not the hand-adjusted pull/oppo angle above - can
  // legitimately be CF, which the pull/oppo wedges above never highlight)
  // gets a bold gold OUTLINE, not a fill - drawn on top of everything else
  // so it stays legible regardless of what fill color already sits under it.
  const distMax = Math.max(lfPct, cfPct, rfPct);
  const distSide = distMax === lfPct ? "lf" : distMax === rfPct ? "rf" : "cf";
  const distRange = { lf: [-45, -15], cf: [-15, 15], rf: [15, 45] }[distSide];
  let distArc = "";
  for (let d = distRange[0]; d <= distRange[1]; d += 5) {
    const [ax, ay] = onCircle(d, fenceR);
    distArc += ` L ${ax.toFixed(1)},${ay.toFixed(1)}`;
  }
  const [dm0x, dm0y] = onCircle(distRange[0], fenceR);
  const [dm1x, dm1y] = onCircle(distRange[1], fenceR);
  const distOutline = `<path d="M ${homeX},${homeY} L ${dm0x.toFixed(1)},${dm0y.toFixed(1)}${distArc} L ${dm1x.toFixed(1)},${dm1y.toFixed(1)} Z" fill="none" stroke="#e6c200" stroke-width="3.5" stroke-linejoin="round"/>`;

  // Singles orange, doubles blue, triples yellow, HR unchanged (pink -
  // doesn't collide with any of the three new colors) - per direction.
  const HIT_COLORS = { single: "#f97316", double: "#2563eb", triple: "#eab308" };
  // Real, technical distance - NOT wall-clamped (reverted per direction: a
  // HR by definition cleared the fence somewhere, and a real double can
  // legitimately travel farther than this player's own shortest homer, so
  // both should be free to render past the drawn wall line instead of
  // being pulled in to sit on it). The only clamp left is angular, not
  // radial: every dot's real angle is capped to +/-45 degrees so it's
  // guaranteed to land within or on the foul lines - real batted-ball hit
  // locations should already satisfy this by construction (a "hit" can't
  // be a foul ball), so this is a defensive safety net, not a correction
  // expected to actually trigger.
  const dots = (locations || [])
    .map((p) => {
      const rawDist = Math.hypot(p.x, p.y);
      if (rawDist === 0) return "";
      const dist = Math.min(rawDist, maxValidRaw);
      const angle = Math.max(-45, Math.min(45, (Math.atan2(p.x, p.y) * 180) / Math.PI));
      const [sx, sy] = onCircle(angle, dist * scale);
      if (p.is_hr) {
        return `<circle cx="${sx.toFixed(1)}" cy="${sy.toFixed(1)}" r="5" fill="#ec4899" stroke="#fff" stroke-width="1.5"/>`;
      }
      const color = HIT_COLORS[p.event] || HIT_COLORS.single;
      return `<circle cx="${sx.toFixed(1)}" cy="${sy.toFixed(1)}" r="3.5" fill="${color}" fill-opacity="0.85" stroke="#fff" stroke-width="1"/>`;
    })
    .join("");

  const labelAt = (deg, text) => {
    const [lx, ly] = onCircle(deg, fenceR * 0.66);
    return `<text x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" font-size="17" fill="white" text-anchor="middle" font-weight="bold" style="paint-order:stroke; stroke:#00000066; stroke-width:3px;">${text}</text>`;
  };

  // The field/dots only ever occupy the bottom ~half of this canvas (home
  // plate sits at y=372, and even the shallowest realistic fence apex
  // rarely reaches above y~150) - the rest was pure blank sky, real
  // "negative space" being collapsed per direction. Cropped dynamically off
  // maxDist (the farthest real dot, not just fenceR - see above) so a deep
  // shot never gets clipped above the visible area either.
  const cropTop = Math.max(0, homeY - maxDist - 24);
  const cropH = size - cropTop;

  // Infield, drawn to scale: Statcast's hit-coordinate units are ~2.5 ft, so
  // `scale` px per unit puts one foot at scale/2.5 px. Bases 90 ft apart, the
  // mound 60.5 ft from home, the infield dirt reaching ~95 ft from the mound.
  // Clipped to fair territory; drawn above the pull/oppo shading and below the
  // foul lines and dots. Bases are drawn a little larger than true size so
  // they stay visible.
  const pxFt = scale / 2.5;
  const moundY = homeY - 60.5 * pxFt;
  const baseOff = 63.64 * pxFt; // first/third base: 90 ft along the foul lines
  const baseY = homeY - baseOff;
  const secondY = homeY - 127.28 * pxFt;
  const baseSq = (bx, by) =>
    `<rect x="${(bx - 3.5).toFixed(1)}" y="${(by - 3.5).toFixed(1)}" width="7" height="7" fill="#fff" transform="rotate(45 ${bx.toFixed(1)} ${by.toFixed(1)})"/>`;
  const infield = `
      <clipPath id="spray-fair"><path d="M ${homeX},${homeY} L ${foulLx.toFixed(1)},${foulLy.toFixed(1)} L ${foulRx.toFixed(1)},${foulRy.toFixed(1)} Z"/></clipPath>
      <g clip-path="url(#spray-fair)">
        <circle cx="${homeX}" cy="${moundY.toFixed(1)}" r="${(95 * pxFt).toFixed(1)}" fill="#c9a06b"/>
        <circle cx="${homeX}" cy="${homeY}" r="${(13 * pxFt + 3).toFixed(1)}" fill="#c9a06b"/>
        <polygon points="${homeX},${homeY - 12} ${(homeX + baseOff - 5).toFixed(1)},${baseY.toFixed(1)} ${homeX},${(secondY + 6).toFixed(1)} ${(homeX - baseOff + 5).toFixed(1)},${baseY.toFixed(1)}" fill="#5b8c3a"/>
        <circle cx="${homeX}" cy="${moundY.toFixed(1)}" r="${(9 * pxFt + 1).toFixed(1)}" fill="#c9a06b"/>
      </g>
      ${baseSq(homeX + baseOff, baseY)}${baseSq(homeX - baseOff, baseY)}${baseSq(homeX, secondY)}
      <rect x="${homeX - 3}" y="${(moundY - 1).toFixed(1)}" width="6" height="2" fill="#fff"/>`;

  return `
    <div style="display:flex; justify-content:center; margin-top:14px;">
    <svg viewBox="0 ${cropTop.toFixed(1)} ${size} ${cropH.toFixed(1)}" width="100%" style="max-width:480px; background:transparent;">
      <path d="M ${homeX},${homeY} L ${flx.toFixed(1)},${fly.toFixed(1)}${fenceArc} L ${frx.toFixed(1)},${fry.toFixed(1)} Z" fill="#5b8c3a"/>
      ${highlightWedge}
      ${infield}
      <line x1="${homeX}" y1="${homeY}" x2="${foulLx.toFixed(1)}" y2="${foulLy.toFixed(1)}" stroke="#fff" stroke-width="2"/>
      <line x1="${homeX}" y1="${homeY}" x2="${foulRx.toFixed(1)}" y2="${foulRy.toFixed(1)}" stroke="#fff" stroke-width="2"/>
      <line x1="${homeX}" y1="${homeY}" x2="${dlx.toFixed(1)}" y2="${dly.toFixed(1)}" stroke="#ffffff99" stroke-width="1" stroke-dasharray="4,3"/>
      <line x1="${homeX}" y1="${homeY}" x2="${drx.toFixed(1)}" y2="${dry.toFixed(1)}" stroke="#ffffff99" stroke-width="1" stroke-dasharray="4,3"/>
      <path d="M ${flx.toFixed(1)},${fly.toFixed(1)}${fenceArc}" fill="none" stroke="#5c4a3a" stroke-width="5" stroke-linecap="round"/>
      <path d="M ${flx.toFixed(1)},${fly.toFixed(1)}${fenceArc}" fill="none" stroke="#8b7355" stroke-width="2" stroke-linecap="round"/>
      ${dots}
      ${distOutline}
      ${labelAt(-30, `LF ${lfPct.toFixed(0)}%`)}
      ${labelAt(0, `CF ${cfPct.toFixed(0)}%`)}
      ${labelAt(30, `RF ${rfPct.toFixed(0)}%`)}
      <path d="M ${homeX - 13},${homeY} L ${homeX},${homeY - 13} L ${homeX + 13},${homeY} L ${homeX},${homeY + 7} Z" fill="#e8e2d0" stroke="#3a5f27" stroke-width="1.5"/>
    </svg>
    </div>
  `;
}

// --- Swing gauges (Attack Angle / Attack Direction / Swing Length / Swing
// Tilt) - small SVG diagrams pairing this player's real value against the
// league average, in the same visual language as the reference card.
//
// Attack Angle and Swing Tilt measure genuinely different things (the
// bat's angle at the INSTANT of contact vs. the tilt of the swing's whole
// arc/plane through the zone) but a plain rotating needle made both gauges
// look like the same idea. Fixed by giving each concept its own visual
// grammar: Attack Angle draws a rigid bat crossing a FIXED PIVOT point (a
// point-in-time reading), while Swing Tilt is drawn as a fading, widening
// TRAIL along a curve (the same ghost-trail motif this page already uses
// for "a path traveled," not a
// single instant).
function fmtDeg(v) {
  return v === null || v === undefined ? "-" : `${Math.round(v)}°`; // toFixed(0) would print "-0°"
}
// --- Archetypes: a small, fun, honest label per gauge based on how far this
// player's value sits from the league average - not another data source,
// just a plain-language read of the same number already shown below it.
function archetypeChip(label) {
  return label ? `<div class="gauge-archetype">${label}</div>` : "";
}
// All four archetype functions below share one cutoff convention (0-30th
// percentile = low-end label, 70th-100th = high-end label, everything
// between = the middle label) - purely a function of the metric's own
// percentile, nothing else (no raw-value thresholds, no vs-league-average
// gap). Real MLB values cluster tightly enough on most of these that a
// fixed-unit threshold rarely triggered for anyone; percentile always
// spreads players across all three buckets regardless of how tight the
// underlying raw-value distribution is.
function attackAngleArchetype(pct) {
  if (pct == null) return "";
  if (pct <= 30) return "Groundball Merchant";
  if (pct >= 70) return "Scoopy";
  return "Line Drive";
}
function attackDirectionArchetype(pct) {
  // attack_direction's percentile is a plain rank (None polarity: no
  // inherent better/worse), so low percentile = most-negative = most pull,
  // high = most-positive = most oppo, by construction.
  if (pct == null) return "";
  if (pct <= 30) return "Pull-Side Pop";
  if (pct >= 70) return "Gets It Deep";
  return "Spray Hitter";
}
function swingLengthArchetype(pct) {
  if (pct == null) return "";
  if (pct <= 30) return "Handsy";
  if (pct >= 70) return "Long Swinger";
  return "Textbook";
}

// Deliberately NOT a needle/dial (that read as "the same idea" as Swing
// Path Tilt's curve). Instead: a fixed ball at a fixed point, and the BAT
// drawn as a solid bar physically crossing through it, tilted by the angle
// - "the bat's angle at the instant it collides with the ball," a impact
// snapshot rather than any kind of rotating gauge. GROUND/LOFT labels replace
// the old horizontal reference line's ambiguity about what "0" means.
// All four swing gauges below share the same SVG viewBox (140x90) and the
// same top/bottom label y-positions (12 / 84) so their graphics line up
// row-to-row in the 2x2 grid instead of each card's content sitting at a
// different height because its own SVG had a different aspect ratio.
const GAUGE_VB = "0 0 140 90";
const GAUGE_TOP_Y = 12, GAUGE_BOTTOM_Y = 84, GAUGE_MID_Y = 45;

function buildAttackAngleGauge(value, leagueAvg, pct) {
  const v = Math.max(-30, Math.min(45, value ?? 0));
  const contactX = 68, contactY = GAUGE_MID_Y, halfLen = 26;
  // SVG y grows DOWNWARD, so a positive (loft) angle needs a NEGATIVE
  // screen slope (right end higher = smaller y). halfLen kept short enough
  // (26) that even the max +/-45deg angle can't reach the label rows above/
  // below (worst case dy = 26*sin(45)=18.4, well clear of GAUGE_TOP_Y/
  // GAUGE_BOTTOM_Y) - a real, previously-shipped overlap bug at the old
  // halfLen=36 on a shorter viewBox.
  const rad = (v * Math.PI) / 180;
  const dx = halfLen * Math.cos(rad), dy = halfLen * Math.sin(rad);
  const x1 = contactX - dx, y1 = contactY + dy;
  const x2 = contactX + dx, y2 = contactY - dy;
  return `
    <div class="gauge-card">
      ${archetypeChip(attackAngleArchetype(pct))}
      <div class="gauge-title">Attack Angle</div>
      <div class="gauge-body">
        <svg viewBox="${GAUGE_VB}" width="100%" style="max-width:220px;">
          <text x="4" y="${GAUGE_TOP_Y}" font-size="9" fill="var(--text-muted)" font-weight="700">LOFT</text>
          <line x1="15" y1="${GAUGE_MID_Y}" x2="125" y2="${GAUGE_MID_Y}" stroke="var(--border)" stroke-width="1.5" stroke-dasharray="3,3"/>
          <text x="4" y="${GAUGE_BOTTOM_Y}" font-size="9" fill="var(--text-muted)" font-weight="700">GROUND</text>
          <line x1="${x1.toFixed(1)}" y1="${y1.toFixed(1)}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}" stroke="#8b5a2b" stroke-width="5" stroke-linecap="round"/>
          <circle cx="${contactX}" cy="${contactY}" r="6.5" fill="#fff" stroke="#dc2626" stroke-width="2.5"/>
        </svg>
        <div class="gauge-value">${fmtDeg(value)}</div>
        <div class="gauge-avg">MLB avg: ${fmtDeg(leagueAvg)}${pct != null ? ` &middot; ${fmtPct(pct)}` : " &middot; Not qualified"}</div>
      </div>
    </div>
  `;
}

const ATTACK_DIRECTION_RANGE = 15; // degrees either way; nearly every batter's season average is inside it

function buildAttackDirectionGauge(value, leagueAvg, pct) {
  const v = Math.max(-ATTACK_DIRECTION_RANGE, Math.min(ATTACK_DIRECTION_RANGE, value ?? 0));
  const frac = (v + ATTACK_DIRECTION_RANGE) / (2 * ATTACK_DIRECTION_RANGE); // 0=full pull, 1=full oppo
  const cx = 15 + frac * 110;
  return `
    <div class="gauge-card">
      ${archetypeChip(attackDirectionArchetype(pct))}
      <div class="gauge-title">Attack Direction</div>
      <div class="gauge-body">
        <svg viewBox="${GAUGE_VB}" width="100%" style="max-width:220px;">
          <text x="4" y="${GAUGE_TOP_Y}" font-size="9" fill="var(--forest-light)" font-weight="700">PULL</text>
          <text x="112" y="${GAUGE_TOP_Y}" font-size="9" fill="var(--text-muted)" font-weight="700">OPPO</text>
          <line x1="15" y1="${GAUGE_MID_Y}" x2="125" y2="${GAUGE_MID_Y}" stroke="var(--border)" stroke-width="2"/>
          <line x1="70" y1="${GAUGE_MID_Y - 6}" x2="70" y2="${GAUGE_MID_Y + 6}" stroke="var(--border)" stroke-width="1.5"/>
          <circle cx="${cx.toFixed(1)}" cy="${GAUGE_MID_Y}" r="5" fill="#dc2626"/>
        </svg>
        <div class="gauge-value">${fmtDeg(value)}</div>
        <div class="gauge-avg">MLB avg: ${fmtDeg(leagueAvg)}${pct != null ? ` &middot; ${fmtPct(pct)}` : " &middot; Not qualified"}</div>
      </div>
    </div>
  `;
}

function fmtFt(v) {
  return v === null || v === undefined ? "-" : `${v.toFixed(1)} ft`;
}
function fmtPct(v) {
  return v === null || v === undefined ? "" : `${ordinal(Math.round(v))} percentile`;
}

// Swing Length replaces Swing Path Tilt (see player_page.py comments) - a
// simple horizontal bar filling to this swing's length against a fixed
// reasonable range, same "gauge-card" visual language as the others.
const SWING_LENGTH_MIN = 5.5, SWING_LENGTH_MAX = 8.5;

function buildSwingLengthGauge(value, leagueAvg, pct) {
  // Slider fill is driven by PERCENTILE (50th = half full), not the raw
  // value against a fixed range - same reasoning as Bat Speed's needle:
  // real swing lengths cluster tightly, so a raw-value fill barely moves
  // for most players. Falls back to the value-based fill only if this
  // player has no percentile (shouldn't normally happen).
  const frac = pct != null
    ? Math.max(0, Math.min(100, pct)) / 100
    : (Math.max(SWING_LENGTH_MIN, Math.min(SWING_LENGTH_MAX, value ?? SWING_LENGTH_MIN)) - SWING_LENGTH_MIN) / (SWING_LENGTH_MAX - SWING_LENGTH_MIN);
  const barX = 15, barW = 110, barY = GAUGE_MID_Y - 7;
  const fillW = frac * barW;
  return `
    <div class="gauge-card">
      ${archetypeChip(swingLengthArchetype(pct))}
      <div class="gauge-title">Swing Length</div>
      <div class="gauge-body">
        <svg viewBox="${GAUGE_VB}" width="100%" style="max-width:220px;">
          <text x="4" y="${GAUGE_TOP_Y}" font-size="9" fill="var(--text-muted)" font-weight="700">SHORT</text>
          <text x="98" y="${GAUGE_TOP_Y}" font-size="9" fill="var(--text-muted)" font-weight="700">LONG</text>
          <rect x="${barX}" y="${barY}" width="${barW}" height="14" rx="7" fill="var(--surface)" stroke="var(--border)"/>
          <rect x="${barX}" y="${barY}" width="${fillW.toFixed(1)}" height="14" rx="7" fill="#8b5a2b"/>
          <circle cx="${(barX + fillW).toFixed(1)}" cy="${GAUGE_MID_Y}" r="7" fill="#fff" stroke="#8b5a2b" stroke-width="2.5"/>
        </svg>
        <div class="gauge-value">${fmtFt(value)}</div>
        <div class="gauge-avg">MLB avg: ${fmtFt(leagueAvg)}${pct != null ? ` &middot; ${fmtPct(pct)}` : " &middot; Not qualified"}</div>
      </div>
    </div>
  `;
}

function swingTiltArchetype(pct) {
  if (pct == null) return "";
  if (pct <= 30) return "Worm Burner";
  if (pct >= 70) return "Golfer";
  return "Good Tilt";
}

// Swing Tilt replaces Bat Speed here (bat speed is still shown elsewhere -
// this slot is for the shape of the swing plane, not its velocity). Drawn
// as a fading comet trail sweeping from the hands (pivot) out toward the
// bat head - "a path traveled through the zone," not a single instant
// (that's Attack Angle's job: a rigid bat crossing a fixed point). Same
// angle convention as the fixed Attack Angle gauge (positive = steeper,
// right end rises, SVG y grows downward so sin(v) is subtracted).
// A real bat silhouette (handle + tapered barrel, not just a straight
// line/trail) pivoting from a fixed "hands" point near the top-left, tilted
// by the swing plane's real angle - FLAT keeps the barrel level/pointing
// right, STEEP droops it DOWNWARD (a steeper swing plane cuts down through
// the zone more, not up - previously this rotated the bat upward for
// steeper values, backwards from the real mechanic). Distinct from Attack
// Angle's short rigid bat-crossing-a-ball (a point-in-time contact reading)
// by being a longer, full-bat shape swept from a fixed pivot - "the plane
// the whole swing travels through," not an instant.
function buildSwingTiltGauge(value, leagueAvg, pct) {
  const v = Math.max(0, Math.min(55, value ?? 0));
  const pivotX = 18, pivotY = GAUGE_TOP_Y + 10;
  // Two dashed reference rays FROM the pivot (the white dot), not a single
  // fixed line independent of it - FLAT is a true 0deg horizontal through
  // the dot, STEEP is drawn at the real league-average tilt angle (same
  // rotation convention as the bat below: positive degrees droops the ray
  // downward), so the two rays double as "what flat looks like" and "what
  // average looks like" for comparing this player's own bat angle against.
  const REF_LEN = 80;
  const flatX2 = pivotX + REF_LEN, flatY2 = pivotY;
  const lgRad = ((leagueAvg ?? 0) * Math.PI) / 180;
  const lgX2 = pivotX + REF_LEN * Math.cos(lgRad);
  const lgY2 = pivotY + REF_LEN * Math.sin(lgRad);
  return `
    <div class="gauge-card">
      ${archetypeChip(swingTiltArchetype(pct))}
      <div class="gauge-title">Swing Tilt</div>
      <div class="gauge-body">
        <svg viewBox="${GAUGE_VB}" width="100%" style="max-width:220px;">
          <line x1="${pivotX}" y1="${pivotY}" x2="${flatX2.toFixed(1)}" y2="${flatY2.toFixed(1)}" stroke="var(--border)" stroke-width="1.5" stroke-dasharray="3,3"/>
          <text x="${(flatX2 - 26).toFixed(1)}" y="${(flatY2 - 5).toFixed(1)}" font-size="9" fill="var(--text-muted)" font-weight="700">FLAT</text>
          <line x1="${pivotX}" y1="${pivotY}" x2="${lgX2.toFixed(1)}" y2="${lgY2.toFixed(1)}" stroke="var(--border)" stroke-width="1.5" stroke-dasharray="3,3"/>
          <text x="${(lgX2 - 10).toFixed(1)}" y="${(lgY2 + 13).toFixed(1)}" font-size="9" fill="var(--text-muted)" font-weight="700">STEEP</text>
          <g transform="rotate(${v.toFixed(1)} ${pivotX} ${pivotY})">
            <rect x="${pivotX}" y="${pivotY - 3}" width="36" height="6" rx="3" fill="#8b5a2b"/>
            <rect x="${pivotX + 30}" y="${pivotY - 4.5}" width="36" height="9" rx="4.5" fill="#8b5a2b"/>
          </g>
          <circle cx="${pivotX}" cy="${pivotY}" r="4" fill="#fff" stroke="#8b5a2b" stroke-width="2"/>
        </svg>
        <div class="gauge-value">${fmtDeg(value)}</div>
        <div class="gauge-avg">MLB avg: ${fmtDeg(leagueAvg)}${pct != null ? ` &middot; ${fmtPct(pct)}` : " &middot; Not qualified"}</div>
      </div>
    </div>
  `;
}
