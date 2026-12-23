"""Turns a Word export of an article into the page fragment and images the Research page shows.

    py tools/maintenance/docx_to_article.py article.docx luck-plus

(In Google Docs: File > Download > Microsoft Word.) Writes frontend/content/articles/<slug>.html (the article
body without its title) and copies the images to frontend/img/research/<slug>/. Needs no packages.

What it understands: paragraphs, bold and italic, a short all-bold line as a section heading, a numbered line as
a smaller heading, and pictures (two in one paragraph sit side by side). Anything else is left out, so look at
the result in the page.
"""
import html
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
ROOT = Path(__file__).resolve().parents[2]


def _on(props, tag):
    node = props.find(W + tag) if props is not None else None
    return node is not None and node.get(W + "val") not in ("0", "false", "none")


def _runs(paragraph):
    """[(text, bold, italic)] with neighbours of the same style merged."""
    out = []
    for run in paragraph.iter(W + "r"):
        text = "".join(t.text or "" for t in run.iter(W + "t"))
        if not text:
            continue
        props = run.find(W + "rPr")
        style = (text, _on(props, "b"), _on(props, "i"))
        if out and out[-1][1:] == style[1:]:
            out[-1] = (out[-1][0] + text, *style[1:])
        else:
            out.append(style)
    return out


def _inline(runs):
    parts = []
    for text, bold, italic in runs:
        piece = html.escape(text)
        if italic:
            piece = f"<em>{piece}</em>"
        if bold:
            piece = f"<strong>{piece}</strong>"
        parts.append(piece)
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def _words(text):
    return re.sub(r"\s+", " ", text).strip()


def _check_wording(body, page):
    """Stops with an error unless the page holds exactly the document's own words, in order (apart from the
    title, which the page shows itself, and spacing)."""
    source = _words(" ".join("".join(t.text or "" for t in p.iter(W + "t")) for p in body.findall(W + "p")[1:]))
    # Block tags separate words; bold and italic tags do not.
    page_text = _words(html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"</(p|h2|h3|div)>", " ", page))))
    if source != page_text:
        position = next((i for i, (x, y) in enumerate(zip(source, page_text)) if x != y), min(len(source), len(page_text)))
        raise SystemExit(f"The page's words differ from the document at character {position}:\n"
                         f"  document: ...{source[max(0, position - 40):position + 40]}...\n"
                         f"  page:     ...{page_text[max(0, position - 40):position + 40]}...")
    print(f"Checked: the page holds all {len(source.split()):,} words of the document, unchanged.")


def convert(docx, slug):
    archive = zipfile.ZipFile(docx)
    rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(archive.read("word/_rels/document.xml.rels"))
            if r.get("Target", "").startswith("media/")}
    body = ET.fromstring(archive.read("word/document.xml")).find(W + "body")
    images_dir = ROOT / "frontend" / "img" / "research" / slug
    images_dir.mkdir(parents=True, exist_ok=True)
    for old in images_dir.glob("figure-*"):  # the page's other pictures (its banner) stay
        old.unlink()
    blocks, figure = [], 0
    for index, paragraph in enumerate(body.findall(W + "p")):
        pics = [b.get(R + "embed") for b in paragraph.iter(A + "blip")]
        if pics:
            tags = []
            for rid in pics:
                figure += 1
                name = f"figure-{figure}{Path(rels[rid]).suffix}"
                (images_dir / name).write_bytes(archive.read("word/" + rels[rid]))
                tags.append(f'<img src="img/research/{slug}/{name}" alt="Figure {figure}" loading="lazy">')
            blocks.append(f'<div class="figure{" pair" if len(tags) > 1 else ""}">{"".join(tags)}</div>')
            continue
        runs = _runs(paragraph)
        text = "".join(t for t, _, _ in runs).strip()
        if not text or index == 0:  # blank lines, and the title (the page shows it itself)
            continue
        numbered = paragraph.find(f"{W}pPr/{W}numPr") is not None
        if numbered:
            blocks.append(f"<h3>{_inline([(t, False, i) for t, _, i in runs])}</h3>")
        elif all(bold for _, bold, _ in runs) and len(text) < 60:
            blocks.append(f"<h2>{html.escape(text)}</h2>")
        else:
            blocks.append(f"<p>{_inline(runs)}</p>")
    page = "\n".join(blocks) + "\n"
    _check_wording(body, page)
    out = ROOT / "frontend" / "content" / "articles"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{slug}.html").write_text(page, encoding="utf-8")
    print(f"{len(blocks)} blocks, {figure} figures -> {out / (slug + '.html')}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    convert(sys.argv[1], sys.argv[2])
