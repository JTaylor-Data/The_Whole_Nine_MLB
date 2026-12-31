// heatmapSplit: the Pitch Locations card's OWN vs-RHH/vs-LHH selection -
// independent of the page's main split toggle (which still has an ALL
// option, meaningless for a location heatmap), but the main toggle
// OVERRIDES it whenever it's set to a real L/R value (see splitToggle's
// click handler below) - the card's own toggle can then diverge again
// until the next time the main toggle changes.
let state = { mode: "pitcher", split: "ALL", heatmapSplit: "R", playerId: null, season: 2026 };

const splitToggle = document.getElementById("split-toggle");
const splitLabel = document.getElementById("split-label");
const seasonSelect = createSeasonButtons(document.getElementById("season-buttons"), async (season) => {
  state.season = season;
  writePlayerUrl();
  await loadPlayer();
});

// Puts the player on screen in the address bar so it can be shared. Only called when the user picks a
// player or season: the page's own default changes on every visit and should not become a link.
function writePlayerUrl() {
  if (!state.playerId) return;
  const params = new URLSearchParams({ player_id: state.playerId, role: state.mode, season: state.season });
  history.replaceState(null, "", `${location.pathname}?${params}`);
}

function setActiveButton(group, value) {
  [...group.querySelectorAll("button")].forEach((b) => {
    b.classList.toggle("active", b.dataset.value === value);
  });
}

function applyRoleChrome() {
  splitLabel.textContent = state.mode === "pitcher" ? "Opponent bats" : "Opponent pitcher throws";
  document.getElementById("right-panel-title").textContent = state.mode === "pitcher" ? "Movement Plot" : "Swing & Field";
  document.getElementById("table-title").textContent = state.mode === "pitcher" ? "Pitch Table" : "Performance vs. Pitch Type";
  // Percentiles and Swing & Field are meant to read as a matched pair for
  // batters (equal width); the pitcher's Movement Plot genuinely needs the
  // extra room for its scatter plot, so that pairing keeps the wider ratio.
  document.getElementById("player-layout").classList.toggle("equal-cols", state.mode !== "pitcher");
  // Both roles now get their own visual in the left-column slot (Pitch
  // Locations for pitchers, Hit Zones for batters) with Percentiles always
  // living in its own full-width horizontal row below, matching the
  // pitcher-style 3-group grid for both roles instead of batters keeping a
  // separate narrow stacked layout.
  document.getElementById("left-panel-title").textContent = state.mode === "pitcher" ? "Pitch Locations" : "Hit Zones";
}

splitToggle.addEventListener("click", async (e) => {
  const btn = e.target.closest("button");
  if (!btn || btn.dataset.value === state.split) return;
  state.split = btn.dataset.value;
  setActiveButton(splitToggle, state.split);
  // The main toggle overrides the Pitch Locations card's own local
  // selection whenever it's a real split - ALL has no meaning for a
  // location heatmap, so it's left alone in that case (see state comment).
  if (state.split === "L" || state.split === "R") {
    state.heatmapSplit = state.split;
  }
  await loadPlayer();
});

const playerSearch = createPlayerSearch(
  document.getElementById("player-search-input"),
  document.getElementById("player-search-dropdown"),
  async (p, byUser) => {
    state.playerId = p.player_id;
    state.mode = p.role;
    // If this player wasn't active in the current season, auto-switch to
    // their most recent active season so the page loads with real data.
    if (p.latest_season && p.latest_season !== state.season) {
      seasonSelect.set(p.latest_season);
      state.season = p.latest_season;
    }
    if (byUser) writePlayerUrl();
    applyRoleChrome();
    await loadPlayer();
  }
);

// Rapid mode/player/split switching can fire several loadPlayer() calls
// before earlier ones resolve; without this guard, a slower older response
// can land after a newer one and overwrite the UI with stale data (or a
// stale playerId/mode pairing that doesn't match the currently rendered
// panel titles). Only the most recently issued request is allowed to render.
let loadPlayerRequestId = 0;

// In-memory cache of full player payloads, keyed by playerId|mode|split|
// season - GET /api/player/{id} and its own /progress variant do the exact
// same server-side computation and return the exact same shape (the
// streaming version just adds checkpoint events along the way), so a
// response fetched silently in the background is just as usable as one the
// user waited on. Never cleared while the page is open: a session's worth of
// players/splits is a small amount of data to hold onto.
const playerDataCache = new Map();
const playerDataInFlight = new Map(); // same key -> in-progress prefetch Promise, so rapid split toggling can't fire duplicate background requests for the same combination

// Similar Players never varies with split (see renderSimilarPlayers) -
// keyed without it so an ALL/L/R toggle can never re-fetch the same
// answer. Pitch Locations (heatmaps) / Hit Zones DO vary with split -
// cached per (playerId, season, split) same as the main payload, and
// warmed by the same background prefetch.
const similarPlayersCache = new Map();
const heatmapCache = new Map();
const hitzoneCache = new Map();
// One request per player/season/split: the background prefetch and the card that
// shows the result used to fire the same request separately, and every duplicate
// is another scan on the server. These are shared lookups, so they are not
// cancelled when the page navigates (a cancelled request never settles, which
// would leave a stuck entry here).
const sharedInFlight = new Map();
function fetchShared(cache, key, url) {
  if (cache.has(key)) return Promise.resolve(cache.get(key));
  if (!sharedInFlight.has(url)) {
    sharedInFlight.set(url, getJSON(url, { persist: true })
      .then((d) => { cache.set(key, d); return d; })
      .finally(() => sharedInFlight.delete(url)));
  }
  return sharedInFlight.get(url);
}

function playerCacheKey(playerId, mode, split, season) {
  return `${playerId}|${mode}|${split}|${season}`;
}

// Silently fetches and caches whichever of ALL/L/R aren't already cached or
// mid-fetch for this exact player/mode/season - fired after every real
// load completes so that by the time someone actually clicks the other
// split buttons, the answer is usually already sitting in memory instead
// of a live wait. Deliberately uses the plain (non-streaming) endpoint -
// nothing is watching a progress bar for a prefetch, so there's no reason
// to pay the NDJSON parsing overhead for checkpoint events nobody sees.
function prefetchOtherSplits(playerId, mode, season) {
  for (const split of ["ALL", "L", "R"]) {
    const key = playerCacheKey(playerId, mode, split, season);
    if (playerDataCache.has(key) || playerDataInFlight.has(key)) continue;
    const promise = getJSON(`/api/player/${playerId}?role=${mode}&split=${split}&season=${season}`)
      .then((data) => {
        playerDataCache.set(key, data);
      })
      .catch(() => {
        // Silent - a failed background prefetch just means that split falls
        // back to a normal live fetch (with its own error handling) if the
        // user actually clicks it, same as before this existed.
      })
      .finally(() => {
        playerDataInFlight.delete(key);
      });
    playerDataInFlight.set(key, promise);
  }

  // Pitch Locations (pitchers) / Hit Zones (batters) are the other two
  // per-request fetches loadPlayer() always makes - warm those for the
  // other splits too, so the left-panel card is ALSO instant when the
  // cached player payload above renders, not just the stat cards around
  // it. Heatmaps only ever take a real hand (L/R, never ALL - see
  // heatmapSplit in the state comment at the top of this file); Hit
  // Zones take the full ALL/L/R range, matching the main toggle exactly.
  if (mode === "pitcher") {
    for (const split of ["L", "R"]) {
      const key = `${playerId}|${season}|${split}`;
      if (heatmapCache.has(key)) continue;
      fetchShared(heatmapCache, key, `/api/heatmaps/${playerId}?season=${season}&split=${split}`)
        .catch(() => {});
    }
  } else {
    for (const split of ["ALL", "L", "R"]) {
      const key = `${playerId}|${season}|${split}`;
      if (hitzoneCache.has(key)) continue;
      fetchShared(hitzoneCache, key, `/api/hitzones/${playerId}?season=${season}&split=${split}`)
        .catch(() => {});
    }
  }
}

// Indeterminate loading bar — animates via CSS (@keyframes load-sweep),
// no checkpoint-driven width updates. The label is static HTML ("This could
// take up to 10 seconds"); pct/label args are accepted but ignored so call
// sites don't need to change.
function setLoadProgress(active) {
  const el = document.getElementById("load-progress");
  if (!el) return;
  el.classList.toggle("active", active);
}

// Narrows the year buttons to the seasons inside this player's career. Asked once per player and role.
const careerSeasonsCache = new Map();
async function showCareerSeasons(playerId, mode) {
  const key = `${playerId}:${mode}`;
  if (!careerSeasonsCache.has(key)) {
    careerSeasonsCache.set(key, getJSON(`/api/players/${playerId}/career-seasons?role=${mode}`, { persist: true })
      .catch(() => { careerSeasonsCache.delete(key); return []; }));
  }
  const seasons = await careerSeasonsCache.get(key);
  if (playerId === state.playerId && mode === state.mode) seasonSelect.setSeasons(seasons);
}

// A link to a player who isn't in the database, or a request that failed: say so instead of showing empty
// sections or the previous player. No message brings the sections back.
function showPlayerMessage(message) {
  document.querySelectorAll(".page > .section, .page > .caveats").forEach((el) => { el.style.display = message ? "none" : ""; });
  if (message) document.getElementById("player-card-mount").innerHTML = `<div class="card empty-state" style="padding:24px 16px;text-align:center">${message}</div>`;
}

// Loads whatever `state` names (player, role, split, season) and redraws the page. A late answer for an
// earlier choice is dropped, and a player already loaded comes from the page's own cache.
async function loadPlayer() {
  beginLoad();
  if (state.playerId === null || state.playerId === "") return;
  const requestId = ++loadPlayerRequestId;
  const requestMode = state.mode;
  const cacheKey = playerCacheKey(state.playerId, state.mode, state.split, state.season);
  showCareerSeasons(state.playerId, state.mode);
  // Hidden until this load draws it, so the previous hitter's chart never sits under the new one.
  document.getElementById("rolling-xwoba-section").style.display = "none";
  const superseded = () => requestId !== loadPlayerRequestId;

  let data = playerDataCache.get(cacheKey);
  if (!data) {
    // Not cached (and not already being silently prefetched - if it is,
    // just fall through to a normal live fetch rather than waiting on a
    // background request with no progress reporting of its own) - show the
    // real progress bar and fetch live, same as before this cache existed.
    setLoadProgress(true, 0, "Loading player info...");
    try {
      data = await getJSONStreamed(
        `/api/player/${state.playerId}/progress?role=${state.mode}&split=${state.split}&season=${state.season}`,
        (evt) => {
          if (requestId !== loadPlayerRequestId) return;
          setLoadProgress(true, (evt.index / evt.total) * 100, `${evt.step}... (${evt.index}/${evt.total})`);
        }
      );
    } catch (err) {
      if (requestId !== loadPlayerRequestId) return;
      showPlayerMessage(/HTTP 404$/.test(err.message) ? "Player not found. Search for a player above." : LOAD_ERROR);
      return;
    } finally {
      if (requestId === loadPlayerRequestId) setLoadProgress(false, 100, "");
    }
    playerDataCache.set(cacheKey, data);
  }
  if (requestId !== loadPlayerRequestId || requestMode !== state.mode) return;
  showPlayerMessage(null);
  // Silently warm the OTHER splits for this same player/season in the
  // background now that we know this one's real - by the time someone
  // actually clicks ALL/L/R, it's usually already sitting in memory.
  prefetchOtherSplits(state.playerId, state.mode, state.season);
  renderPlayerCard(data);
  renderPercentiles(data.percentiles);
  renderRightPanel(data);
  document.getElementById("last-5-title").textContent = state.mode === "pitcher" ? "Last 5 Outings" : "Last 5 Games";
  document.getElementById("last-5-mount").innerHTML = data.last_5_pending
    ? `<div class="card"><div class="empty-state">Loading recent games...</div></div>`
    : buildLast5Card(data.last_5_games, state.mode, data.il_status);
  if (data.last_5_pending) {
    // The top-performer highlight needs full-day leaderboards (slow on days not
    // seen since the last restart), so the payload carries the games without it
    // and this fills it in once the leaderboards are ready.
    const last5Id = requestId;
    const last5Mode = state.mode;
    getJSON(`/api/player/${state.playerId}/last-5?role=${last5Mode}&season=${state.season}`)
      .then(full => {
        if (last5Id !== loadPlayerRequestId) return;
        document.getElementById("last-5-mount").innerHTML = buildLast5Card(full.last_5_games, last5Mode, data.il_status);
        if (last5Mode === "pitcher") _scheduleAlignSettle();
      })
      .catch(() => {
        if (last5Id === loadPlayerRequestId) {
          document.getElementById("last-5-mount").innerHTML = `<div class="card"><div class="empty-state">${LOAD_ERROR}</div></div>`;
        }
      });
  }
  if (state.mode === "pitcher") {
    _scheduleAlignSettle();
    // Tunneling pairs are fetched separately — season_all_pairs() is slow on
    // first call and would block the main player payload. Fill the placeholder
    // after the page is already rendered.
    const pairsMount = document.getElementById("tunneling-pairs-mount");
    if (pairsMount) {
      const capturedId = requestId;
      fetch(`/api/player/${state.playerId}/tunneling-pairs?season=${state.season}`)
        .then(r => r.json())
        .then(pairs => {
          if (capturedId !== loadPlayerRequestId) return;
          const el = document.getElementById("tunneling-pairs-mount");
          if (el) el.innerHTML = buildTunnelingPairsTable(pairs);
          _scheduleAlignSettle();
        })
        .catch(() => {});
    }
    currentPitchUsage = data.pitch_usage_by_stand;
    renderTable(data.pitch_table, "");
    await renderPitchLocations();
    if (superseded()) return;
    await renderSimilarPlayers();
    if (superseded()) return;
    // Part D: show outing breakdown for pitchers
    const outingSection = document.getElementById("outing-section");
    if (outingSection) {
      outingSection.style.display = "";
      if (typeof window.loadOutings === "function") {
        window.loadOutings(state.playerId, state.season);
      }
    }
  } else {
    renderTable(data.pitch_type_table, "Pitch types under 1% are left out.");
    await renderHitZones();
    if (superseded()) return;
    await renderSimilarPlayers();
    if (superseded()) return;
    // Hide outing section for batters
    const outingSection = document.getElementById("outing-section");
    if (outingSection) outingSection.style.display = "none";
    await renderRollingXwoba(state.playerId, state.season);
  }
}

// Fire-and-forget prefetches for the two most-visited adjacent pages so
// they render instantly when the user navigates there.
function prefetchAdjacentPages(meta) {
  if (typeof prefetchInBackground !== "function") return;
  const date = meta && meta.latest_game_date;
  if (date) {
    prefetchInBackground(`/api/top-performers?date=${date}`);
    prefetchInBackground(`/api/probable-pitchers?date=${date}`);
  }
}

// No remembered player (a real page reload): in season and through the playoffs, open on the top
// performer of the latest game day; in the offseason, on a random strong player, different every
// time (the server decides which, see /api/players/offseason-pick). Falls back to the first pitcher.
async function defaultPlayer() {
  try {
    const pick = await getJSON("/api/players/offseason-pick");
    const picked = pick.player_id && playerSearch.selectDefault((p) => p.player_id === pick.player_id);
    if (picked) return picked;
    const meta = await getMeta();
    const perf = await getJSON(`/api/top-performers?date=${meta.latest_game_date}`);
    const top = perf.entries && perf.entries[0];
    if (top) return playerSearch.selectDefault((p) => p.player_id === top.player_id);
  } catch (err) {
    // fall through to the first pitcher below
  }
  return playerSearch.selectDefault((p) => p.role === "pitcher");
}

let _alignResizeTimer = null;
window.addEventListener("resize", () => {
  clearTimeout(_alignResizeTimer);
  _alignResizeTimer = setTimeout(_alignMovementPlotToLast5, 150);
});

(async function init() {
  state.season = await seasonSelect.load();

  // URL params win over everything — lets external links (probable-pitchers,
  // top performers, etc.) navigate directly to a specific player by ID.
  const urlParams = new URLSearchParams(window.location.search);
  const urlPlayerId = urlParams.get("player_id");
  const urlRole = ["pitcher", "batter"].includes(urlParams.get("role")) ? urlParams.get("role") : null;
  const urlSeason = urlParams.get("season");
  if (urlPlayerId) {
    const pid = Number(urlPlayerId);
    if (urlSeason && urlSeason !== String(state.season)) {
      state.season = Number(urlSeason);
      seasonSelect.set(state.season);
    }
    // The card renders from the link right away; the search box and the current player shared with
    // the other tabs are filled in once the player list arrives. The link's role wins over the
    // listing's: a two-way player can be listed under one role only.
    const listed = playerSearch.load(state.season).then(() =>
      playerSearch.find((p) => p.player_id === pid && p.role === urlRole) || playerSearch.find((p) => p.player_id === pid)
    ).catch(() => null);
    state.playerId = pid;
    state.mode = urlRole || ((await listed) || {}).role || "pitcher";
    applyRoleChrome();
    loadPlayer();
    const player = await listed;
    if (player && state.playerId === pid) {
      // A link without a season opens this one; someone who hasn't played in it gets his latest instead.
      if (!urlSeason && player.latest_season < state.season) {
        state.season = player.latest_season;
        seasonSelect.set(state.season);
        loadPlayer();
      }
      const shown = { ...player, role: state.mode };
      playerSearch.setValue(shown);
      PlayerContext.setCurrent(shown);
    }
    return;
  }

  // No URL params — need the player list before we can pick a default.
  await playerSearch.load(state.season);

  // A player selected on another tab (player/splits/stuff-model/
  // tunneling-model/deception-model all share this) wins over the default -
  // resets to empty on an actual page reload, see player-context.js.
  const remembered = PlayerContext.getCurrent();
  // Picking from the search list loads the page itself. A remembered player can be missing from that list.
  const picked = remembered
    ? playerSearch.selectDefault((p) => p.player_id === remembered.player_id && p.role === remembered.role)
    : await defaultPlayer();
  const chosen = picked ? null : remembered;
  if (chosen) {
    playerSearch.setValue(chosen);
    state.playerId = chosen.player_id;
    state.mode = chosen.role;
    applyRoleChrome();
    await loadPlayer();
  }
  // After the main player renders, prefetch probable-pitchers and top-performers
  // in the background so those pages load instantly when navigated to.
  getJSON("/api/meta").then(prefetchAdjacentPages).catch(() => {});
})();
