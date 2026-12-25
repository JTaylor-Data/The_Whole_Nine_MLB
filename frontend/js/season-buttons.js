/*
 * Year buttons for the player page: the two newest seasons as plain buttons, then a third button
 * with its own arrow beside it that lists the older ones. Picking an older year puts it on the
 * third button, so the two newest stay one click away. Same load/set/value/setSeasons surface as
 * createSeasonSelect, so the page can swap between them.
 */
function createSeasonButtons(rootEl, onChange) {
  let seasons = [];
  let selected = null;
  let third = null; // the year shown on the third button
  let fromMenu = false; // true when the selected year was just picked from the arrow's list

  function pick(year, viaMenu) {
    selected = year;
    fromMenu = !!viaMenu;
    render();
    onChange(year);
  }

  function button(year, cls) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = cls + (year === selected ? " active" : "");
    b.textContent = year;
    b.addEventListener("click", () => pick(year));
    return b;
  }

  function render() {
    rootEl.innerHTML = "";
    if (!seasons.length) return;
    seasons.slice(0, 2).forEach((y) => rootEl.appendChild(button(y, "yr")));
    const older = seasons.slice(2);
    if (!older.length) return;
    if (!older.includes(third)) third = older[0];
    if (older.length === 1) return rootEl.appendChild(button(third, "yr"));

    const split = document.createElement("div");
    split.className = "yr-split" + (third === selected && fromMenu ? " caret-active" : "");
    split.appendChild(button(third, "yr yr-main"));
    const caret = document.createElement("button");
    caret.type = "button";
    caret.className = "yr yr-caret";
    caret.setAttribute("aria-label", "Older seasons");
    caret.innerHTML = '<span class="caret"></span>';
    const menu = document.createElement("div");
    menu.className = "yr-menu";
    older.filter((y) => y !== third).forEach((y) => {
      const item = document.createElement("button");
      item.type = "button";
      item.textContent = y;
      item.addEventListener("click", () => { third = y; pick(y, true); });
      menu.appendChild(item);
    });
    caret.addEventListener("click", (e) => { e.stopPropagation(); menu.classList.toggle("open"); });
    split.append(caret, menu);
    rootEl.appendChild(split);
  }

  document.addEventListener("click", () => {
    const open = rootEl.querySelector(".yr-menu.open");
    if (open) open.classList.remove("open");
  });

  return {
    // Starts with every pulled season; the page narrows it to the player's career with setSeasons.
    async load() {
      const meta = await getMeta();
      seasons = meta.available_seasons && meta.available_seasons.length ? meta.available_seasons : [meta.current_season];
      selected = seasons[0];
      render();
      return selected;
    },
    // Years inside one player's career, newest first. Keeps the current year if it is still there.
    setSeasons(list) {
      if (!list || !list.length) return;
      seasons = list;

      render();
    },
    get value() { return selected; },
    set(season) { selected = season; fromMenu = false; if (seasons.includes(season) && !seasons.slice(0, 2).includes(season)) third = season; render(); },
  };
}
