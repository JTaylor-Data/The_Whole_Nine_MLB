// Player page: the header card and IL badge, percentile bars, last 5 games and the pitch-type table.

// The header card: photo, name, team logos, season stats, Stuff+, archetype and injury badges.
function renderPlayerCard(data) {
  // A player traded during the season gets every team's logo, in the order he joined them.
  const teams = data.teams && data.teams.length ? data.teams : data.team_id ? [{ team_id: data.team_id, abbr: "" }] : [];
  const logosHtml = teams.map((t) => `<img src="https://www.mlbstatic.com/team-logos/${t.team_id}.svg" alt="${t.abbr}" title="${t.abbr}" onerror="this.style.display='none'" />`).join("");
  const statBlocks = data.card
    .map((c) => `<div class="stat-block"><div class="stat-block-label">${c.label}</div><div class="stat-block-value">${c.value}</div></div>`)
    .join("");

  // Archetype and Stuff+ share the top-right slot (.player-card-stuff) -
  // moved back here per direction, after a brief stint next to the name.
  // A player only ever has one badge kind active (pitchers get stuff_plus,
  // batters get archetype), so they never collide.
  let archetypeHtml = "";
  let stuffHtml = "";
  if (data.badge && data.badge.kind === "archetype") {
    archetypeHtml = `<div class="badge badge-inline" title="${data.badge.description}"><div class="badge-label">ARCHETYPE</div><div class="badge-value">${data.badge.value}</div></div>`;
  }
  // The model scores (Stuff+, Deception+, Location+) as one strip: large numbers with a colored left edge,
  // on a 70-130 color scale where 100 is average.
  const plusBadgeAlt = (label, badge) => {
    if (!badge) return "";
    const pct = badge.value !== null && badge.value !== undefined ? Math.min(100, Math.max(0, (badge.value - 70) / 60 * 100)) : 50;
    const color = badge.value !== null && badge.value !== undefined ? stuffColor(pct) : "var(--text-muted)";
    return `
      <div class="plus-scorecard-item" style="border-left-color:${color};">
        <div class="plus-scorecard-value" style="color:${color};">${badge.value_str}</div>
        <div class="plus-scorecard-label">${label}</div>
      </div>
    `;
  };
  function buildPlusPlaquesAlt(cardData, badgeFn) {
    if (!cardData.badge || cardData.badge.kind !== "stuff_plus") return "";
    return `
      <div class="plus-scorecard-row">
        ${badgeFn("STUFF+", cardData.badge)}
        ${badgeFn("DECEPTION+", cardData.deception_badge)}
        ${badgeFn("LOCATION+", cardData.location_badge)}
      </div>
    `;
  }
  if (data.badge && data.badge.kind === "stuff_plus") {
    stuffHtml = buildPlusPlaquesAlt(data, plusBadgeAlt);
  }

  // One plain line under the name: position (or pitcher role), height, weight, age, handedness.
  // Anything with no data is left out.
  const isPitcher = data.role === "pitcher";
  const metaParts = [
    isPitcher ? data.handedness : data.position,
    data.height,
    data.weight ? `${data.weight} lb` : null,
    data.age != null ? `Age ${data.age}` : null,
    isPitcher ? (data.throws ? `Throws ${data.throws}` : null) : (data.bats ? `B/T ${data.bats}/${data.throws || "-"}` : null),
  ].filter((v) => v != null && v !== "");
  const metaHtml = metaParts.length ? `<div class="player-card-meta">${metaParts.map((v) => `<span>${v}</span>`).join("")}</div>` : "";
  const ilHtml = buildIlBadge(data.il_status);

  document.getElementById("player-card-mount").innerHTML = `
    <div class="card player-card">
      <div class="player-card-id">
        ${logosHtml}
        <div class="player-card-who">
          <div class="player-card-name">${data.name}</div>
          ${metaHtml}
        </div>
        ${ilHtml}
      </div>
      <div class="player-card-stats">${statBlocks}</div>
      <div class="player-card-stuff">${stuffHtml}${archetypeHtml}</div>
    </div>
  `;
  const ilBtn = document.getElementById("il-badge-btn");
  if (ilBtn) {
    ilBtn.addEventListener("click", () => {
      const detail = document.getElementById("il-detail");
      detail.style.display = detail.style.display === "none" ? "block" : "none";
    });
  }
}

function fmtDate(iso) {
  if (!iso) return "Unknown";
  const d = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

// Real IL badge - il_status comes straight from il_status (see
// pulls/pull_injuries.py): start_date and injury are real, parsed from the
// player's own MLB Stats API transaction history; min_return_date is a
// real COMPUTED lower bound (start_date + that IL type's minimum stint
// length, a hard roster rule) - there's no official "expected return date"
// published anywhere, so this is deliberately labeled "Eligible to return,"
// not "Expected return."
function buildIlBadge(il) {
  if (!il) return "";
  const label = (il.il_label || "").replace("Injured ", "").trim() || "IL";
  return `
    <div class="il-badge-wrap">
      <button class="il-badge" id="il-badge-btn" type="button">${label}</button>
      <div class="il-detail" id="il-detail" style="display:none;">
        <div><span class="il-detail-label">Injury:</span> ${il.injury || "Not specified"}</div>
        <div><span class="il-detail-label">Placed on IL:</span> ${fmtDate(il.start_date)}</div>
        <div><span class="il-detail-label">Stint:</span> ${label}</div>
        <div><span class="il-detail-label">Eligible to return:</span> ${fmtDate(il.min_return_date)}</div>
      </div>
    </div>
  `;
}

// One shared boxed layout (label, track+fill, and a percentile badge
// CENTERED on the end of the fill) for both roles - previously batters got
// a structurally different, badge-less layout (.pct-* - plain text, no
// centered dot) while pitchers got this one (.rt-*), which is why batter
// percentile numbers never looked centered in anything: there was no dot to
// center them in. Both roles now share the same blue-grey-red continuous
// gradient (gradientColor, blue=bad/low, red=good/high) - previously
// pitchers used a hard >=50th green/<50th red THRESHOLD (no grey at all,
// and no sense of HOW far above/below average); unified per direction to
// one consistent color language across the whole site. Stuff+'s own
// red-grey-green scale (stuffColor) is intentionally kept separate.
const pctColor = (pct) => gradientColor(pct);

// Unqualified players (didn't clear the real qualifying threshold - see
// api/routers/players.py's player_percentiles_allow_unqualified) still get
// real bars, ranked against the real qualified population, but shaded/
// muted rather than shown identically to a qualified player's - matching
// Baseball Savant's own convention, rather than hiding them outright.
// Definitions for metrics whose exact meaning visitors ask about; shown as the
// info-icon tooltip on the percentile row unless the backend sent its own note.
const METRIC_DEFINITIONS = {
  pull_air_pct: "Balls in the air pulled more than 15°, as a share of all batted balls.",
};

function renderPercentileGroups(groups, colorFn, layout) {
  const anyUnqualified = groups.some((g) => g.metrics.some((m) => m.qualified === false));
  const sections = groups
    .map((g) => {
      const rows = g.metrics
        .map((m) => {
          const pct = m.pct !== null ? m.pct : 0;
          const color = m.pct !== null ? colorFn(pct) : "#ccc";
          const pctLabel = m.pct !== null ? m.pct.toFixed(0) : "-";
          const noteText = m.note || METRIC_DEFINITIONS[m.key];
          const noteIcon = noteText ? `<span class="rt-note-icon" title="${noteText}">&#9432;</span>` : "";
          const rowCls = m.qualified === false ? "rt-row rt-row-unqualified" : "rt-row";
          const unqTitle = m.qualified === false ? ` title="Not qualified. Ranked against players who are."` : "";
          return `
            <div class="${rowCls}"${unqTitle}>
              <div class="rt-label">${m.label}${noteIcon}</div>
              <div class="rt-track">
                <div class="rt-fill" style="width:${pct}%; background:${color};"></div>
                <div class="rt-badge" style="left:${pct}%; background:${color};">${pctLabel}</div>
              </div>
              <div class="rt-value">${m.value_str}</div>
            </div>
          `;
        })
        .join("");
      return `<div><div class="rt-section-title">${g.title}</div>${rows}</div>`;
    })
    .join("");
  const cls = layout === "grid" ? "rt-panel rt-panel-grid" : "rt-panel";
  return `<div class="card ${cls}" data-any-unqualified="${anyUnqualified ? '1' : '0'}">${sections}</div>`;
}

function renderPercentiles(groups) {
  const mount = document.getElementById("pitcher-percentiles-mount");
  const section = document.getElementById("pitcher-percentiles-section");
  const heading = section ? section.querySelector("h2") : null;

  // Clear any prior inline notes
  if (heading) {
    heading.querySelectorAll(".pct-no-data-note, .pct-unqualified-note").forEach(el => el.remove());
  }

  if (!groups || !groups.length) {
    mount.innerHTML = "";
    if (heading) {
      const note = document.createElement("span");
      note.className = "pct-no-data-note";
      note.textContent = " — insufficient data for this split";
      heading.appendChild(note);
    }
    return;
  }

  mount.innerHTML = renderPercentileGroups(groups, pctColor, "grid");

  // Move the unqualified note inline to the heading (no box inside the card)
  const card = mount.querySelector("[data-any-unqualified]");
  if (heading && card && card.dataset.anyUnqualified === "1") {
    const note = document.createElement("span");
    note.className = "pct-unqualified-note";
    note.textContent = " (not qualified: shaded, ranked against players who are)";
    heading.appendChild(note);
  }
}

// Last 5 games - real, live box-score stats (RBI/SB/ER aren't derivable
// from Statcast alone), pitchers: starts only, batters: any game played -
// see analytics/player_page.py's player_last_n_games(). Sits below Pitch
// Locations (pitchers) / the heat-zone card (batters), same card width,
// filling flex-1 down to the Movement/Swing card's own bottom edge.
function last5RowHtml(g, role) {
  const s = g.stats || {};
  const cells = role === "pitcher"
    ? [["IP", s.ip ?? "-"], ["H", s.h ?? 0], ["K", s.k ?? 0], ["R", s.r ?? 0], ["ER", s.er ?? 0]]
    : [["AB", s.ab ?? "-"], ["H", s.h ?? 0], ["HR", s.hr ?? 0], ["RBI", s.rbi ?? 0], ["SB", s.sb ?? 0]];
  const walkoff = g.walkoff ? `<span class="walkoff-badge">WALK-OFF</span>` : "";
  // For pitchers, make the date a link to the outing breakdown
  const dateContent = (role === "pitcher" && g.game_id && state.playerId)
    ? `<a class="last5-outing-link" href="outings.html?player_id=${state.playerId}&game_id=${g.game_id}&season=${state.season}">${g.date}</a>`
    : g.date;
  return `
    <div class="last5-row${g.top_performer ? " last5-row-top-performer" : ""}">
      <div class="last5-meta">
        <div class="last5-date">${dateContent}${walkoff}</div>
        <div class="last5-opp">${g.opponent || ""}</div>
      </div>
      <div class="last5-cells">
        ${cells.map(([label, value]) => `<div class="stat-cell"><div class="stat-cell-value">${value}</div><div class="stat-cell-label">${label}</div></div>`).join("")}
      </div>
    </div>
  `;
}

function ilGapRowHtml(il) {
  const label = (il.il_label || "").replace("Injured ", "").trim() || "IL";
  const fmtD = (d) => d ? new Date(d + "T12:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric" }) : "";
  const dates = il.min_return_date
    ? `${fmtD(il.start_date)} · eligible ${fmtD(il.min_return_date)}`
    : fmtD(il.start_date);
  return `
    <div class="last5-il-gap">
      <span class="last5-il-label">${label}</span>
      <span class="last5-il-dates">${dates}</span>
      ${il.injury ? `<span class="last5-il-injury">${il.injury}</span>` : ""}
    </div>`;
}

function buildLast5Card(games, role, ilStatus) {
  if (!games || !games.length) {
    return `<div class="card"><div class="empty-state">No recent games found.</div></div>`;
  }
  // Backend returns most-recent-first (see player_last_n_games) - reversed
  // here so the card reads chronologically top-to-bottom, oldest at top,
  // most recent at the bottom.
  const chronological = [...games].reverse();

  if (!ilStatus || !ilStatus.start_date) {
    return `<div class="card last5-card">${chronological.map((g) => last5RowHtml(g, role)).join("")}</div>`;
  }

  // Insert IL gap card at the correct chronological position.
  let rows = "";
  let inserted = false;
  for (let i = 0; i < chronological.length; i++) {
    const g = chronological[i];
    rows += last5RowHtml(g, role);
    const next = chronological[i + 1];
    if (!inserted && next && g.date < ilStatus.start_date && next.date >= ilStatus.start_date) {
      rows += ilGapRowHtml(ilStatus);
      inserted = true;
    }
  }
  // IL started after the last game we have (current/ongoing stint)
  if (!inserted) {
    const last = chronological[chronological.length - 1];
    if (last && last.date < ilStatus.start_date) rows += ilGapRowHtml(ilStatus);
  }
  return `<div class="card last5-card">${rows}</div>`;
}

// Pitch-type table column groups - "real" (sample-size) vs "outcome"
// (quality/physical) vs "percent" (rate) stats - shared by BOTH the
// pitcher table (usage_pct/n_pitches | velo/spin/ivb/hb | zone_pct/
// chase_pct/whiff_pct/k_pct/stuff_plus) and the batter table (n_pitches |
// OPS/wOBA/xwOBA | K_pct/whiff_pct/barrel_pct) - a union of both tables'
// group-START column keys, since this one renderer draws both. A faint
// left border on whichever column key starts a new group, not a whole
// separate divider element, keeps real column widths/alignment untouched.
const TABLE_GROUP_START_KEYS = new Set(["velo", "zone_pct", "OPS", "K_pct"]);

function renderTable(tableData, caption) {
  document.getElementById("table-caption").textContent = caption || "";
  const mount = document.getElementById("table-mount");
  if (!tableData || !tableData.rows.length) {
    mount.innerHTML = `<div class="empty-state">No data for this selection.</div>`;
    return;
  }
  const groupCls = (key) => (TABLE_GROUP_START_KEYS.has(key) ? " col-group-start" : "");
  const headerCells = tableData.columns.map((c) => `<th class="${groupCls(c.key).trim()}">${c.label}</th>`).join("");
  const bodyRows = tableData.rows
    .map((row) => {
      const color = pitchColor(row.pitch_type);
      const tint = hexToRgba(color, 0.12);
      const cells = row.cells.map((c) => `<td class="${groupCls(c.key).trim()}" style="background:${tint};">${c.value}</td>`).join("");
      return `<tr><td class="pitch-type-cell" style="background:${color};">${pitchFullName(row.pitch_type)}</td>${cells}</tr>`;
    })
    .join("");

  let leagueRow = "";
  if (tableData.summary_row) {
    const cells = tableData.summary_row.map((c) => `<td class="${groupCls(c.key).trim()}">${c.value}</td>`).join("");
    leagueRow = `<tr class="league-avg-row"><td class="pitch-type-cell" style="background:var(--text-muted);">${tableData.summary_label || "Summary"}</td>${cells}</tr>`;
  }

  mount.innerHTML = `
    <table class="data-table">
      <thead><tr><th>Pitch</th>${headerCells}</tr></thead>
      <tbody>${bodyRows}${leagueRow}</tbody>
    </table>
  `;
}
