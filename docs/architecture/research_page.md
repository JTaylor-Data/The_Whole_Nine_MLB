# Articles page (research.html)

Student articles and analyses, shown as cards that open in a reading window. Static files only: no API route,
no database, no scheduled job, nothing running on the server. About 120 KB loads with the page (the banner
image is most of it); an article's charts load only when its reading window is opened.

## Adding an article
1. In Google Docs: File > Download > Microsoft Word.
2. `py tools/maintenance/docx_to_article.py article.docx <slug>` writes `frontend/content/articles/<slug>.html`
   and the charts to `frontend/img/research/<slug>/`. It stops with an error unless the page holds exactly the
   document's own words, in order (the title is shown separately, and the automatic list numbers are not text).
3. Add a banner image `frontend/img/research/<slug>/preview.jpg` and an entry to
   `frontend/content/articles/index.json` (title, author, date, preview).
4. `pytest tests/test_research.py` checks every file the entry names exists.

Editing an article: change the Google Doc and run step 2 again.

## Unplugging
Delete these and nothing else changes (`tests/test_research.py` fails if anything else depends on the page):
- the `research.html` line in `NAV_LINKS` in `frontend/js/nav.js`
- `frontend/research.html`, `frontend/css/research.css`, `frontend/js/research.js`
- `frontend/content/articles/`, `frontend/img/research/`
- optionally `tools/maintenance/docx_to_article.py` and `tests/test_research.py`

"/" opens the homepage, and this page if the homepage is unplugged (`landing()` in `api/main.py`). It checks
that each file exists, so no edit is needed. The homepage's "Latest article" card disappears by itself too.

The page's card text and article text come from those files only; the page shows them with `textContent` and
a detached parsed copy, never by pasting strings into the page's markup.
