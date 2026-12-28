// Research page: the cards come from content/articles/index.json, each article's text from
// content/articles/<slug>.html (made by tools/maintenance/docx_to_article.py). All text from
// those files goes in through textContent or DOMParser, never string-pasted into the page.
const RS_EXCERPT_PARAGRAPHS = 2;
const RS_WORDS_PER_MINUTE = 220;
// Icons for the link blocks under a card (index.json "links", each {kind, label, url}); a link
// with no url yet is simply not shown.
const RS_ICONS = {
  github: `<svg viewBox="0 0 24 24" fill="currentColor"><path d="M12 .5C5.73.5.98 5.24.98 11.5c0 5 3.24 9.24 7.75 10.74.57.1.78-.25.78-.55v-2.1c-3.15.68-3.81-1.34-3.81-1.34-.52-1.3-1.26-1.65-1.26-1.65-1.03-.7.08-.69.08-.69 1.14.08 1.74 1.17 1.74 1.17 1.01 1.73 2.65 1.23 3.3.94.1-.73.4-1.23.72-1.51-2.52-.29-5.16-1.26-5.16-5.6 0-1.24.44-2.25 1.17-3.04-.12-.29-.5-1.44.11-3 0 0 .96-.31 3.15 1.16a10.9 10.9 0 0 1 5.74 0c2.18-1.47 3.14-1.16 3.14-1.16.62 1.56.23 2.71.11 3 .73.79 1.17 1.8 1.17 3.04 0 4.35-2.64 5.3-5.17 5.59.41.35.77 1.04.77 2.1v3.11c0 .3.2.66.79.55A10.52 10.52 0 0 0 23.02 11.5C23.02 5.24 18.27.5 12 .5z"/></svg>`,
  tableau: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 20V10M10 20V4M16 20v-8M22 20H2"/></svg>',
  download: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12m0 0l-4.5-4.5M12 15l4.5-4.5M4 20h16"/></svg>',
};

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
    "This is student work. It may contain mistakes. All respectful discussions and feedback are welcome at ",
    link, ".");
}

// The small floating contents block on the left of the reading window: "Intro" (the top) and one button per section heading.
function rsContents(content) {
  const toc = rsEl("nav", "rs-toc");
  toc.setAttribute("aria-label", "Sections");
  const add = (label, go) => {
    const item = rsEl("button", "rs-toc-item", label);
    item.type = "button";
    item.addEventListener("click", go);
    toc.append(item);
  };
  add("Intro", () => toc.parentElement.querySelector(".rs-win-scroll").scrollTo({ top: 0, behavior: "smooth" }));
  for (const heading of content.querySelectorAll("h2")) {
    add(heading.textContent, () => heading.scrollIntoView({ behavior: "smooth", block: "start" }));
  }
  return toc;
}

function rsWindow(article, body) {
  const dialog = rsEl("dialog", "rs-win");
  dialog.setAttribute("aria-label", article.title);
  const close = rsEl("button", "rs-btn ghost", "Close \u2715");
  close.type = "button";
  close.addEventListener("click", () => dialog.close());
  const meta = rsEl("p", "rs-meta", `By ${article.author} \u00b7 ${article.date}`);
  const content = rsEl("div", "rs-article", [...body.children].map((n) => n.cloneNode(true)));
  dialog.append(
    rsEl("div", "rs-win-head", [rsEl("span", "rs-win-title", article.title), close]),
    rsEl("div", "rs-win-scroll", [rsEl("h1", "", article.title), meta, content]),
    rsContents(content),
  );
  // A click on the dimmed area outside the window closes it too.
  dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });
  dialog.addEventListener("close", () => dialog.remove());
  return dialog;
}

function rsLinks(links) {
  return rsEl("div", "rs-links", (links || []).filter((l) => l.url).map((l) => {
    const a = rsEl("a", "rs-link", l.label);
    a.href = l.url;
    a.target = "_blank";
    a.rel = "noopener";
    a.insertAdjacentHTML("afterbegin", RS_ICONS[l.kind] || "");  // our own icon markup, never file text
    return a;
  }));
}

// The top of a card: the article's own tables (index.json "preview_table") if it has them, else its picture.
function rsPreview(article) {
  if (!article.preview_table) {
    const img = rsEl("img");
    img.src = article.preview;
    img.alt = article.preview_alt || "";
    return rsEl("div", "rs-card-img", img);
  }
  const { columns, tables, teams } = article.preview_table;
  return rsEl("div", "rs-card-tables", tables.map((t) => {
    const distances = t.rows.map((row) => Math.abs(row.at(-1) - 100));
    const nearest = Math.min(...distances);
    const spread = Math.max(...distances) - nearest || 1;
    return rsEl("table", "", [
      rsEl("caption", "", t.title),
      rsEl("thead", "", rsEl("tr", "", columns.map((c) => rsEl("th", "", c)))),
      rsEl("tbody", "", t.rows.map((row, i) => rsPreviewRow(row, teams[row[0]], (distances[i] - nearest) / spread))),
    ]);
  }));
}

// First cell: the team and its logo in the team's colors. Last cell: a plus score (100 = average) on the
// site's red (high) to blue (low) scale. extreme is 0 to 1 within the table, so the fade fills the list.
function rsPreviewRow(row, team, extreme) {
  const logo = rsEl("img");
  logo.src = `https://www.mlbstatic.com/team-logos/team-cap-on-dark/${team.id}.svg`;
  logo.alt = "";
  const name = rsEl("td", "", rsEl("span", "rs-team", [logo, row[0]]));
  name.style.background = team.box;
  name.style.color = team.text;
  const score = rsEl("td", "", row.at(-1));
  score.style.background = gradientColor(50 + Math.sign(row.at(-1) - 100) * (15 + 35 * extreme));
  return rsEl("tr", "", [name, ...row.slice(1, -1).map((v) => rsEl("td", "", v)), score]);
}

function rsCard(article, body) {
  const words = body.textContent.trim().split(/\s+/).length;
  const minutes = Math.max(1, Math.round(words / RS_WORDS_PER_MINUTE));
  const paragraphs = [...body.querySelectorAll(":scope > p")].slice(0, RS_EXCERPT_PARAGRAPHS);
  const more = rsEl("button", "rs-btn", "Read more");
  more.type = "button";
  more.addEventListener("click", () => {
    const dialog = rsWindow(article, body);
    document.body.append(dialog);
    dialog.showModal();
    dialog.querySelector(".rs-win-scroll").scrollTop = 0;
  });
  return rsEl("article", "rs-card", [
    rsPreview(article),
    rsEl("div", "rs-card-body", [
      rsEl("h2", "", article.title),
      rsEl("p", "rs-meta", `By ${article.author} \u00b7 ${article.date} \u00b7 ${minutes} min read`),
      rsEl("div", "rs-excerpt", paragraphs.map((p) => rsEl("p", "", p.textContent))),
      more,
      rsLinks(article.links),
    ]),
  ]);
}

async function rsStart() {
  // The site opens here, so the Player tab is cream to point visitors to the dashboard.
  document.querySelector('.nav-links a[href="index.html"]')?.classList.add("rs-spot");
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
