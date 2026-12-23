"""Bind the supplied manuals to the exact integration sources, not just version."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
NAME = "manual_manifest.json"
MANUALS = ("VerbrauchsMonitor-Bedienungsanleitung-DE.pdf", "VerbrauchsMonitor-User-Manual-EN.pdf")


def fingerprint(root):
    root = Path(root)
    integration = root / "custom_components/verbrauchsmonitor"
    sources = []
    for path in integration.rglob("*"):
        rel = path.relative_to(integration)
        if (path.is_file() and not path.is_symlink() and "data" not in rel.parts
                and not any(part.startswith(".") or part == "__pycache__" for part in rel.parts)
                and path.suffix.lower() not in {".log", ".pyc", ".pyo", ".zip", ".db", ".sqlite", ".sqlite3", ".db-wal", ".db-shm"}):
            sources.append(path)
    sources.extend(root / path for path in ("hacs.json", "scripts/manual_content.py", "scripts/build_manuals.py", *MANUALS))
    return {"schema": 1, "sha256": {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(sources)}}


def write(root):
    root = Path(root)
    (root / "docs" / NAME).write_text(json.dumps(fingerprint(root), indent=2, sort_keys=True) + "\n", encoding="utf-8")


def verify(root):
    root = Path(root)
    path = root / "docs" / NAME
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        with ZipFile(root / "docs/Dokumentation.zip") as archive:
            data = json.loads(archive.read(NAME))
    if data != fingerprint(root):
        raise ValueError("Manual/source fingerprint mismatch. Regenerate DE/EN manuals for this exact source.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    (write if args.write else verify)(ROOT)
