"""Independently screen the final project/HACS payload, including archives.

Do not print matched private text. Binary pixel content and semantic test-data
provenance require separate review. This scan does not certify Git history.
"""
from pathlib import Path
import argparse
import hashlib
import io
import json
from zipfile import ZipFile, is_zipfile
from runpy import run_path

BUILD = run_path(str(Path(__file__).with_name("build_release.py")))
BUNDLES = {"tests/Regressionstests.zip", "tests/Protokolle.zip", "docs/Dokumentation.zip"}


def audit(payload):
    """Return file counts and digest, not actual text or archive contents."""
    count = nested = 0
    with ZipFile(io.BytesIO(payload)) as archive:
        members = archive.infolist()
        names = [entry.filename for entry in members]
        if not names or len(names) != len(set(names)) or archive.testzip() is not None:
            raise ValueError("Invalid archive")
        for entry in members:
            name = entry.filename
            relative = Path(name)
            if (relative.is_absolute() or ".." in relative.parts or "\\" in name
                    or BUILD["runtime_path"](relative) or entry.flag_bits & 1
                    or (entry.external_attr >> 16) & 0o170000 == 0o120000):
                raise ValueError("Unsafe member in publication archive")
            if entry.is_dir():
                continue
            raw = archive.read(entry)
            if name in BUNDLES:
                BUILD["validate_bundle"](raw)
                with ZipFile(io.BytesIO(raw)) as child:
                    nested += sum(not info.is_dir() for info in child.infolist())
            elif relative.suffix.lower() == ".zip" or is_zipfile(io.BytesIO(raw)):
                raise ValueError("Unexpected nested archive")
            else:
                BUILD["scan_payload"](name, raw)
            count += 1
    return {"sha256": hashlib.sha256(payload).hexdigest(),
            "top_level_files": count, "nested_files": nested,
            "visual_review_required": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, nargs="+")
    args = parser.parse_args()
    for path in args.archive:
        print(json.dumps(audit(path.read_bytes()), sort_keys=True))
