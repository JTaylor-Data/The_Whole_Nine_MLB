"""Small checks on the pages' own HTML and JS. JS functions are run with node (skipped without it)."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


def read(name):
    return (FRONTEND / name).read_text(encoding="utf-8")


def run_js(name, functions, expression):
    """The value of `expression` with the named top-level functions of js/<name> defined."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    source = read(f"js/{name}")
    parts = [re.search(rf"^(?:async )?function {f}\(.*?^}}$|^const {f} = .*?;$", source, re.M | re.S).group(0)
             for f in functions]
    script = "\n".join(parts) + f"\nprocess.stdout.write(String({expression}));"
    return subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", check=True).stdout


@pytest.mark.parametrize("page", ["top-performers.html", "probable-pitchers.html"])
def test_postseason_banner_only_in_the_postseason(page):
    assert "if(m.season_phase==='POSTSEASON')" in read(page)


def test_final_standings_banner_names_the_picked_season():
    assert 'getElementById("rs-freeze-year").textContent = state.season' in read("js/standings.js")
    assert "current_season" not in read("standings.html")


@pytest.mark.parametrize("spots", [2, 3, 5])
def test_wild_card_line_is_under_the_last_spot(spots):
    race = (f"Array.from({{length: 7}}, (_, i) => ({{rank: i + 1, in_wc_spot: i < {spots}, run_diff: 0, "
            "win_pct: 0.5, games_back: null}))")
    html = run_js("playoffs.js", ["wildcardHtml", "teamLogoHtml", "teamNameHtml"], f"wildcardHtml({race})")
    rows = re.findall(r'<tr class="([^"]*)"', html)
    assert [i for i, classes in enumerate(rows) if "wc-cutline" in classes] == [spots - 1]


@pytest.mark.parametrize("status,shown", [
    ("Scheduled", "7:05 PM ET"), ("Pre-Game", "7:05 PM ET"), ("Postponed", "Postponed"),
    ("Final", "Final"), ("Game Over", "Final"),
])
def test_games_page_says_when_a_game_is_off_or_over(status, shown):
    game = f'{{status: "{status}", game_time_et: "7:05 PM ET"}}'
    assert run_js("probable-pitchers.js", ["gameTimeLabel"], f"gameTimeLabel({game})") == shown


def test_failed_game_logs_are_not_called_no_starts():
    functions = ["recentSummaryHtml", "statBlock"]
    assert "unavailable" in run_js("probable-pitchers.js", functions, "recentSummaryHtml(false)")
    assert "No starts this season" in run_js("probable-pitchers.js", functions, "recentSummaryHtml(null)")


def test_prospect_headshots_are_asked_for_small():
    stored = "https://img.mlbstatic.com/x/c_fill,g_auto/w_360/v1/people/1/headshot/milb/current"
    assert "/w_96/" in run_js("prospects.js", ["headshot"], f'headshot({{headshot_url: "{stored}"}}, 96)')


def test_stadium_photos_stay_small():
    heavy = [p.name for p in (FRONTEND / "img" / "stadiums").glob("*.jpg") if p.stat().st_size > 250_000]
    assert not heavy, "resize to about 1000 px wide before adding"


def _contrast(a, b):
    def luminance(rgb):
        channels = [c / 255 / 12.92 if c / 255 <= 0.04045 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in rgb]
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
    low, high = sorted((luminance(a), luminance(b)))
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("name", ["diff-up", "diff-down"])
def test_difference_colours_are_readable_on_tinted_rows(name):
    css = read("css/theme.css")

    def rgb(value):
        return [int(value[i:i + 2], 16) for i in (1, 3, 5)]

    def variable(var):
        return rgb(re.search(rf"--{var}: (#\w{{6}});", css).group(1))

    colour, share = re.search(rf"--{name}: color-mix\(in srgb, (#\w{{6}}) (\d+)%, var\(--text\)\);", css).groups()
    mixed = [c * int(share) / 100 + t * (1 - int(share) / 100) for c, t in zip(rgb(colour), variable("text"))]
    assert _contrast(mixed, variable("bark-tint")) >= 4.5


@pytest.mark.parametrize("page", ["top-performers.html", "probable-pitchers.html", "prospects.html", "roster-board.html"])
def test_form_fields_have_labels(page):
    fields = re.findall(r"<(?:input|select)\b[^>]*>", read(page))
    assert fields and all("aria-label=" in field for field in fields)


@pytest.mark.parametrize("games,shown", [(1, "1 game"), (15, "All 15 games")])
def test_home_game_count_wording(games, shown):
    assert run_js("home.js", ["hmAllGames"], f"hmAllGames({games})") == shown
