// Research page: the cards come from content/articles/index.json, each article's text from
// content/articles/<slug>.html (made by tools/maintenance/docx_to_article.py). All text from
// those files goes in through textContent or DOMParser, never string-pasted into the page.
const RS_EXCERPT_PARAGRAPHS = 2;
const RS_WORDS_PER_MINUTE = 220;

function rsEl(tag, className, children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...[].concat(children ?? []).map((c) => (c instanceof Node ? c : String(c))));
  return node;
}

async function rsFetch(path) {
  const res = await fetch(path);
  if (!res.ok) throw new Error(`${path}: ${res.status}`);
  return res;
}

// The article file is our own markup, but it is still parsed into a detached document and
// only its content nodes are adopted.
function rsParse(htmlText) {
  return new DOMParser().parseFromString(htmlText, "text/html").body;
}

function rsNote(email) {
  const note = document.getElementById("research-note");
  const link = rsEl("a", "", email);
  link.href = `mailto:${email}`;
  note.append(
    "This is student work. Everything presented is completed to the best of my own ability. With this in mind, " +
    "I would like to remind you that I am capable of making mistakes, and these pieces are an honest attempt at an " +
    "interesting contribution to the public sabermetric discourse. All articles are written by a human; artificial " +
    "intelligence was used only for data collection and processing. Please feel free to reach out to me at ",
    link, " with any constructive comments. Hope you enjoy!");
}

function rsWindow(article, body) {
  const dialog = rsEl("dialog", "rs-win");
  dialog.setAttribute("aria-label", article.title);
  const close = rsEl("button", "rs-btn ghost", "Close \u2715");
  close.type = "button";
  close.addEventListener("click", () => dialog.close());
  const meta = rsEl("p", "rs-meta", [`By ${article.author} \u00b7 ${article.date}`,
    article.note ? rsEl("span", "rs-first", article.note) : ""]);
  const content = rsEl("div", "rs-article", [...body.children].map((n) => n.cloneNode(true)));
  dialog.append(
    rsEl("div", "rs-win-head", [rsEl("span", "", "RESEARCH"), close]),
    rsEl("div", "rs-win-scroll", [rsEl("h1", "", article.title), meta, content]),
  );
  // A click on the dimmed area outside the window closes it too.
  dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });
  dialog.addEventListener("close", () => dialog.remove());
  return dialog;
}

function rsCard(article, body) {
  const words = body.textContent.trim().split(/\s+/).length;
  const minutes = Math.max(1, Math.round(words / RS_WORDS_PER_MINUTE));
  const paragraphs = [...body.querySelectorAll(":scope > p")].slice(0, RS_EXCERPT_PARAGRAPHS);
  const img = rsEl("img");
  img.src = article.preview;
  img.alt = article.preview_alt || "";
  const more = rsEl("button", "rs-btn", "Read more");
  more.type = "button";
  more.addEventListener("click", () => {
    const dialog = rsWindow(article, body);
    document.body.append(dialog);
    dialog.showModal();
    dialog.querySelector(".rs-win-scroll").scrollTop = 0;
  });
  return rsEl("article", "rs-card", [
    rsEl("div", "rs-card-img", img),
    rsEl("div", "rs-card-body", [
      rsEl("div", "rs-tags", article.tags.map((t) => rsEl("span", "rs-tag", t))),
      rsEl("h2", "", article.title),
      rsEl("p", "rs-meta", [`By ${article.author} \u00b7 ${article.date} \u00b7 ${minutes} min read`,
        article.note ? rsEl("span", "rs-first", article.note) : ""]),
      rsEl("div", "rs-excerpt", paragraphs.map((p) => rsEl("p", "", p.textContent))),
      more,
    ]),
  ]);
}

async function rsStart() {
  const mount = document.getElementById("research-mount");
  try {
    const index = await (await rsFetch("content/articles/index.json")).json();
    rsNote(index.contact_email);
    for (const article of index.articles) {
      const body = rsParse(await (await rsFetch(`content/articles/${article.slug}.html`)).text());
      mount.append(rsCard(article, body));
    }
    mount.append(rsEl("div", "rs-soon", "Coming soon: CE+"));
  } catch (err) {
    mount.replaceChildren(rsEl("p", "muted", "The research page couldn't load. Try again in a minute."));
  }
}

document.addEventListener("DOMContentLoaded", rsStart);
