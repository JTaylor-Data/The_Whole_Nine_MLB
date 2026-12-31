// Games page: puts each game's score and status on its card, and keeps them fresh while games are on.
let liveScoresTimer = null;

async function showLiveScores(day) {
  clearTimeout(liveScoresTimer);
  const input = document.getElementById("date-input");
  let games;
  try {
    ({ games } = await getJSON(`/api/live-scores?date=${day}`));
  } catch (err) { return; } // the cards keep their start times
  if (input.value !== day) return; // another day was picked while this loaded
  for (const [pk, game] of Object.entries(games)) {
    for (const card of document.querySelectorAll(`[data-game-pk="${pk}"]`)) {
      const time = card.querySelector(".game-time");
      if (time) time.textContent = game.status;
      if (game.state !== "live" && game.state !== "final") continue;
      const [away, home] = card.querySelectorAll(".team-abbr");
      setScore(away, game.away, game.home);
      setScore(home, game.home, game.away);
    }
  }
  if (day === todayStr() && Object.values(games).some((g) => g.state === "live" || g.state === "scheduled")) {
    liveScoresTimer = setTimeout(() => showLiveScores(day), document.hidden ? 300000 : 60000);
  }
}

function setScore(abbr, runs, other) {
  abbr.querySelector(".team-runs")?.remove();
  if (runs == null) return;
  const el = document.createElement("div");
  el.className = "team-runs";
  el.style.opacity = runs < other ? 0.55 : 1;
  el.textContent = runs;
  abbr.append(el);
}
