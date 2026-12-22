// Spring training on the Games tab, from a week before spring training until the regular
// schedule takes over (api/routers/spring_games.py). Reuses the winter league page's cards
// and box scores (js/winter-leagues.js); probable-pitchers.js calls showSpringGames() after
// showWinterLeagues() and loads the MLB view only if both return false.

async function showSpringGames() {
  wlBase = "/api/spring-games";
  wlEmptyText = "No spring training games on this date.";
  if (!(await wlStart(wlLoadGames))) return false;
  document.title = document.title.replace("Probable Pitchers", "Spring Training");
  document.querySelector("h1").textContent = "Spring Training";
  const tab = document.querySelector("#subnav a.active");
  if (tab) tab.textContent = "Spring Training";
  document.getElementById("freshness-note").textContent =
    "Spring training games, starting a week before camp opens. Times are Eastern. Click a played game for its box score.";
  wlLoad(wlSeason.today);
  return true;
}
