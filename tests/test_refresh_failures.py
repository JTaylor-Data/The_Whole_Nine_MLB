"""A refresh step that could not read its source must say so, not report success."""
import subprocess
import types

import pytest

from analytics import boxscore, score_parquet_cache
from api import main, pull, scheduler
from pulls.daily import pull_statcast


def test_failed_pitch_dates_fail_the_step(monkeypatch):
    monkeypatch.setattr(pull_statcast, "run", lambda *a: {"rows_inserted": 5, "failures": 1})
    monkeypatch.setattr(pull.pull_schedule, "runs", lambda label: label == "checking for new pitch data")
    for name in ("run_due", "reread_days"):
        monkeypatch.setattr(pull.transitions, name, lambda *a: None)
    recorded = []
    monkeypatch.setattr(pull, "_record_pull_finished", lambda: recorded.append(1))
    succeeded, new_pitches, summary = pull._pull_steps(full_warmup=False, season=2026)
    assert (succeeded, new_pitches, recorded) == (False, 0, [])
    assert "Pitch data check failed" in summary


def test_savant_requests_have_a_time_limit(monkeypatch):
    seen = {}
    monkeypatch.setattr(pull_statcast.requests, "get", lambda url, **kw: seen.update(kw) or types.SimpleNamespace(content=b"a\n1\n"))
    pull_statcast._source.requests.get("https://example.test", timeout=None)
    assert seen["timeout"] == pull_statcast.SAVANT_TIMEOUT


@pytest.mark.parametrize("stdout, cleared", [("[stuff v4] 2027: saved x", True), ("", False)])
def test_failed_rescore_is_emailed_and_keeps_what_was_saved(monkeypatch, stdout, cleared):
    monkeypatch.setattr(scheduler.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 1, stdout, "FAILED\ntunneling 2027: boom"))
    emails, warmed = [], []
    monkeypatch.setattr(pull, "email_problem", emails.append)
    monkeypatch.setattr("api.warmup.warm_cache_background", lambda: warmed.append(1))
    monkeypatch.setattr("api.cache.clear_current_season", lambda season: None)
    scheduler._run_rescore(2027)
    assert "boom" in emails[0][0]
    assert bool(warmed) == cleared


def test_scores_written_by_the_app_win_over_the_deployed_ones(monkeypatch, tmp_path):
    monkeypatch.setattr(score_parquet_cache, "LIVE_DIR", tmp_path)
    name = "stuff_plus_v4_2026.parquet"
    assert score_parquet_cache.score_path(name) == score_parquet_cache.SCORES_DIR / name
    (tmp_path / name).touch()
    assert score_parquet_cache.score_path(name) == tmp_path / name


def test_box_score_cache_is_capped(monkeypatch):
    response = types.SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"teams": {}})
    monkeypatch.setattr(boxscore.requests, "get", lambda *a, **k: response)
    monkeypatch.setattr(boxscore, "_boxscore_cache", {})
    for game_id in range(boxscore.MAX_CACHED + 5):
        boxscore.fetch_boxscore(game_id)
    assert len(boxscore._boxscore_cache) == boxscore.MAX_CACHED and 0 not in boxscore._boxscore_cache


def test_a_visitor_cannot_choose_their_rate_limit_key():
    request = types.SimpleNamespace(headers={"x-forwarded-for": "1.2.3.4", "fly-client-ip": "9.9.9.9"}, client=None)
    assert main._client_ip(request) == "9.9.9.9"
