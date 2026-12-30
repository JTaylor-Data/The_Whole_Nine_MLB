// The page's choices in the address, so a view can be linked to.
function getParam(k) {
  return new URLSearchParams(location.search).get(k);
}

function setParam(k, v) {
  const params = new URLSearchParams(location.search);
  if (v == null || v === "") params.delete(k); else params.set(k, String(v));
  history.replaceState(null, "", location.pathname + (params.toString() ? "?" + params.toString() : ""));
}
