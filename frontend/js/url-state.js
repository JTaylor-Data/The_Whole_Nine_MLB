// The page's choices in the address, so a view can be linked to. A page writes it when the user changes
// something and rebuilds itself from it on load and on Back/Forward.
function getParam(k) {
  return new URLSearchParams(location.search).get(k);
}

// Writes several values; an empty one is removed. push adds a history step, so Back returns to the view
// before; otherwise the current step is updated.
function setParams(values, push = false) {
  const params = new URLSearchParams(location.search);
  for (const [k, v] of Object.entries(values)) {
    if (v == null || v === "") params.delete(k); else params.set(k, String(v));
  }
  const query = params.toString();
  if (query === location.search.replace(/^\?/, "")) return;
  history[push ? "pushState" : "replaceState"](null, "", location.pathname + (query ? "?" + query : ""));
}

function setParam(k, v) {
  setParams({ [k]: v });
}
