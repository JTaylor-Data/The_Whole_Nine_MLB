"""Recent starts are remembered per list of pitchers, and a failed request is not remembered."""
import pytest
import requests

from api.routers import probable_pitchers as pp


class _Reply:
    def __init__(self, ids):
        self.ids = ids

    def raise_for_status(self):
        pass

    def json(self):
        game = {"gamesStarted": 1, "outs": 18, "earnedRuns": 2, "strikeOuts": 7, "baseOnBalls": 1, "homeRuns": 0}
        return {"people": [{"id": i, "stats": [{"splits": [{"stat": game}]}]} for i in self.ids]}


@pytest.fixture(autouse=True)
def _fresh():
    pp._recent_starts.clear()
    yield
    pp._recent_starts.clear()


def test_each_day_gets_its_own_pitchers(monkeypatch):
    monkeypatch.setattr(pp.requests, "get",
                        lambda url, params, timeout: _Reply([int(i) for i in params["personIds"].split(",")]))
    assert set(pp._recent_starts((1, 2), 2026)) == {1, 2}
    assert set(pp._recent_starts((3, 4), 2026)) == {3, 4}


def test_a_failure_is_tried_again(monkeypatch):
    def fail(*args, **kwargs):
        raise requests.ConnectionError

    monkeypatch.setattr(pp.requests, "get", fail)
    with pytest.raises(requests.RequestException):
        pp._recent_starts((5,), 2026)
    monkeypatch.setattr(pp.requests, "get", lambda *a, **k: _Reply([5]))
    assert pp._recent_starts((5,), 2026)[5]["k"] == 7
