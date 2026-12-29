"""The Research page's content (frontend/content/articles): every article has its text, preview and pictures."""
import json
import re
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
INDEX = json.loads((FRONTEND / "content" / "articles" / "index.json").read_text(encoding="utf-8"))


def test_every_article_has_its_files():
    for article in INDEX["articles"]:
        body = (FRONTEND / "content" / "articles" / f"{article['slug']}.html").read_text(encoding="utf-8")
        assert body.count("<p>") >= 2, "the card shows the first two paragraphs"
        assert (FRONTEND / article["preview"]).is_file()
        for src in re.findall(r'<img src="([^"]+)"', body):
            assert (FRONTEND / src).is_file(), f"{article['slug']}: missing {src}"


def test_preview_tables_are_complete():
    for article in INDEX["articles"]:
        preview = article.get("preview_table")  # optional: without it the card shows the picture
        for table in preview["tables"] if preview else []:
            assert table["title"] and table["rows"]
            assert all({"id", "box", "text"} <= preview["teams"][row[0]].keys() for row in table["rows"]), "every team needs its logo and colors"
            assert all(len(row) == len(preview["columns"]) for row in table["rows"])


def test_nothing_else_depends_on_the_page():
    """It can be unplugged by deleting its own files and one menu line."""
    # home.js shows the newest article and leaves that card out if the file is gone
    own = {"home.js", "research.html", "research.css", "research.js", "test_research.py", "docx_to_article.py", "research_page.md"}
    root = FRONTEND.parent
    users = []
    for pattern in ("frontend/*.html", "frontend/js/*.js", "frontend/css/*.css", "api/**/*.py", "config/*.py"):
        for path in root.glob(pattern):
            if path.name not in own and re.search(r"research\.(html|js|css)|content/articles", path.read_text(encoding="utf-8", errors="ignore")):
                users.append(path.name)
    assert sorted(users) == ["main.py", "nav.js"]  # main.py: "/" opens the page if it exists, else the player page


def test_site_opens_on_the_homepage_then_articles_then_player(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from api import main
    client = TestClient(main.app, follow_redirects=False)
    assert client.get("/").headers["location"] == "/home.html"
    for name in ("home.html", "research.html", "index.html"):
        (tmp_path / name).write_text(name)
    monkeypatch.setattr(main, "frontend_dir", tmp_path)
    (tmp_path / "home.html").unlink()  # homepage unplugged
    assert client.get("/").headers["location"] == "/research.html"
    (tmp_path / "research.html").unlink()  # Articles page unplugged too
    assert client.get("/").text == "index.html"


def test_link_blocks_are_safe_web_links():
    for article in INDEX["articles"]:
        for link in article.get("links", []):
            assert link["kind"] in ("github", "tableau", "download") and link["label"]
            assert link["url"] == "" or link["url"].startswith("https://"), "empty hides the block; otherwise https only"
