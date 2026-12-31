/*
 * Reusable searchable/scrollable player picker - replaces the old
 * Pitcher/Batter toggle + giant <select> pattern. Fetches the merged
 * (player, role) list once, filters client-side as you type (fast enough
 * for ~1-2K rows), shows a scrollable dropdown, and reports {player_id,
 * name, team_id, role} back to the caller on selection - the caller no
 * longer manages a separate "mode" state, the selected player carries
 * their own role.
 *
 * Only a player the user picks goes into recent searches; selectDefault()
 * (the page choosing one) does not. setsCurrent: false keeps a page's picks
 * from changing the current player shared across tabs (Compare uses it).
 * onSelect's second argument is true when the user did the picking.
 */
const PLAYER_SEARCH_RESULTS = 5;

// One result: team logo, name, then the facts (position, bats/throws, height, weight, years). A fact that is
// missing leaves its column empty. prospects.js uses it too, for its own search. attrs go on the row.
function playerSearchCard(teamId, name, facts, attrs) {
  return `
    <div class="player-search-item" ${attrs}>
      <i><img src="https://www.mlbstatic.com/team-logos/${teamId}.svg" alt="" onerror="this.remove()" /></i>
      <b>${name}</b>${facts.map((f) => `<span>${f ?? ""}</span>`).join("")}
    </div>`;
}

const playerSearchHeading = (title, facts) =>
  `<div class="player-search-heading"><i></i><b>${title}</b>${facts.map((f) => `<span>${f}</span>`).join("")}</div>`;

function createPlayerSearch(inputEl, dropdownEl, onSelect, { roleFilter, setsCurrent = true } = {}) {
  let allPlayers = [];
  let ranked = []; // allPlayers in the order results show
  let matches = [];
  let activeIndex = -1;
  if (!inputEl.hasAttribute("aria-label")) inputEl.setAttribute("aria-label", "Search for a player");
  // A combobox to screen readers: focus stays in the box while the arrows move through the list.
  inputEl.setAttribute("role", "combobox");
  inputEl.setAttribute("aria-autocomplete", "list");
  inputEl.setAttribute("aria-expanded", "false");
  inputEl.setAttribute("aria-controls", dropdownEl.id);
  dropdownEl.setAttribute("role", "listbox");
  dropdownEl.setAttribute("aria-label", "Players");

  function setOpen(open) {
    dropdownEl.style.display = open ? "block" : "none";
    inputEl.setAttribute("aria-expanded", String(open));
    if (!open) inputEl.removeAttribute("aria-activedescendant");
  }

  function showMessage(text) {
    dropdownEl.innerHTML = `<div class="player-search-empty" role="option" aria-disabled="true">${text}</div>`;
    setOpen(true);
  }

  // Accent-fold so typing "Gimenez" or "Munoz" (no diacritics, the common
  // case) still matches "Giménez" / "Muñoz".
  const DIACRITICS_RE = new RegExp("[̀-ͯ]", "g");
  function fold(s) {
    return s.normalize("NFD").replace(DIACRITICS_RE, "").toLowerCase();
  }

  // Pitchers: handedness + SP/RP (e.g. "R-SP", "L-RP" - unclassified
  // pitchers, usually too few appearances to call either way, default to
  // RP same as the Last 5 Outings card's own fallback). Batters: LHH/RHH,
  // matching the same "handedness box" label used elsewhere on this site;
  // switch hitters show "SHH" (bats='S').
  function roleTag(p) {
    if (p.role === "pitcher") return `${p.throws || "?"}-${p.pitcher_role || "RP"}`;
    return `${p.bats || "?"}HH`;
  }

  function facts(p) {
    const position = p.role === "pitcher" ? p.pitcher_role || "P" : p.position;
    const height = p.height_in && `${Math.floor(p.height_in / 12)}'${p.height_in % 12}"`;
    const years = p.debut_year && (p.debut_year < p.latest_season ? `${p.debut_year}\u2013${p.latest_season}` : p.debut_year);
    return [position, `${p.bats || "?"}/${p.throws || "?"}`, height, p.weight_lb && `${p.weight_lb} lb`, years];
  }

  // Current players first, then the most years in MLB. "Current" is the latest season of most players, so the first
  // days of a new season don't push everyone who hasn't played yet below the retired.
  function rank(players) {
    const count = {};
    players.forEach((p) => { count[p.latest_season] = (count[p.latest_season] || 0) + 1; });
    const current = Math.max(...Object.keys(count).filter((s) => count[s] === Math.max(...Object.values(count))));
    const years = (p) => p.latest_season - (p.debut_year || p.latest_season);
    return [...players].sort((a, b) => (b.latest_season >= current) - (a.latest_season >= current)
      || years(b) - years(a) || a._folded.localeCompare(b._folded));
  }

  // A name with a word that starts with the query beats one that only contains it.
  function closest(q) {
    const found = ranked.filter((p) => p._folded.includes(q));
    const starts = (p) => ` ${p._folded}`.includes(` ${q}`);
    return [...found.filter(starts), ...found.filter((p) => !starts(p))].slice(0, PLAYER_SEARCH_RESULTS);
  }

  function render(query) {
    const q = fold(query.trim());
    let heading = "";
    activeIndex = -1;
    inputEl.removeAttribute("aria-activedescendant");

    if (!q) {
      // Empty box: show recent searches instead of dumping the first 40
      // players in the list, which was never a meaningful default order.
      const recent = (typeof PlayerContext !== "undefined" ? PlayerContext.getRecent() : [])
        .filter((p) => !roleFilter || p.role === roleFilter)
        // A player opened from a link was stored without their handedness; the full list has it.
        .map((p) => allPlayers.find((x) => x.player_id === p.player_id && x.role === p.role) || p);
      matches = recent;
      heading = "Recent Searches";
      if (!matches.length) {
        showMessage("No recent searches");
        return;
      }
    } else {
      // p._folded is precomputed once in load() below, not re-folded
      // (normalize + regex replace) on every single keystroke against the
      // full ~1-2K player list.
      matches = closest(q);
      if (!matches.length) {
        showMessage("No matches");
        return;
      }
    }

    dropdownEl.innerHTML = playerSearchHeading(heading, ["Pos", "B/T", "Height", "Weight", "MLB years"])
      + matches.map((p, i) => playerSearchCard(p.team_id, p.name, facts(p),
        `data-index="${i}" id="${dropdownEl.id}-${i}" role="option" aria-selected="false"`)).join("");
    dropdownEl.querySelector(".player-search-heading").setAttribute("aria-hidden", "true");
    setOpen(true);

    [...dropdownEl.querySelectorAll(".player-search-item")].forEach((el) => {
      el.addEventListener("mousedown", (e) => {
        e.preventDefault();
        userSelect(matches[Number(el.dataset.index)]);
      });
    });
  }

  function updateActive() {
    const items = [...dropdownEl.querySelectorAll(".player-search-item")];
    items.forEach((el, i) => {
      el.classList.toggle("active", i === activeIndex);
      el.setAttribute("aria-selected", String(i === activeIndex));
    });
    if (activeIndex < 0) return;
    inputEl.setAttribute("aria-activedescendant", items[activeIndex].id);
    items[activeIndex].scrollIntoView({ block: "nearest" });
  }

  function select(p, byUser = false) {
    inputEl.value = `${p.name} (${roleTag(p)})`;
    setOpen(false);
    if (setsCurrent && typeof PlayerContext !== "undefined") PlayerContext.setCurrent(p);
    onSelect(p, byUser);
  }

  function userSelect(p) {
    if (typeof PlayerContext !== "undefined") PlayerContext.recordRecent(p);
    select(p, true);
  }

  // Named (not inline-arrow) so destroy() below can actually remove them -
  // an anonymous listener can never be un-registered.
  const onInput = () => render(inputEl.value);
  const onFocus = () => render(inputEl.value);
  const onBlur = () => setTimeout(() => setOpen(false), 150);
  const onKeydown = (e) => {
    if (dropdownEl.style.display !== "block") {
      // Arrows reopen a list closed with Escape.
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); render(inputEl.value); }
      return;
    }
    if (e.key === "Escape") { setOpen(false); return; }
    if (!matches.length) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      activeIndex = Math.min(activeIndex + 1, matches.length - 1);
      updateActive();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      activeIndex = Math.max(activeIndex - 1, 0);
      updateActive();
    } else if (e.key === "Enter") {
      e.preventDefault();
      // Nothing highlighted: a typed query takes its first match; an empty box (recent searches) does nothing.
      if (activeIndex >= 0) userSelect(matches[activeIndex]);
      else if (inputEl.value.trim()) userSelect(matches[0]);
    }
  };
  inputEl.addEventListener("input", onInput);
  inputEl.addEventListener("focus", onFocus);
  inputEl.addEventListener("blur", onBlur);
  inputEl.addEventListener("keydown", onKeydown);

  return {
    async load(_season) {
      const resp = await fetch("/api/players/all");
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const players = await resp.json();
      const filtered = roleFilter ? players.filter((p) => p.role === roleFilter) : players;
      allPlayers = filtered.map((p) => ({ ...p, _folded: fold(p.name) }));
      ranked = rank(allPlayers);
    },
    find(predicate) {
      return allPlayers.find(predicate);
    },
    selectDefault(predicate) {
      const found = predicate ? allPlayers.find(predicate) : allPlayers[0];
      if (found) select(found);
      return found;
    },
    setValue(p) {
      inputEl.value = `${p.name} (${roleTag(p)})`;
    },
    // Call before re-creating a search instance on the SAME input/dropdown
    // elements (e.g. compare.js rebuilding on a role toggle) - without this,
    // every rebuild stacked another full set of listeners + closure state on
    // the same DOM nodes (a real, confirmed bug: every keystroke fired
    // render() once per stacked instance, and Enter fired select()/onSelect
    // once per instance too, each with its own stale `matches`).
    destroy() {
      inputEl.removeEventListener("input", onInput);
      inputEl.removeEventListener("focus", onFocus);
      inputEl.removeEventListener("blur", onBlur);
      inputEl.removeEventListener("keydown", onKeydown);
    },
  };
}
