// Roster board - offseason whiteboard. Data from /api/roster-board/*;
// every edit is kept in localStorage per team until Reset.
const RB_TEAMS = [108,109,110,111,112,113,114,115,116,117,118,119,120,121,133,134,135,136,137,138,139,140,141,142,143,144,145,146,147,158];
const RB_SPOTS = { CF:[50,14], LF:[20,30], RF:[80,30], SS:[37,52], "2B":[63,52], "3B":[22,66], "1B":[78,66], C:[50,93], DH:[86,90] };
const RB_LANES = ["rotation", "bullpen", "bench", "depth", "il"];
const rbLogo = (id) => `https://www.mlbstatic.com/team-logos/${id}.svg`;
const rbKey = (id) => `rosterBoard:${id}`;
const $ = (id) => document.getElementById(id);

const rb = { teamId: Number(new URLSearchParams(location.search).get("team")) || 141, partnerId: null, base: null, freeAgents: [], faPos: "All", drag: null };

function rbMix(a, b, t) { return a.map((v, i) => Math.round(v + (b[i] - v) * t)); }
function rbGrad(pct, lo, mid, hi) {
  pct = Math.max(0, Math.min(100, pct));
  return `rgb(${pct <= 50 ? rbMix(lo, mid, pct / 50) : rbMix(mid, hi, (pct - 50) / 50)})`;
}
const BLUE = [37,99,235], GREY = [156,163,175], RED = [220,38,38], GREEN = [22,163,74];

function rbCard(p, start = false) {
  const el = document.createElement("div");
  el.className = "rb-card" + (start ? " start" : "");
  el.draggable = true;
  el.dataset.player = JSON.stringify(p);
  const bt = [p.bats, p.throws].filter(Boolean).join("/");
  let pill = "";
  if (p.war != null) pill = `<span class="rb-pill"><i style="background:${rbGrad((p.war + 1) / 7 * 100, BLUE, GREY, RED)}"></i>${p.war.toFixed(1)} WAR</span>`;
  else if (p.stuff_plus != null) pill = `<span class="rb-pill"><i style="background:${rbGrad((p.stuff_plus - 80) / 40 * 100, RED, GREY, GREEN)}"></i>${p.stuff_plus} St+</span>`;
  const from = p.from_team && p.from_team !== rb.teamId ? `<img class="from" src="${rbLogo(p.from_team)}" alt="">` : "";
  el.innerHTML = `<div class="nm"></div><div class="meta"><span>${p.position || ""}</span><span>${bt}</span>${p.age != null ? `<span>${p.age}</span>` : ""}${pill}</div>${from}`;
  el.querySelector(".nm").textContent = p.name;
  el.addEventListener("dragstart", (e) => { rb.drag = el; el.classList.add("dragging"); e.dataTransfer.effectAllowed = "move"; });
  el.addEventListener("dragend", () => { el.classList.remove("dragging"); document.querySelectorAll(".rb-drop").forEach((z) => z.classList.remove("rb-drop")); rbAfterChange(); });
  return el;
}
const rbPlayer = (el) => JSON.parse(el.dataset.player);

function rbZone(el, onDrop) {
  el.addEventListener("dragover", (e) => { e.preventDefault(); el.classList.add("rb-drop"); });
  el.addEventListener("dragleave", (e) => { if (!el.contains(e.relatedTarget)) el.classList.remove("rb-drop"); });
  el.addEventListener("drop", (e) => {
    e.preventDefault(); el.classList.remove("rb-drop");
    const c = rb.drag; if (!c) return;
    const before = [...el.querySelectorAll(".rb-card")].find((x) => x !== c && e.clientY < x.getBoundingClientRect().top + x.offsetHeight / 2);
    before ? el.insertBefore(c, before) : el.appendChild(c);
    if (onDrop) onDrop(el, c);
  });
}

// A field spot holds one starter; whoever was there moves to the bench.
function rbSpotDrop(spot, c) {
  spot.querySelectorAll(".rb-card").forEach((x) => { if (x !== c) $("rb-bench").appendChild(x); x.classList.remove("start"); });
  c.classList.add("start");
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
  return state;
}
function rbRender(state) {
  const field = $("rb-field");
  field.querySelectorAll(".rb-spot").forEach((s) => s.remove());
  for (const [pos, [x, y]] of Object.entries(RB_SPOTS)) {
    const s = document.createElement("div");
    s.className = "rb-spot"; s.dataset.pos = pos; s.style.left = x + "%"; s.style.top = y + "%";
    s.innerHTML = `<div class="pos">${pos}</div>`;
    if (state.spots[pos]) s.appendChild(rbCard(state.spots[pos], true));
    field.appendChild(s); rbZone(s, rbSpotDrop);
  }
  RB_LANES.forEach((k) => {
    const lane = $("rb-" + k); lane.innerHTML = "";
    state[k].forEach((p) => lane.appendChild(rbCard(p, k === "rotation")));
  });
}
function rbAfterChange() {
  localStorage.setItem(rbKey(rb.teamId), JSON.stringify(rbReadState()));
  rbCounts();
}
function rbCounts() {
  const n = (sel) => document.querySelectorAll(sel).length;
  const active = n(".rb-spot .rb-card") + n("#rb-rotation .rb-card, #rb-bullpen .rb-card, #rb-bench .rb-card");
  const forty = n("#rb-main .rb-card");
  $("rb-c26").textContent = active; $("rb-c40").textContent = forty;
  $("rb-cp").textContent = n("#rb-rotation .rb-card, #rb-bullpen .rb-card");
  $("rb-c26").parentElement.classList.toggle("over", active > 26);
  $("rb-c40").parentElement.classList.toggle("over", forty > 40);
  $("rb-nrot").textContent = `${$("rb-rotation").children.length} / 5`;
  $("rb-npen").textContent = `${$("rb-bullpen").children.length} / 8`;
  $("rb-nbench").textContent = `${$("rb-bench").children.length} / 4`;
  $("rb-ndepth").textContent = `· ${$("rb-depth").children.length} depth · ${$("rb-il").children.length} IL`;
  const names = (els) => els.map((c) => rbPlayer(c).name).join(", ") || "-";
  $("rb-in").textContent = names([...document.querySelectorAll("#rb-main .rb-card")].filter((c) => rbPlayer(c).from_team !== rb.teamId));
  $("rb-out").textContent = names([...$("rb-partner-list").children].filter((c) => rbPlayer(c).from_team === rb.teamId));
}

// ---- rail ----
function rbRenderFreeAgents() {
  const q = $("rb-search").value.trim().toLowerCase();
  const onBoard = new Set([...document.querySelectorAll("#rb-main .rb-card")].map((c) => rbPlayer(c).player_id));
  const pos = rb.faPos;
  const match = (p) => pos === "All" || (pos === "OF" ? ["LF", "CF", "RF", "OF"].includes(p.position) : p.position === pos);
  const list = $("rb-fa"); list.innerHTML = "";
  rb.freeAgents.filter((p) => !onBoard.has(p.player_id) && match(p) && (!q || p.name.toLowerCase().includes(q)))
    .slice(0, 80).forEach((p) => list.appendChild(rbCard({ ...p, from_team: p.ex_team_id })));
}
async function rbLoadPartner(id) {
  rb.partnerId = id;
  document.querySelectorAll("#rb-partners img").forEach((i) => i.classList.toggle("on", Number(i.dataset.id) === id));
  const b = await getJSON(`/api/roster-board/teams/${id}`);
  $("rb-plogo").src = rbLogo(id); $("rb-pname").textContent = b.name || "";
  const list = $("rb-partner-list"); list.innerHTML = "";
  [...b.lineup, ...b.rotation, ...b.bullpen, ...b.bench, ...b.depth].forEach((p) => list.appendChild(rbCard({ ...p, from_team: id })));
  rbCounts();
}

// ---- team ----
async function rbLoadTeam(id) {
  rb.teamId = id;
  history.replaceState(null, "", `?team=${id}`);
  document.querySelectorAll("#rb-teams img").forEach((i) => i.classList.toggle("on", Number(i.dataset.id) === id));
  setPageLoading(true);
  try {
    rb.base = await getJSON(`/api/roster-board/teams/${id}`);
  } finally { setPageLoading(false); }
  $("rb-name").textContent = rb.base.name || "";
  $("rb-crest").src = rbLogo(id); $("rb-wm").src = rbLogo(id);
  const saved = localStorage.getItem(rbKey(id));
  rbRender(saved ? JSON.parse(saved) : rbBaseState(rb.base));
  rbCounts(); rbRenderFreeAgents();
  if (!rb.partnerId || rb.partnerId === id) rbLoadPartner(RB_TEAMS.find((t) => t !== id));
}

function rbInit() {
  $("rb-teams").innerHTML = RB_TEAMS.map((id) => `<img src="${rbLogo(id)}" data-id="${id}" alt="">`).join("");
  $("rb-partners").innerHTML = RB_TEAMS.map((id) => `<img src="${rbLogo(id)}" data-id="${id}" alt="">`).join("");
  $("rb-teams").onclick = (e) => { const id = Number(e.target.dataset.id); if (id) rbLoadTeam(id); };
  $("rb-partners").onclick = (e) => { const id = Number(e.target.dataset.id); if (id && id !== rb.teamId) rbLoadPartner(id); };
  $("rb-reset").onclick = () => { localStorage.removeItem(rbKey(rb.teamId)); rbRender(rbBaseState(rb.base)); rbCounts(); rbRenderFreeAgents(); if (rb.partnerId) rbLoadPartner(rb.partnerId); };
  $("rb-chips").innerHTML = ["All", "P", "C", "1B", "2B", "3B", "SS", "OF", "DH"].map((p) => `<span data-pos="${p}" class="${p === "All" ? "on" : ""}">${p}</span>`).join("");
  $("rb-chips").onclick = (e) => { if (!e.target.dataset.pos) return; rb.faPos = e.target.dataset.pos; document.querySelectorAll("#rb-chips span").forEach((s) => s.classList.toggle("on", s === e.target)); rbRenderFreeAgents(); };
  $("rb-search").oninput = rbRenderFreeAgents;
  document.querySelectorAll(".rb-tabs button").forEach((b) => b.onclick = () => {
    document.querySelectorAll(".rb-tabs button, .rb-pane").forEach((x) => x.classList.remove("on"));
    b.classList.add("on"); $("rb-p-" + b.dataset.p).classList.add("on");
  });
  RB_LANES.forEach((k) => rbZone($("rb-" + k)));
  rbZone($("rb-fa")); rbZone($("rb-partner-list"));
  getJSON("/api/roster-board/free-agents").then((fa) => { rb.freeAgents = fa; rbRenderFreeAgents(); });
  rbLoadTeam(rb.teamId);
}
rbInit();
