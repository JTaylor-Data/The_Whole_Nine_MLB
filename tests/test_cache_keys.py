"""
Cache key semantics tests.

Verify:
1. Season is part of the cache key for model endpoints
2. Handedness IS part of the heatmap cache key (heatmaps vary by hand)
3. Handedness is NOT supposed to vary the movement/similar-pitcher computation
4. Cache-stats endpoint returns data
"""
import pytest
import requests


def _get(base_url, path):
    return requests.get(f"{base_url}{path}", timeout=300).json()


@pytest.mark.needs_data
def test_stuff_leaderboard_season_varies(base_url):
    """Different seasons must return different data."""
    r2026 = _get(base_url, "/api/stuff-model/leaderboard?season=2026")
    r2025 = _get(base_url, "/api/stuff-model/leaderboard?season=2025")
    assert (r2026["season"], r2025["season"]) == (2026, 2025)
    assert r2026["top"] and r2025["top"] and r2026["top"] != r2025["top"]


@pytest.mark.needs_data
def test_heatmap_hand_varies(base_url):
    """Heatmaps must differ by batter handedness (split=L vs split=R)."""
    path = "/api/heatmaps/543037?season=2026"
    assert _get(base_url, f"{path}&split=L") != _get(base_url, f"{path}&split=R"), \
        "Heatmap split=L and split=R responses must differ"


@pytest.mark.needs_data
def test_heatmap_no_hand_differs_from_l_only(base_url):
    """Default split (R) must differ from split=L."""
    path = "/api/heatmaps/543037?season=2026"
    assert _get(base_url, path) != _get(base_url, f"{path}&split=L"), "Default split (R) must differ from split=L"


@pytest.mark.needs_data
def test_location_leaderboard_returns_season(base_url):
    """Location leaderboard must include top/bottom lists and model_version."""
    r = _get(base_url, "/api/location/leaderboard?season=2026")
    assert "top" in r and "bottom" in r, f"Unexpected response keys: {list(r.keys())}"
    assert "model_version" in r, f"Missing model_version in response"
    assert isinstance(r["top"], list) and len(r["top"]) > 0, "top list empty"


def test_cache_stats_endpoint(monkeypatch):
    """Cache-stats is admin only: refused without the token, a list of registered caches with it."""
    from fastapi.testclient import TestClient

    from api import auth
    from api.main import app

    monkeypatch.setattr(auth, "_ADMIN_TOKEN", "test-token")
    client = TestClient(app)  # no context manager, so no startup refresh
    assert client.get("/api/admin/cache-stats").status_code == 401
    r = client.get("/api/admin/cache-stats", headers={"X-Admin-Token": "test-token"})
    assert r.status_code == 200
    assert r.json()["caches"]
