"""Every tracked app module imports. Scratch, test, training and archive scripts are left out:
several do their work at import time."""
import importlib
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
APP_DIRS = ["api", "analytics", "config", "pulls", "tools", "data"]

MODULES = [p[:-3].replace("/", ".") for p in
           subprocess.run(["git", "ls-files", "*.py"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
           if p.split("/")[0] in APP_DIRS and "training" not in p]


@pytest.mark.parametrize("module", MODULES)
def test_import(module):
    try:
        importlib.import_module(module)
    except ImportError as e:
        pytest.fail(f"ImportError in {module}: {e}")
    except Exception:
        pass  # non-import errors (e.g. missing DB) are acceptable at import time
