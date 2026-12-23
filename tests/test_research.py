"""The Research page's content (frontend/content/articles): every article has its text, preview and pictures."""
import json
import re
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
INDEX = json.loads((FRONTEND / "content" / "articles" / "index.json").read_text(encoding="utf-8"))


def test_every_article_has_its_files():
    for article in INDEX["articles"]:
        body = (FRONTEND / "content" / "articles" / f"{article['slug']}.html").read_text(encoding="utf-8")
        assert body.count("<p>") >= 3, "the card shows the first three paragraphs"
        assert (FRONTEND / article["preview"]).is_file()
        for src in re.findall(r'<img src="([^"]+)"', body):
            assert (FRONTEND / src).is_file(), f"{article['slug']}: missing {src}"
        assert 1 <= len(article["tags"]) <= 4, "the tags must fit on one line"
