"""
Shared fixtures. Tests that ask for `base_url` use TEST_BASE_URL if it is set; otherwise a server of
their own is started on a free port for the run, and stopped after it.
"""
import os
import socket
import subprocess
import sys
import tempfile
import time

import pytest
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def base_url():
    if "TEST_BASE_URL" in os.environ:
        yield os.environ["TEST_BASE_URL"]
        return
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    log = tempfile.NamedTemporaryFile(prefix="test_server_", suffix=".log", delete=False)
    # SKIP_WARMUP: no scheduler, so the test server never pulls data
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "api.main:app", "--port", str(port)],
        cwd=ROOT, env={**os.environ, "SKIP_WARMUP": "1"}, stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(120):
            if server.poll() is not None:
                break
            try:
                requests.get(f"{url}/api/meta", timeout=30)
                break
            except requests.ConnectionError:
                time.sleep(1)
        if server.poll() is not None:
            pytest.exit(f"test server did not start - see {log.name}", returncode=1)
        yield url
    finally:
        server.terminate()
        server.wait(timeout=30)
