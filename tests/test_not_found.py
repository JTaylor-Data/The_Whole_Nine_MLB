"""Page addresses that don't exist, and the files search engines ask for."""
import re

from fastapi.testclient import TestClient

from api.main import app, frontend_dir

client = TestClient(app)  # no context manager, so no startup refresh


def test_a_missing_page_gets_the_site_404_and_api_addresses_keep_json():
    page = client.get("/no/such/page")
    assert page.status_code == 404 and 'id="nav"' in page.text
    api = client.get("/api/no-such-thing")
    assert api.status_code == 404 and api.json() == {"detail": "Not Found"}


def test_every_address_in_the_sitemap_exists():
    assert client.get("/robots.txt").status_code == 200
    pages = re.findall(r"<loc>https://thewholenine\.fly\.dev/(.*?)</loc>", client.get("/sitemap.xml").text)
    assert pages and all((frontend_dir / page).is_file() for page in pages)
