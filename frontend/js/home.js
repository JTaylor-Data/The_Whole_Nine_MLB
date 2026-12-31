// Homepage. Each block reads an endpoint another page already uses, except the clips and moves
// (/api/home/*, api/routers/home.py). A block with nothing to show is left out.

const HM_ROWS = 5;
const HM_WINTER_POOL = 12; // the newest winter videos to choose from

// Team box colors for the model leaders, dark enough for white text: {abbreviation: [team id, color]}.
const HM_TEAMS = { ATH: [133, "#003831"], ATL: [144, "#13274F"], AZ: [109, "#A71930"], BAL: [110, "#C73E01"],
  BOS: [111, "#0C2340"], CHC: [112, "#0E3386"], CIN: [113, "#C6011F"], CLE: [114, "#00385D"], COL: [115, "#33006F"],
  CWS: [145, "#27251F"], DET: [116, "#0C2340"], HOU: [117, "#002D62"], KC: [118, "#004687"], LAA: [108, "#BA0021"],
  LAD: [119, "#005A9C"], MIA: [146, "#1B1B1B"], MIL: [158, "#12284B"], MIN: [142, "#002B5C"], NYM: [121, "#002D72"],
  NYY: [147, "#0C2340"], PHI: [143, "#E81828"], PIT: [134, "#27251F"], SD: [135, "#2F241D"], SEA: [136, "#0C2C56"],
  SF: [137, "#27251F"], STL: [138, "#C41E3A"], TB: [139, "#092C5C"], TEX: [140, "#003278"], TOR: [141, "#134A8E"],
  WSH: [120, "#AB0003"] };

// name, what it measures, page, leaderboard address, its rows, the score's field
const HM_MODELS = [
  ["Stuff+", "How good the pitch itself is", "stuff-model.html",
    (s) => `/api/stuff-model/leaderboard?season=${s}&direction=top&n=3`, (d) => d.top, "stuff_plus"],
  ["Location+", "Where the pitch is thrown", "location-model.html",
    (s) => `/api/location/leaderboard?season=${s}&n=3`, (d) => d.top, "score"],
  ["Tunneling+", "How alike two pitches look", "tunneling-model.html",
    (s) => `/api/tunneling/v3/report?season=${s}`, (d) => d.leaderboard.top.slice(0, 3), "score"],
  ["Deception+", "How the delivery plays", "deception-model.html",
    (s) => `/api/deception/leaderboard?season=${s}&n=3`, (d) => d.pitchers, "deception_plus"],
];

const hmAllGames = (n) => (n === 1 ? "1 game" : `All ${n} games`);
const hmId = (id) => document.getElementById(id);
const hmTry = (promise) => promise.catch(() => null);
const hmImg = (src, cls = "") => `<img class="${cls}" src="${src}" alt="" onerror="this.style.visibility='hidden'" />`;
const hmLogo = (id) => hmImg(`https://www.mlbstatic.com/team-logos/${id}.svg`);
const hmDarkLogo = (id) => hmImg(`https://www.mlbstatic.com/team-logos/team-cap-on-dark/${id}.svg`, "hm-dark");
const hmWinterLogo = (id) => hmImg(`https://midfield.mlbstatic.com/v1/team/${id}/spots/72`); // as winter-leagues.js does
const hmPlusColor = (score) => stuffColor(50 + (score - 100) * 2.6);
const hmHead = (title, link, href) => `<div class="hm-head"><h2>${title}</h2><a href="${href}">${link}</a></div>`;
const hmShortDate = (day) =>
  new Date(`${day}T12:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });

// --- What'd You Miss ---

function hmStatLine({ role, stats: s }) {
  if (role === "pitcher") return `${s.ip} IP, ${s.h} H, ${s.r} R, ${s.k} K`;
  return [`${s.h}-${s.ab}`, s.hr > 1 ? `${s.hr} HR` : s.hr && "HR", s.rbi && `${s.rbi} RBI`].filter(Boolean).join(", ");
}

function hmPerformers(title, entries, logo) {
  if (!entries?.length) return "";
  return `<div class="hm-panel hm-perf">${hmHead(title, "All", "top-performers.html")}${entries.slice(0, HM_ROWS).map((e) => {
    const link = e.player_id ? `a href="index.html?player_id=${e.player_id}&role=${e.role}"` : "div";
    return `<${link} class="hm-item">${logo(e.team_id)}<span><b>${escHtml(e.name)}</b><small>${escHtml(hmStatLine(e))}</small></span>
      <em>${escHtml(e.opponent)}</em></${link.split(" ")[0]}>`;
  }).join("")}</div>`;
}

const hmScore = (clip) => ["away", "home"].map((side) =>
  `<span>${hmLogo(clip[side].team_id)}${escHtml(clip[side].abbr)} ${clip[side].runs ?? ""}</span>`).join("")
  + (clip.date ? `<span>${hmShortDate(clip.date)}</span>` : "");

function hmPlay(src, title) {
  const frame = document.createElement("iframe");
  Object.assign(frame, { src, title, allow: "autoplay; encrypted-media; picture-in-picture; fullscreen" });
  hmId("hm-stage").replaceChildren(frame);
  return frame;
}

const hmStage = () => `<div class="hm-stage" id="hm-stage"></div><p class="hm-credit" id="hm-credit"></p>`;

// clips: {title, embed, page} each, plus away and home (and date) for a score or english for a translation, shown
// under the title. onClick is added to the player's address when the visitor picks a clip.
function hmClips(clips, source, site, performers, onClick = "") {
  const arrow = (step, label, path) => `<button type="button" class="hm-step" data-step="${step}" aria-label="${label}">
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"><path d="${path}"/></svg></button>`;
  hmId("hm-hero").innerHTML = `${hmStage()}
    <div class="hm-panel"><div class="hm-head"><h2>Clips</h2><span id="hm-count"></span>
      ${arrow(-1, "Previous clip", "M15 5l-7 7 7 7")}${arrow(1, "Next clip", "M9 5l7 7-7 7")}</div>
      ${clips.map((c) => `<button type="button" class="hm-item hm-clip"><b>${escHtml(c.title)}</b><small>${c.away ? hmScore(c) : escHtml(c.english)}</small></button>`).join("")}
    </div>${performers}`;
  const items = [...document.querySelectorAll(".hm-clip")];
  let current = 0;
  const show = (n, extra) => {
    current = (n + clips.length) % clips.length;
    const { title, embed, page } = clips[current];
    items.forEach((item, i) => item.setAttribute("aria-current", i === current));
    hmId("hm-count").textContent = `${current + 1} of ${clips.length}`;
    hmId("hm-credit").innerHTML = `Clips: ${source} <a href="${escHtml(page)}" target="_blank" rel="noopener">Watch on ${site}</a>`;
    hmPlay(embed + extra, title);
  };
  items.forEach((item, i) => item.addEventListener("click", () => show(i, onClick)));
  document.querySelectorAll(".hm-step").forEach((b) => b.addEventListener("click", () => show(current + Number(b.dataset.step), onClick)));
  show(0, "");
}

// When last night has no clips: five at random from the season's best, new ones on every visit.
async function hmSeasonClips(performers = "") {
  const { season, clips } = await getJSON("content/season-clips.json");
  const pool = [...clips];
  const picks = Array.from({ length: HM_ROWS }, () => pool.splice(Math.floor(Math.random() * pool.length), 1)[0]);
  hmClips(picks.sort((a, b) => a.date.localeCompare(b.date)), "MLB.com", "MLB.com", performers);
  hmId("hm-date").textContent = `${season} season`;
}

// The newest videos of a YouTube playlist already showing in frame, the ones lidom-english.js can translate first: that
// also passes over lineup posts and talk shows. YouTube's player API lists them and its oEmbed address gives each title;
// neither needs a key.
async function hmPlaylistClips(frame) {
  const ids = await new Promise((resolve, reject) => {
    window.onYouTubeIframeAPIReady = () =>
      new YT.Player(frame, { events: { onReady: (e) => resolve(e.target.getPlaylist()?.slice(0, HM_WINTER_POOL) || []), onError: reject } });
    const script = document.createElement("script");
    Object.assign(script, { src: "https://www.youtube.com/iframe_api", onerror: reject });
    document.head.append(script);
  });
  const clips = (await Promise.all(ids.map((id) => hmTry((async () => {
    const page = `https://www.youtube.com/watch?v=${id}`;
    const { title } = await getJSON(`https://www.youtube.com/oembed?format=json&url=${encodeURIComponent(page)}`);
    return { title, page, embed: `https://www.youtube-nocookie.com/embed/${id}`, english: lidomEnglish(title) };
  })())))).filter(Boolean); // a video YouTube won't describe is left out
  if (!clips.length) throw new Error("empty playlist");
  return clips.sort((a, b) => !a.english - !b.english).slice(0, HM_ROWS);
}

// The playlist itself shows while its clips are being listed. The day goes on the performers only: LIDOM can take more
// than a night to post a game, and neither YouTube address says when a video went up.
async function hmWinterHero(playlist, day) {
  const top = await hmTry(getJSON(`/api/winter-leagues/top-performers?date=${day}`));
  const performers = hmPerformers(`Top winter performers <small>${hmShortDate(day)}</small>`, top?.leaders.ALL, hmWinterLogo);
  hmId("hm-hero").innerHTML = hmStage() + performers;
  hmId("hm-credit").textContent = "Clips: LIDOM on YouTube";
  const clips = await hmTry(hmPlaylistClips(hmPlay(playlist, "LIDOM on YouTube")));
  if (clips) hmClips(clips, "LIDOM", "YouTube", performers, "?autoplay=1");
  else await hmSeasonClips(performers);
}

async function hmHero(winter) {
  const data = await hmTry(getJSON("/api/home/clips"));
  const lastNight = winter?.game_days.filter((d) => d < winter.today).pop();
  if (data?.clips.length) {
    const top = await hmTry(getJSON(`/api/top-performers?date=${data.date}`));
    hmClips(data.clips, "MLB.com", "MLB.com", hmPerformers("Top performers", top?.entries.sort((a, b) => b.score - a.score), hmLogo));
    hmId("hm-date").textContent = formatDateLabel(data.date);
  } else if (data?.playlist && lastNight) {
    await hmWinterHero(data.playlist, lastNight);
  } else {
    await hmSeasonClips();
  }
}

// --- Games, article, standings or moves ---

const hmCard = (head, body) => `<section class="hm-card">${head}${body}</section>`;

async function hmStarters() {
  const { games } = await getJSON(`/api/probable-pitchers?date=${todayStr()}`);
  if (!games.length) return "";
  const stuff = (p) => p?.scores?.stuff_plus;
  const total = (g) => (stuff(g.away_probable) || 0) + (stuff(g.home_probable) || 0);
  const starter = (team, p) => `<span>${hmLogo(team.team_id)}${p ? escHtml(p.name.split(" ").slice(1).join(" ") || p.name) : "TBD"}
    ${stuff(p) ? `<b class="hm-chip" style="background:${hmPlusColor(stuff(p))}">${stuff(p).toFixed(0)}</b>` : ""}</span>`;
  const best = [...games].sort((a, b) => total(b) - total(a)).slice(0, HM_ROWS);
  return hmCard(hmHead("Today's starters <small>Stuff+</small>", hmAllGames(games.length), "probable-pitchers.html"),
    `<ul class="hm-games">${best.map((g) => `<li>${starter(g.away_team, g.away_probable)}${starter(g.home_team, g.home_probable)}
      <em>${escHtml((g.game_time_et || "").replace(" ET", ""))}</em></li>`).join("")}</ul>`);
}

async function hmWinterGames(day) {
  const { games } = await getJSON(`/api/winter-leagues/games?date=${day}`);
  if (!games.length) return "";
  const order = { live: 0, scheduled: 1, final: 2 };
  const team = (t) => `<span>${hmWinterLogo(t.team_id)}${escHtml(t.name.replace(/^.* del? | Orientales$/, ""))}${t.runs == null ? "" : `<b>${t.runs}</b>`}</span>`;
  const next = [...games].sort((a, b) => order[a.state] - order[b.state]).slice(0, HM_ROWS);
  return hmCard(hmHead("Winter league games", hmAllGames(games.length), "probable-pitchers.html"),
    `<ul class="hm-games">${next.map((g) => `<li>${team(g.away)}${team(g.home)}<em>${escHtml(g.status.replace(" ET", ""))}</em></li>`).join("")}</ul>`);
}

async function hmArticle() {
  const [article] = (await getJSON("content/articles/index.json")).articles;
  const { teams, tables } = article.preview_table || {};
  const row = (r) => `<tr><td style="background:${teams[r[0]].box};color:${teams[r[0]].text}"><span>${hmDarkLogo(teams[r[0]].id)}${escHtml(r[0])}</span></td>
    <td>${escHtml(r[1])}</td><td style="background:${gradientColor(50 + (r.at(-1) - 100) * 1.2)}">${escHtml(r.at(-1))}</td></tr>`;
  const preview = tables
    ? `<div><table><caption>${escHtml(tables[0].title)}</caption><tbody>${tables[0].rows.slice(0, HM_ROWS).map(row).join("")}</tbody></table></div>`
    : `<img src="${escHtml(article.preview)}" alt="${escHtml(article.preview_alt)}" />`;
  return hmCard(hmHead("Latest article", "All articles", "research.html"),
    `<a class="hm-article" href="research.html">${preview}<span><b>${escHtml(article.title)}</b>
      <small>By ${escHtml(article.author)}<br>${escHtml(article.date)}</small></span></a>`);
}

async function hmDivisions() {
  const { leaders } = await getJSON("/api/playoffs/division-leaders");
  if (!leaders.length) return "";
  // Two columns, AL beside NL: East, Central, West
  const place = ({ division }) => ["East", "Central", "West"].indexOf(division.slice(3)) * 2 + division.startsWith("NL");
  leaders.sort((a, b) => place(a) - place(b));
  return hmCard(hmHead("Division leaders", "Standings", "standings.html"),
    `<ul class="hm-divisions">${leaders.map((t) => `<li>${hmLogo(t.team_id)}<span><small>${escHtml(t.division)}</small>
      ${escHtml(t.name.match(/(\w+ Sox|Blue Jays|\S+)$/)[0].replace("Diamondbacks", "D-backs"))}</span><em><b>${t.wins}-${t.losses}</b>${t.lead ? `+${t.lead}` : "tied"}</em></li>`).join("")}</ul>`);
}

async function hmMoves() {
  const moves = await getJSON(`/api/home/moves?n=${HM_ROWS}`);
  if (!moves.length) return "";
  return hmCard(hmHead("Roster moves", "All rosters", "roster-board.html"),
    `<ul class="hm-moves">${moves.map((m) => `<li><i>${m.team_ids.slice(0, 2).map(hmLogo).join("")}</i>
      <span title="${escHtml(m.text)}">${escHtml(m.text)}</span><em>${hmShortDate(m.date)}</em></li>`).join("")}</ul>`);
}

async function hmRow(winter, meta) {
  const inSeason = ["REGULAR_SEASON", "POSTSEASON"].includes(meta?.season_phase) && meta.season_started;
  const cards = await Promise.all([winter ? hmWinterGames(winter.today) : hmStarters(), hmArticle(),
    inSeason ? hmDivisions() : hmMoves()].map(hmTry));
  hmId("hm-row").innerHTML = cards.filter(Boolean).join("");
}

// --- Models ---

async function hmModels() {
  const season = await getLatestSeason();
  const cards = await Promise.all(HM_MODELS.map(async ([name, what, page, url, rows, score]) => {
    const leaders = rows((await hmTry(getJSON(url(season)))) || { top: [], leaderboard: { top: [] }, pitchers: [] });
    if (!leaders.length) return "";
    const row = (p) => {
      const [id, color] = HM_TEAMS[p.team_abbrev] || [0, "var(--forest)"];
      return `<tr><td style="background:${color}"><span>${hmDarkLogo(id)}${escHtml(p.name)}</span></td>
        <td style="background:${hmPlusColor(p[score])}">${p[score].toFixed(0)}</td></tr>`;
    };
    return `<a class="hm-model" href="${page}"><h3>${name} <small>${what}</small>${name === "Deception+" ? "<i>Provisional</i>" : ""}</h3>
      <table><tbody>${leaders.map(row).join("")}</tbody></table></a>`;
  }));
  hmId("hm-models-title").textContent = `${season} model leaders`;
  hmId("hm-models-mount").innerHTML = cards.join("");
  hmId("hm-models").hidden = !cards.some(Boolean);
}

async function hmSearch() {
  const input = hmId("hm-search");
  const search = createPlayerSearch(input, hmId("hm-search-dropdown"),
    (p) => { location.href = `index.html?player_id=${p.player_id}&role=${p.role}`; });
  await search.load();
  if (input === document.activeElement) input.dispatchEvent(new Event("input")); // typed before the list arrived
}

(async () => {
  hmTry(hmSearch());
  hmTry(hmModels());
  const [status, meta] = await Promise.all([hmTry(getJSON("/api/winter-leagues")), hmTry(getMeta())]);
  const winter = status?.active ? status : null;
  hmTry(hmRow(winter, meta));
  hmHero(winter).catch(() => { hmId("hm-title").hidden = hmId("hm-hero").hidden = true; });
})();
