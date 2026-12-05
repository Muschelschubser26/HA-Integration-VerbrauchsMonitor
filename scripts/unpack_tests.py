"""Restore bundled tests and documentation in a development copy, never in HA runtime."""
from pathlib import Path
from zipfile import ZipFile


def _unpack(root, name):
    """Safely expand a single archive without overwriting edited source files."""
    source = root / name
    if not source.exists():
        return  # ordinary development checkout
    with ZipFile(source) as archive:
        if archive.testzip() is not None:
            raise ValueError("Corrupt source archive")
        for member in archive.infolist():
            target = (root / member.filename).resolve()
            if not target.is_relative_to(root.resolve()) or target == root.resolve():
                raise ValueError("Unsafe source archive member")
            if member.is_dir():
                continue
            payload = archive.read(member)
            if target.exists() and target.read_bytes() != payload:
                raise ValueError(f"Refusing to overwrite modified source: {target}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)


def unpack():
    root = Path(__file__).resolve().parents[1]
    _unpack(root / "tests", "Regressionstests.zip")
    _unpack(root / "docs", "Dokumentation.zip")


if __name__ == "__main__":
    unpack()
