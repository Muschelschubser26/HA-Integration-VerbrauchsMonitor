"""Build reproducible project and HACS ZIPs from the same release metadata."""
import argparse
import json
import io
from pathlib import Path
import re
import tomllib
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo, is_zipfile
from runpy import run_path

_privacy = run_path(str(Path(__file__).with_name("release_privacy.py")))
private_path, scan_payload = _privacy["private_path"], _privacy["scan_payload"]

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "custom_components" / "verbrauchsmonitor"
PROJECT_FILES = (".gitignore", "CHANGELOG.md", "LICENSE", "README.md", "RELEASE_NOTES.md", "hacs.json", "pyproject.toml")
MANUAL_FILES = ("VerbrauchsMonitor-Bedienungsanleitung-DE.pdf", "VerbrauchsMonitor-User-Manual-EN.pdf")
PROJECT_DIRS = (".github", "assets", "brands", "custom_components", "docs", "scripts", "tests")


# Shared exclusion rule for loose sources and already packed input bundles.
RUNTIME_PARTS = {"__pycache__", "node_modules", "secrets.yaml", "__pypackages__", "venv", "build", "dist", ".storage", ".pytest_cache", ".ruff_cache", ".venv", ".env", "cache", ".cache", ".mypy_cache", ".hypothesis", ".tox", ".nox"}
RUNTIME_SUFFIXES = {".pyc", ".pyo", ".db", ".sqlite", ".sqlite3", ".db-wal", ".db-shm", ".sqlite-wal", ".sqlite-shm", ".sqlite3-wal", ".sqlite3-shm"}


def runtime_path(relative):
    """Reject runtime and secret files, independent of file contents."""
    return (relative.parts[:1] == ("data",) or relative.parts[:3] == ("custom_components", "verbrauchsmonitor", "data")) or private_path(relative.as_posix()) or relative.suffix.lower() in RUNTIME_SUFFIXES or any(part.lower() in RUNTIME_PARTS for part in relative.parts)


def source_files(directory):
    """Include source and reference assets, excluding runtime outputs."""
    for path in directory.rglob("*"):
        relative = path.relative_to(directory)
        if (
            path.is_file() and not path.is_symlink()
            and not runtime_path(relative)
            and path.suffix.lower() not in {".zip", ".log"}
            and not any(part.startswith(".") for part in relative.parts)
        ):
            yield path


def validate_bundle(payload):
    """Check pre-packed source/protocol bundles as well as newly packed files."""
    with ZipFile(io.BytesIO(payload)) as archive:
        names = archive.namelist()
        if not names or len(set(names)) != len(names) or any(m.flag_bits & 1 for m in archive.infolist()):
            raise ValueError("Duplicate, encrypted or empty source or protocol archive")
        if archive.testzip() is not None:
            raise ValueError("Invalid source or protocol archive")
        for member in archive.infolist():
            name = member.filename
            relative = Path(name)
            if (relative.is_absolute() or ".." in relative.parts or "\\" in name
                    or runtime_path(relative) or relative.suffix.lower() == ".zip"
                    or (member.external_attr >> 16) & 0o170000 == 0o120000):
                raise ValueError(f"Forbidden archive member: {name}")
            if not member.is_dir():
                raw = archive.read(member)
                if is_zipfile(io.BytesIO(raw)):
                    raise ValueError(f"Nested archive in publication payload: {name}")
                scan_payload(name, raw)


def write_zip(target, files, base, *, extra=None):
    """Write sorted members with fixed timestamps and file permissions."""
    with ZipFile(target, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(files):
            member = ZipInfo(path.relative_to(base).as_posix(), date_time=(2020, 1, 1, 0, 0, 0))
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            member.compress_type = ZIP_DEFLATED
            payload = path.read_bytes()
            scan_payload(member.filename, payload)
            archive.writestr(member, payload, compresslevel=9)
        for name, payload in sorted((extra or {}).items()):
            scan_payload(name, payload)
            member = ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            member.compress_type = ZIP_DEFLATED
            archive.writestr(member, payload, compresslevel=9)


def test_archives():
    """Bundle complete runnable tests and audit reports separately from code."""
    tests = ROOT / "tests"
    sources = list(source_files(tests))
    if sources:
        buffer = io.BytesIO()
        write_zip(buffer, sources, tests)
        regression = buffer.getvalue()
    else:
        regression = (tests / "Regressionstests.zip").read_bytes()
    # The release worker may provide the current real QA report. Do not invent
    # results when build_archives is called within an unfinished test run.
    existing = tests / "Protokolle.zip"
    if existing.is_file():
        protocols = existing.read_bytes()
    else:
        buffer = io.BytesIO()
        reports = list((ROOT / "docs/archive").glob("*"))
        reports = [r for r in reports if r.is_file()]
        write_zip(buffer, reports, ROOT / "docs/archive", extra={"Pruefstatus.txt": b"Build during validation; no current completed QA report supplied.\n"})
        protocols = buffer.getvalue()
    for payload in (regression, protocols):
        validate_bundle(payload)
    return {"tests/Regressionstests.zip": regression, "tests/Protokolle.zip": protocols}


def documentation_archive():
    """Keep every documentation file inside the single project docs ZIP."""
    docs = ROOT / "docs"
    sources = list(source_files(docs))
    if sources:
        previous = docs / "Dokumentation.zip"
        if previous.is_file():
            with ZipFile(previous) as archive:
                existing = {member.filename for member in archive.infolist() if not member.is_dir() and not private_path(member.filename)}
            if not existing.issubset({path.relative_to(docs).as_posix() for path in sources}):
                raise ValueError("Documentation is only partially unpacked; restore the complete archive first")
        buffer = io.BytesIO()
        write_zip(buffer, sources, docs)
        payload = buffer.getvalue()
    else:
        payload = (docs / "Dokumentation.zip").read_bytes()
    validate_bundle(payload)
    return {"docs/Dokumentation.zip": payload}


def validate_release_notes(path, version, stage, revision):
    """Reject absent, empty, stale or structurally incomplete release notes."""
    if not path.is_file():
        raise ValueError("Missing RELEASE_NOTES.md")
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != f"# VerbrauchsMonitor {version} – {stage}":
        raise ValueError("Release notes version or stage mismatch")
    if f"Stand: {revision}" not in {line.strip() for line in lines}:
        raise ValueError("Release notes revision mismatch")
    if not any(line.startswith("Vergleichsbasis: ") and line.removeprefix("Vergleichsbasis: ").strip() for line in lines):
        raise ValueError("Missing release notes comparison base")
    # Public release notes describe shipped changes, not QA or future plans.
    for line in lines:
        heading = re.match(r"^#{1,6}\s+(.+)", line.strip())
        if heading and re.match(r"(?:qualitätssicherung|tests?\b|prüf(?:status|berichte|ergebnisse)|ausblick|roadmap|geplante\s+(?:änderungen|funktionen))", heading[1], re.IGNORECASE):
            raise ValueError("Internal QA or future plans in public release notes")
    if not any(line.startswith("- ") and line[2:].strip() for line in lines) or "## Update-Hinweise" not in lines:
        raise ValueError("Incomplete release notes")


def validate_manuals(root, version, stage, revision):
    """Require both current, linked, readable manuals before any archive build."""
    import fitz
    run_path(str(Path(__file__).with_name("manual_fingerprint.py")))["verify"](root)
    expected = f"{version} | {stage} | {revision}"
    result = {}
    for name in MANUAL_FILES:
        payload = (root / name).read_bytes()
        with fitz.open(stream=payload, filetype="pdf") as pdf:
            if expected not in pdf.metadata.get("subject", "") or expected not in pdf[0].get_text():
                raise ValueError(f"Stale manual: {name}")
            if len(pdf) < 4 or len(pdf.get_toc()) < 4:
                raise ValueError(f"Incomplete manual: {name}")
            contents = pdf[2].get_links()
            if not contents or {link.get("page") for link in contents} != set(range(3, len(pdf))):
                raise ValueError(f"Invalid manual contents links: {name}")
            for i, page in enumerate(pdf):
                if not page.get_text().strip():
                    raise ValueError(f"Empty manual page: {name}/{i + 1}")
                if i not in (0, 2) and not any(link.get("page") == 2 for link in page.get_links()):
                    raise ValueError(f"Missing manual return link: {name}/{i + 1}")
        result[name] = payload
    return result


def build_archives(output, tag=None):
    """Validate metadata and create both archive layouts for this revision."""
    manifest = json.loads((INTEGRATION / "manifest.json").read_text(encoding="utf-8"))
    hacs = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
    constants = dict(re.findall(
        r'^([A-Z_]+): Final = "([^"]+)"$',
        (INTEGRATION / "const.py").read_text(encoding="utf-8"),
        re.MULTILINE,
    ))
    version = manifest["version"]
    project_metadata = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    stage = constants["RELEASE_STAGE"]
    revision = constants["RELEASE_REVISION"]
    if (
        stage not in {"Beta", "Prod"}
        or version != constants["RELEASE_VERSION"]
        or version != project_metadata["project"]["version"]
        or constants["INTEGRATION_VERSION"] != f"{version}-{revision.lower()}"
        or not re.fullmatch(rf"\d+\.\d+\.\d+-{stage.lower()}\.[1-9]\d*" if stage in {"Beta"} else r"\d+\.\d+\.\d+", version)
        or not re.fullmatch(r"R\d{4}", revision)
        or (tag is not None and tag != version)
    ):
        raise ValueError(f"Inconsistent release metadata or tag: {version}, {stage}, {revision}, {tag}")
    validate_release_notes(ROOT / "RELEASE_NOTES.md", version, stage, revision)
    manuals = validate_manuals(ROOT, version, stage, revision)
    filename = hacs["filename"]
    if hacs.get("persistent_directory") != "data" or not hacs.get("zip_release") or filename != f"HA-Integration-VerbrauchsMonitor-{stage}.zip" or not hacs.get("hide_default_branch") or hacs.get("name") != "VerbrauchsMonitor":
        raise ValueError("Invalid HACS ZIP filename")

    output.mkdir(parents=True, exist_ok=True)
    project_zip = output / f"Integration-VerbrauchsMonitor-{version.split('-')[0]}-{stage}-{revision}.zip"
    hacs_zip = output / filename
    if project_zip == hacs_zip:
        raise ValueError("Project and HACS ZIP filenames must differ")
    project = [ROOT / name for name in PROJECT_FILES]
    for name in PROJECT_DIRS:
        if name not in {"tests", "docs"}:
            project.extend(source_files(ROOT / name))
    write_zip(project_zip, project, ROOT, extra={**test_archives(), **documentation_archive(), **manuals})
    write_zip(hacs_zip, source_files(INTEGRATION), INTEGRATION, extra=manuals)
    return project_zip, hacs_zip



if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--tag", help="Require an exact match with the manifest version")
    arguments = parser.parse_args()
    for artifact in build_archives(arguments.out, arguments.tag):
        print(artifact)
