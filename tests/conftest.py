"""
Pytest configuration and fixtures for MLB Dashboard audit tests.
Run with: pytest
A server on port 8010 is started for the run, and stopped after it, unless one is already there.
"""
import os
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

import pytest
import requests

BASE_URL = os.environ.get("TEST_BASE_URL", "http://localhost:8010")


@pytest.fixture(scope="session")
def base_url():
    return BASE_URL


@pytest.fixture(scope="session")
def client():
    session = requests.Session()
    session.timeout = 30
    return session


def _server_up():
    try:
        requests.get(f"{BASE_URL}/api/meta", timeout=30)
        return True
    except requests.ConnectionError:
        return False


def pytest_sessionstart(session):
    if "TEST_BASE_URL" in os.environ or _server_up():
        return
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    log = tempfile.NamedTemporaryFile(prefix="test_server_", suffix=".log", delete=False)
    # SKIP_WARMUP: no scheduler, so the test server never pulls data
    session.config._server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "api.main:app", "--port", str(urlsplit(BASE_URL).port)],
        cwd=root, env={**os.environ, "SKIP_WARMUP": "1"}, stdout=log, stderr=subprocess.STDOUT)
    for _ in range(120):
        if session.config._server.poll() is not None:
            break
        if _server_up():
            return
        time.sleep(1)
    pytest.exit(f"test server did not start - see {log.name}", returncode=1)


def pytest_sessionfinish(session):
    server = getattr(session.config, "_server", None)
    if server:
        server.terminate()
        server.wait(timeout=30)
