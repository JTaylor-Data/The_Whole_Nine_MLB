"""Every page declares UTF-8, so every text file under frontend/ must be saved as UTF-8."""
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"


def test_frontend_text_files_are_utf8():
    bad = []
    for path in FRONTEND.rglob("*"):
        if path.suffix in (".html", ".js", ".css", ".json"):
            try:
                path.read_bytes().decode("utf-8")
            except UnicodeDecodeError as e:
                bad.append(f"{path.relative_to(FRONTEND)}: {e}")
    assert not bad, bad
