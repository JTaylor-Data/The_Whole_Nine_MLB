// Roster board - offseason whiteboard. Data from /api/roster-board/*;
// every edit is kept in localStorage per team until Reset.
const RB_SPOTS = { CF:[50,19], LF:[24,34], RF:[76,34], SS:[37,52], "2B":[63,52], "3B":[22,66], "1B":[78,66], C:[50,93], DH:[86,90] };
const RB_LANES = ["rotation", "bullpen", "bench", "depth", "il"];
// "Next guy up" shows this many hitters and pitchers; the rest of the 40-man stays loaded (it counts
// toward the 40 and is saved) but isn't drawn.
const RB_NEXT_UP = 4;
const RB_STAFF = ["rotation", "bullpen", "bench"];
// Primary club colours, used to tint the field.
const RB_COLORS = { 108:"#BA0021", 109:"#A71930", 110:"#DF4601", 111:"#BD3039", 112:"#0E3386", 113:"#C6011F", 114:"#00385D",
  115:"#33006F", 116:"#0C2340", 117:"#EB6E1F", 118:"#004687", 119:"#005A9C", 120:"#AB0003", 121:"#FF5910", 133:"#003831",
  134:"#FDB827", 135:"#2F241D", 136:"#005C5C", 137:"#FD5A1E", 138:"#C41E3A", 139:"#092C5C", 140:"#003278", 141:"#134A8E",
  142:"#002B5C", 143:"#E81828", 144:"#CE1141", 145:"#27251F", 146:"#00A3E0", 147:"#0C2340", 158:"#12284B" };
const rbLogo = (id) => `https://www.mlbstatic.com/team-logos/${id}.svg`;
const rbKey = (id) => `rosterBoard:${id}`;
const $ = (id) => document.getElementById(id);

const rb = { teamId: Number(new URLSearchParams(location.search).get("team")) || 141, partnerId: null, base: null,
  wantedTeam: null, wantedPartner: null, // the last ones asked for; an answer for an earlier one is dropped
  sent: {}, // this team's players dropped on the side lists: {partner team id or "fa": [players]}
  orig: {}, teams: [], freeAgents: [], faPos: "All", drag: null, src: null, srcNext: null, menuPlayer: null };

function rbMix(a, b, t) { return a.map((v, i) => Math.round(v + (b[i] - v) * t)); }
function rbGrad(pct, lo, mid, hi) {
  pct = Math.max(0, Math.min(100, pct));
  return pct <= 50 ? rbMix(lo, mid, pct / 50) : rbMix(mid, hi, (pct - 50) / 50);
}
const BLUE = [37,99,235], GREY = [156,163,175], RED = [220,38,38];
const RB_PHONE = matchMedia("(max-width: 700px)");
const rbShort = (name) => { const i = name.indexOf(" "); return i > 0 ? `${name[0]}. ${name.slice(i + 1)}` : name; };

// Names that don't fit their card switch to "V. Guerrero Jr." form. Checked after every render, move, tab
// switch and window resize, and by a ResizeObserver for anything else that changes a card's width.
function rbFitName(card) {
  if (!card.clientWidth) return;
  const nm = card.querySelector(".nm"), full = rbPlayer(card).name;
  if (RB_PHONE.matches && card.closest(".rb-spot")) { nm.textContent = rbShort(full); return; }
  nm.textContent = full;
  if (nm.scrollWidth > nm.clientWidth) nm.textContent = rbShort(full);
}
const rbFitAll = () => document.querySelectorAll(".rb-card").forEach(rbFitName);
const rbFit = new ResizeObserver((entries) => entries.forEach(({ target }) => rbFitName(target)));

function rbCard(p) {
  const el = document.createElement("div");
  el.className = "rb-card";
  // A mouse drags; a finger can't, so a tap opens the player page. Decided at each press: some laptops with a
  // mouse tell the browser they only have a touch screen. Enter on a focused card (a click with no detail) opens it too.
  el.draggable = true;
  el.tabIndex = 0;
  el.setAttribute("role", "link");
  el.addEventListener("pointerdown", (e) => { el.draggable = e.pointerType !== "touch"; });
  el.addEventListener("click", (e) => { if (!el.draggable || !e.detail) rbOpenPlayer(p); });
  el.dataset.player = JSON.stringify(p);
  const pitcher = p.position === "P";
  const hand = pitcher ? (p.throws ? `${p.throws}HP` : "P") : p.position || "";
  const bt = pitcher ? "" : [p.bats, p.throws].filter(Boolean).join("/");
  let pill = "";
  if (p.war != null) pill = `<span class="rb-pill" style="background:rgba(${rbGrad((p.war + 1) / 7 * 100, BLUE, GREY, RED)},.26)">${p.war.toFixed(1)}<i> WAR</i></span>`;
  else if (p.stuff_plus != null) pill = `<span class="rb-pill" style="background:rgba(${rbGrad((p.stuff_plus - 80) / 40 * 100, BLUE, GREY, RED)},.26)">${p.stuff_plus}<i> St+</i></span>`;
  let from = "";
  if (p.fa && p.from_team) from = `<span class="from"><small>formerly</small><img src="${rbLogo(p.from_team)}" alt=""></span>`;
  else if (p.from_team && p.from_team !== rb.teamId) from = `<span class="from"><img src="${rbLogo(p.from_team)}" alt=""></span>`;
  el.innerHTML = `<div class="top"><div class="nm"></div>${from}</div><div class="meta"><span>${hand}</span>${bt ? `<span>${bt}</span>` : ""}${p.age != null ? `<span>Age ${p.age}</span>` : ""}${pill}</div>`;
  el.querySelector(".nm").textContent = p.name;
  el.addEventListener("dragstart", (e) => {
    rb.drag = el; rb.src = el.parentElement; rb.srcNext = el.nextSibling;
    el.classList.add("dragging"); e.dataTransfer.effectAllowed = "move";
  });
  el.addEventListener("dragend", () => {
    el.classList.remove("dragging"); rb.drag = null;
    document.querySelectorAll(".rb-drop").forEach((z) => z.classList.remove("rb-drop"));
    // Let go in the same place: nothing changed, so nothing is saved.
    if (el.parentElement !== rb.src || el.nextSibling !== rb.srcNext) rbAfterChange();
  });
  rbFit.observe(el);
  return el;
}
const rbOpenPlayer = (p) => { location.href = `index.html?player_id=${p.player_id}&role=${p.position === "P" ? "pitcher" : "batter"}`; };
const rbPlayer = (el) => JSON.parse(el.dataset.player);
const rbInMain = (el) => $("rb-main").contains(el) && !$("rb-fa").contains(el) && !$("rb-partner-list").contains(el);

// Puts `other` where the dragged card came from (a swap), when that was on this team's board; otherwise to `fallback`.
function rbSendBack(other, fallback) {
  if (rb.src && rbInMain(rb.src) && !rb.src.classList.contains("rb-spot")) rb.src.insertBefore(other, rb.srcNext && rb.srcNext.parentElement === rb.src ? rb.srcNext : null);
  else if (rb.src && rb.src.classList.contains("rb-spot")) rb.src.appendChild(other);
  else if (fallback) fallback.appendChild(other);
}

function rbZone(el, onDrop) {
  el.addEventListener("dragover", (e) => { e.preventDefault(); el.classList.add("rb-drop"); });
  el.addEventListener("dragleave", (e) => { if (!el.contains(e.relatedTarget)) el.classList.remove("rb-drop"); });
  el.addEventListener("drop", (e) => {
    e.preventDefault(); el.classList.remove("rb-drop");
    const c = rb.drag; if (!c) return;
    if (onDrop) return onDrop(el, c, e);
    const onto = e.target.closest(".rb-card");
    // Dropped onto a staff player from somewhere else on the board: the two trade places.
    if (onto && onto !== c && el.parentElement.classList.contains("rb-staff") && rb.src !== el && rbInMain(rb.src)) {
      el.insertBefore(c, onto); rbSendBack(onto); return;
    }
    const before = [...el.querySelectorAll(".rb-card")].find((x) => x !== c && e.clientY < x.getBoundingClientRect().top + x.offsetHeight / 2);
    before ? el.insertBefore(c, before) : el.appendChild(c);
  });
}

// A field spot holds one starter; whoever was there swaps to where the new one came from (or the bench).
function rbSpotDrop(spot, c) {
  const old = [...spot.querySelectorAll(".rb-card")].find((x) => x !== c);
  spot.appendChild(c);
  if (old) rbSendBack(old, $("rb-bench"));
}

// ---- state <-> DOM ----
function rbBaseState(board) {
  const tag = (p) => ({ ...p, from_team: rb.teamId });
  const state = { spots: {} };
  board.lineup.forEach((p) => { state.spots[p.slot] = tag(p); });
  RB_LANES.forEach((k) => { state[k] = board[k].map(tag); });
  return state;
}
function rbReadState() {
  const state = { spots: {} };
  document.querySelectorAll(".rb-spot").forEach((s) => { const c = s.querySelector(".rb-card"); if (c) state.spots[s.dataset.pos] = rbPlayer(c); });
  RB_LANES.forEach((k) => { state[k] = [...$("rb-" + k).children].map(rbPlayer); });
  state.sent = rb.sent;
  return state;
}
const rbWhere = (c) => { const s = c.closest(".rb-spot"); return s ? "spot:" + s.dataset.pos : c.parentElement.id; };
function rbRender(state) {
  const field = $("rb-field");
  field.querySelectorAll(".rb-spot").forEach((s) => s.remove());
  for (const [pos, [x, y]] of Object.entries(RB_SPOTS)) {
    const s = document.createElement("div");
    s.className = "rb-spot"; s.dataset.pos = pos; s.style.left = x + "%"; s.style.top = y + "%";
    s.innerHTML = `<div class="pos">${pos}</div>`;
    if (state.spots[pos]) s.appendChild(rbCard(state.spots[pos]));
    field.appendChild(s); rbZone(s, rbSpotDrop);
  }
  RB_LANES.forEach((k) => {
    const lane = $("rb-" + k); lane.innerHTML = "";
    state[k].forEach((p) => lane.appendChild(rbCard(p)));
  });
  const depth = rb.base.depth, next = [true, false].flatMap((pit) => depth.filter((p) => (p.position === "P") === pit).slice(0, RB_NEXT_UP));
  const extra = new Set(depth.filter((p) => !next.includes(p)).map((p) => p.player_id));
  [...$("rb-depth").children].forEach((c) => c.classList.toggle("extra", extra.has(rbPlayer(c).player_id)));
}
const rbSentIn = (list) => [...list.children].map(rbPlayer).filter((p) => p.from_team === rb.teamId && !p.fa);
function rbAfterChange() {
  if (rb.partnerId) rb.sent[rb.partnerId] = rbSentIn($("rb-partner-list"));
  rb.sent.fa = rbSentIn($("rb-fa"));
  localStorage.setItem(rbKey(rb.teamId), JSON.stringify(rbReadState()));
  rbCounts(); rbMarkMoved(); rbFitAll();
}
// Slight highlight on anyone not where they started: moved within the board, or arrived from elsewhere.
function rbMarkMoved() {
  document.querySelectorAll("#rb-main .rb-card").forEach((c) => {
    const p = rbPlayer(c), where = rbWhere(c);
    const moved = rbInMain(c) ? (p.from_team !== rb.teamId || p.fa || rb.orig[p.player_id] !== where) : p.from_team === rb.teamId;
    c.classList.toggle("moved", moved);
  });
}
function rbCounts() {
  const n = (sel) => document.querySelectorAll(sel).length;
  const active = n(".rb-spot .rb-card, #rb-rotation .rb-card, #rb-bullpen .rb-card, #rb-bench .rb-card");
  const forty = active + n("#rb-depth .rb-card, #rb-il .rb-card");
  const pitchers = n("#rb-rotation .rb-card, #rb-bullpen .rb-card");
  const warn = (v, max) => v > max ? ` class="over"` : "";
  $("rb-foot").innerHTML = `<span${warn(active, 26)}><b>${active}</b> active</span> · <span${warn(forty, 40)}><b>${forty}</b> on 40-man</span> · <b>${pitchers}</b> pitchers`;
  $("rb-nrot").textContent = $("rb-rotation").children.length;
  $("rb-npen").textContent = $("rb-bullpen").children.length;
  $("rb-nbench").textContent = $("rb-bench").children.length;
  const names = (players) => players.map((p) => p.name).join(", ") || "-";
  $("rb-in").textContent = names(rbOnBoard().filter((p) => p.from_team !== rb.teamId && !p.fa));
  $("rb-out").textContent = names(Object.entries(rb.sent).flatMap(([to, players]) => (to === "fa" ? [] : players)));
}

const rbOnBoard = () => [...document.querySelectorAll("#rb-main .rb-card")].filter(rbInMain).map(rbPlayer);

// ---- rail ----
const rbFold = (s) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase(); // "Perez" finds "Pérez"
function rbRenderFreeAgents() {
  const q = rbFold($("rb-search").value.trim());
  const onBoard = new Set(rbOnBoard().map((p) => p.player_id));
  const pos = rb.faPos;
  const match = (p) => pos === "All" || (pos === "OF" ? ["LF", "CF", "RF", "OF"].includes(p.position) : p.position === pos);
  const list = $("rb-fa"); list.innerHTML = "";
  (rb.sent.fa || []).forEach((p) => list.appendChild(rbCard(p)));
  rb.freeAgents.filter((p) => !onBoard.has(p.player_id) && match(p) && (!q || rbFold(p.name).includes(q)))
    .slice(0, 80).forEach((p) => list.appendChild(rbCard({ ...p, from_team: p.ex_team_id, fa: true })));
  rbFitAll();
}
async function rbLoadPartner(id) {
  rb.wantedPartner = id;
  let b;
  try { b = await getJSON(`/api/roster-board/teams/${id}`); }
  catch (err) { if (rb.wantedPartner === id) $("rb-pname").textContent = LOAD_ERROR; return; }
  if (rb.wantedPartner !== id) return;
  rb.partnerId = id;
  document.querySelectorAll("#rb-partners img").forEach((i) => i.classList.toggle("on", Number(i.dataset.id) === id));
  $("rb-plogo").src = rbLogo(id); $("rb-pname").textContent = b.name || "";
  const list = $("rb-partner-list"); list.innerHTML = "";
  // The partner's players without the ones already traded for, plus the ones sent there.
  const got = new Set(rbOnBoard().map((p) => p.player_id));
  (rb.sent[id] || []).forEach((p) => list.appendChild(rbCard(p)));
  [...b.lineup, ...b.rotation, ...b.bullpen, ...b.bench, ...b.depth].filter((p) => !got.has(p.player_id))
    .forEach((p) => list.appendChild(rbCard({ ...p, from_team: id })));
  rbCounts(); rbMarkMoved(); rbFitAll();
}

// Official moves for the team on the board, newest first. Loaded only while its tab is open.
const RB_MOVES = { TR: "Trade", SFA: "Signed", CLW: "Waiver claim", DES: "DFA", DFA: "Free agent", REL: "Released", OUT: "Outrighted", SE: "Added to 40", RTN: "Returned", R5: "Rule 5" };
async function rbLoadMoves() {
  if (!$("rb-p-mv").classList.contains("on")) return;
  const id = rb.teamId;
  const pane = $("rb-p-mv");
  let moves;
  try { moves = await getJSON(`/api/roster-board/teams/${id}/moves`); }
  catch (err) { if (id === rb.teamId) pane.innerHTML = `<p class="rb-none">${LOAD_ERROR}</p>`; return; }
  if (id !== rb.teamId) return; // another team was picked while this loaded
  pane.innerHTML = moves.length ? "" : `<p class="rb-none">No recent moves.</p>`;
  let day = null;
  moves.forEach((m) => {
    if (m.date !== day) {
      day = m.date;
      const h = document.createElement("h4");
      h.textContent = new Date(`${day}T12:00`).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
      pane.appendChild(h);
    }
    const el = document.createElement("div");
    el.className = "rb-move";
    el.innerHTML = `<b>${RB_MOVES[m.type] || "Move"}</b><span></span>`;
    el.lastChild.textContent = m.text;
    pane.appendChild(el);
  });
  pane.scrollTop = 0;
}

// ---- team picker: division dropdown + that division's five logos ----
function rbDivisionOf(id) { return (rb.teams.find((t) => t.team_id === id) || {}).division; }
function rbShowDivision(div) {
  $("rb-div").value = div;
  $("rb-teams").innerHTML = rb.teams.filter((t) => t.division === div)
    .map((t) => `<img src="${rbLogo(t.team_id)}" data-id="${t.team_id}" title="${t.name}" tabindex="0" role="button" class="${t.team_id === rb.teamId ? "on" : ""}" alt="">`).join("");
}

// ---- team ----
async function rbLoadTeam(id) {
  rb.wantedTeam = id;
  setPageLoading(true);
  let base;
  try { base = await getJSON(`/api/roster-board/teams/${id}`); }
  catch (err) { if (rb.wantedTeam === id) $("rb-foot").textContent = LOAD_ERROR; return; } // the old board stays
  finally { setPageLoading(false); }
  // Only now does the board change teams: until then the old one is still on screen and can be edited.
  if (rb.wantedTeam !== id) return;
  rb.teamId = id; rb.base = base; rb.sent = {};
  history.replaceState(null, "", `?team=${id}`);
  if (rb.teams.length) rbShowDivision(rbDivisionOf(id));
  $("rb-name").textContent = rb.base.name || "";
  $("rb-crest").src = rbLogo(id); $("rb-wm").src = rbLogo(id);
  $("rb-field").style.setProperty("--team", RB_COLORS[id] || "#6b4423");
  // Where everyone started, for the "moved" highlight.
  rbRender(rbBaseState(rb.base));
  rb.orig = {};
  document.querySelectorAll("#rb-main .rb-card").forEach((c) => { rb.orig[rbPlayer(c).player_id] = rbWhere(c); });
  const saved = localStorage.getItem(rbKey(id));
  if (saved) {
    const state = JSON.parse(saved);
    rb.sent = state.sent || {};
    rbRender(state);
  }
  rbCounts(); rbMarkMoved(); rbRenderFreeAgents(); rbFitAll(); rbLoadMoves();
  // A saved trade opens with the team it was made with.
  const tradedWith = Object.keys(rb.sent).find((to) => to !== "fa" && rb.sent[to].length);
  const partner = Number(tradedWith) || (rb.partnerId !== id && rb.partnerId);
  rbLoadPartner(partner || rb.teams.map((t) => t.team_id).find((t) => t !== id) || 147);
}

function rbStaffTab(lane) {
  document.querySelectorAll("#rb-stabs button").forEach((b) => b.classList.toggle("on", b.dataset.lane === lane));
  RB_STAFF.forEach((k) => $("rb-" + k).classList.toggle("on", k === lane));
  rbFitAll();
}

// Native drag-and-drop stops the mouse wheel, so the page (and the side panels) scroll when a dragged card nears an edge.
function rbEdgeScroll(e) {
  if (!rb.drag) return;
  const edge = 70, step = 16;
  if (e.clientY < edge) window.scrollBy(0, -step);
  else if (e.clientY > innerHeight - edge) window.scrollBy(0, step);
  const pane = e.target.closest && e.target.closest(".rb-pane");
  if (pane) {
    const r = pane.getBoundingClientRect();
    if (e.clientY < r.top + 50) pane.scrollTop -= step;
    else if (e.clientY > r.bottom - 50) pane.scrollTop += step;
  }
}

// Connects every control on the page once; everything after that is redrawn from `rb`.
function rbInit() {
  if (navigator.maxTouchPoints && matchMedia("(hover: none)").matches) $("rb-hint").textContent = "Tap a player for their page";
  $("rb-teams").onclick = (e) => { const id = Number(e.target.dataset.id); if (id) rbLoadTeam(id); };
  $("rb-div").onchange = () => rbShowDivision($("rb-div").value);
  $("rb-partners").onclick = (e) => { const id = Number(e.target.dataset.id); if (id && id !== rb.teamId) rbLoadPartner(id); };
  $("rb-reset").onclick = () => {
    localStorage.removeItem(rbKey(rb.teamId)); rb.sent = {}; rbRender(rbBaseState(rb.base));
    rbCounts(); rbMarkMoved(); rbRenderFreeAgents(); if (rb.partnerId) rbLoadPartner(rb.partnerId);
  };
  $("rb-chips").innerHTML = ["All", "P", "C", "1B", "2B", "3B", "SS", "OF", "DH"].map((p) => `<span data-pos="${p}" tabindex="0" role="button" class="${p === "All" ? "on" : ""}">${p}</span>`).join("");
  $("rb-chips").onclick = (e) => { if (!e.target.dataset.pos) return; rb.faPos = e.target.dataset.pos; document.querySelectorAll("#rb-chips span").forEach((s) => s.classList.toggle("on", s === e.target)); rbRenderFreeAgents(); };
  $("rb-search").oninput = rbRenderFreeAgents;
  document.querySelectorAll(".rb-tabs button").forEach((b) => b.onclick = () => {
    document.querySelectorAll(".rb-tabs button, .rb-pane").forEach((x) => x.classList.remove("on"));
    b.classList.add("on"); $("rb-p-" + b.dataset.p).classList.add("on"); rbFitAll(); rbLoadMoves();
  });

  // Staff tabs: click to switch; hover a dragged card over one to open it; drop on one to add to the end.
  document.querySelectorAll("#rb-stabs button").forEach((b) => {
    let t = null;
    b.onclick = () => rbStaffTab(b.dataset.lane);
    b.addEventListener("dragenter", () => { clearTimeout(t); t = setTimeout(() => rbStaffTab(b.dataset.lane), 300); });
    b.addEventListener("dragleave", () => clearTimeout(t));
    b.addEventListener("dragover", (e) => e.preventDefault());
    b.addEventListener("drop", (e) => { e.preventDefault(); clearTimeout(t); if (rb.drag) { $("rb-" + b.dataset.lane).appendChild(rb.drag); rbStaffTab(b.dataset.lane); } });
  });
  RB_LANES.forEach((k) => rbZone($("rb-" + k)));
  rbZone($("rb-fa")); rbZone($("rb-partner-list"));
  document.addEventListener("dragover", rbEdgeScroll);
  window.addEventListener("resize", rbFitAll);

  // Only the big crest opens the team stats card here; the other logos are for picking.
  document.querySelector(".rb-wrap").addEventListener("click", (e) => { if (e.target.id !== "rb-crest") e.stopPropagation(); });

  // Right-click a player: "Go to player page".
  const menu = $("rb-menu");
  document.addEventListener("contextmenu", (e) => {
    const c = e.target.closest(".rb-card");
    if (!c) return menu.classList.remove("on");
    e.preventDefault();
    rb.menuPlayer = rbPlayer(c);
    menu.style.left = e.pageX + "px"; menu.style.top = e.pageY + "px"; menu.classList.add("on");
  });
  document.addEventListener("click", () => menu.classList.remove("on"), true);
  $("rb-goto").onclick = () => {
    if (rb.menuPlayer) rbOpenPlayer(rb.menuPlayer);
  };

  getJSON("/api/roster-board/free-agents").then((fa) => { rb.freeAgents = fa; rbRenderFreeAgents(); })
    .catch(() => { $("rb-chips").textContent = LOAD_ERROR; });
  getJSON("/api/roster-board/teams").then((teams) => {
    rb.teams = teams;
    const divs = [...new Set(teams.map((t) => t.division))].sort();
    $("rb-div").innerHTML = divs.map((d) => `<option>${d}</option>`).join("");
    $("rb-partners").innerHTML = teams.map((t) => `<img src="${rbLogo(t.team_id)}" data-id="${t.team_id}" title="${t.name}" tabindex="0" role="button" alt="">`).join("");
    if (!rbDivisionOf(rb.teamId)) rb.teamId = 141; // a link to a team that doesn't exist
    rbShowDivision(rbDivisionOf(rb.teamId));
    rbLoadTeam(rb.teamId);
  }).catch(() => { $("rb-foot").textContent = LOAD_ERROR; });
}
rbInit();
