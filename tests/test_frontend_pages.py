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
