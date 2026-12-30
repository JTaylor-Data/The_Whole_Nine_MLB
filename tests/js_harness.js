// Loads a page's scripts into a bare VM with a stand-in DOM, so their functions can be tested without a browser.
// Run by tests/test_model_pages.py: node js_harness.js <test.js>
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const FRONTEND = path.join(__dirname, "..", "frontend");

function element() {
  const classes = new Set();
  return {
    style: {}, dataset: {}, children: [], value: "", textContent: "", innerHTML: "", id: "", clientWidth: 0,
    attrs: {}, listeners: {},
    classList: {
      add: (c) => classes.add(c), remove: (c) => classes.delete(c), contains: (c) => classes.has(c),
      toggle(c, on = !classes.has(c)) { on ? classes.add(c) : classes.delete(c); return on; },
    },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k] ?? null; },
    hasAttribute(k) { return k in this.attrs; },
    removeAttribute(k) { delete this.attrs[k]; },
    addEventListener(t, f) { this.listeners[t] = f; },
    removeEventListener(t) { delete this.listeners[t]; },
    appendChild(c) { this.children.push(c); },
    querySelectorAll: () => [],
    querySelector: () => null,
    closest: () => null,
    scrollIntoView() {},
  };
}

// scripts: paths under frontend/. Returns the context; document.getElementById makes elements on demand.
function load(scripts, globals = {}) {
  const elements = {};
  const context = vm.createContext({
    console, URLSearchParams, setTimeout, AbortController,
    document: {
      getElementById: (id) => (elements[id] ||= Object.assign(element(), { id })),
      querySelectorAll: () => [], querySelector: () => null,
      createElement: element, addEventListener() {}, dispatchEvent() {},
    },
    location: { search: "", pathname: "/page.html" },
    history: { pushState() {}, replaceState() {} },
    addEventListener() {},
    ...globals,
  });
  context.window = context;
  for (const s of scripts) vm.runInContext(fs.readFileSync(path.join(FRONTEND, s), "utf8"), context, { filename: s });
  // Top-level const/let aren't properties of the context; reach them through run().
  context.run = (code) => vm.runInContext(code, context);
  return context;
}

module.exports = { load, element };
