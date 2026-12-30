"""
tools/maintenance/check_archive_hygiene.py

Lists tracked files that nothing else mentions: candidates for removal or for the Archive.

    python tools/maintenance/check_archive_hygiene.py

A file counts as used when any other tracked source file or guide mentions its name. Some names are built in code, so
these also count: a Python file's module name, a model file's name up to the last "_", and the folder of a file named
by a number (the ballpark photos). The list holds candidates only: look at each one before moving it.
"""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECKED = ("api/", "analytics/", "config/", "data/", "models/", "pulls/", "tools/", "frontend/js/", "frontend/css/",
           "frontend/img/", "docs/architecture/")
TEXT = {".py", ".js", ".css", ".html", ".json", ".md", ".sh", ".toml"}


def main():
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
    files = [f for f in tracked if f and not {"archive", "audits"} & set(f.lower().split("/")) and (ROOT / f).exists()]
    text = {f: (ROOT / f).read_text(encoding="utf-8", errors="replace") for f in files if Path(f).suffix in TEXT}

    unused = []
    for f in files:
        path = Path(f)
        if not f.startswith(CHECKED) or path.name in ("__init__.py", "README.md"):
            continue
        names = [path.name]
        if path.suffix == ".py":
            names.append(path.stem)
        elif f.startswith("models/"):  # built in code, e.g. f"tunneling_v1_pitchers_{season}.json"
            names.append(path.stem.rsplit("_", 1)[0] + "_")
        elif path.stem.isdigit():
            names.append(path.parent.name + "/")
        if not any(name in body for name in names for other, body in text.items() if other != f):
            unused.append(f)

    print(f"{len(unused)} file(s) nothing mentions:" if unused else "Every file is mentioned somewhere.")
    for f in unused:
        print(f"  {f}")


if __name__ == "__main__":
    main()
