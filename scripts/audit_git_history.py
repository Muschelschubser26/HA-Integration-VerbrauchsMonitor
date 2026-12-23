"""Screen every reachable Git revision in a complete local mirror.

Run against a fresh mirror of the public repository, not a shallow checkout.
The report contains object IDs and classifications, never matching secret text,
paths, commit messages or author details. Binary visual review remains manual.
"""
from pathlib import Path, PurePosixPath
import argparse
import io
import json
import subprocess
from zipfile import BadZipFile, is_zipfile
from runpy import run_path

_POLICY = run_path(str(Path(__file__).with_name('release_privacy.py')))
_BUILD = run_path(str(Path(__file__).with_name('build_release.py')))


def audit(repo):
    """Return a conservative, read-only scan of all locally reachable refs."""
    def git(*args):
        return subprocess.run(['git', '--no-replace-objects', '-C', str(repo), *args],
                              check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout

    if git('rev-parse', '--is-shallow-repository').strip() != b'false':
        raise ValueError('History audit requires a non-shallow clone')
    if git('for-each-ref', '--format=%(refname)', 'refs/replace').strip():
        raise ValueError('Replacement refs are not supported')
    refs = git('for-each-ref', '--format=%(objectname) %(objecttype)')
    if not refs.strip():
        raise ValueError('No refs to audit')
    commits = git('rev-list', '--all').splitlines()
    if not commits:
        raise ValueError('No commits to audit')
    findings = []
    seen = set()
    visual = set()
    def flag(oid, reason):
        item = {'object': oid.decode('ascii'), 'reason': reason}
        if item not in findings:
            findings.append(item)

    def metadata(oid, kind):
        try:
            _POLICY['_scan_text']('git metadata', git('cat-file', kind, oid.decode()).decode('utf-8', errors='replace'))
        except ValueError:
            flag(oid, 'sensitive metadata')

    for commit in commits:
        metadata(commit, 'commit')
        for entry in git('ls-tree', '-r', '-z', commit.decode()).split(b'\0'):
            if not entry:
                continue
            header, raw_path = entry.split(b'\t', 1)
            mode, kind, oid = header.split()
            if (oid, raw_path) in seen:
                continue
            seen.add((oid, raw_path))
            name = raw_path.decode('utf-8', errors='surrogateescape')
            try:
                _POLICY['_scan_text']('git path', name)
                if _BUILD['runtime_path'](Path(name)):
                    raise ValueError('Private runtime path')
                if kind != b'blob' or mode == b'120000':
                    flag(oid, 'external content or symbolic link requires review')
                    continue
                raw = git('cat-file', 'blob', oid.decode())
                if is_zipfile(io.BytesIO(raw)):
                    _BUILD['validate_bundle'](raw)
                    visual.add(oid)  # Archive members may include visual assets.
                else:
                    _POLICY['scan_payload'](name, raw)
                    suffix = PurePosixPath(name).suffix.lower()
                    if suffix not in _POLICY['TEXT'] and suffix != '.pdf':
                        # Unknown binaries and images are not certified by text screening.
                        if b'\x00' not in raw:
                            _POLICY['_scan_text']('untyped text', raw.decode('utf-8', errors='replace'))
                        else:
                            visual.add(oid)
                    if suffix == '.pdf':
                        visual.add(oid)
                if raw.startswith(b'version https://git-lfs.github.com/spec/v1'):
                    flag(oid, 'external LFS object requires review')
            except (ValueError, UnicodeError, OSError, RuntimeError, BadZipFile, NotImplementedError):
                flag(oid, 'private artifact or uninspectable content')
    # Annotated tag messages and direct blob/tree refs are not commit metadata.
    tags = set()
    for line in refs.splitlines():
        oid, kind = line.split()
        while kind == b'tag' and oid not in tags:
            tags.add(oid)
            metadata(oid, 'tag')
            obj = git('cat-file', 'tag', oid.decode()).splitlines()
            oid = obj[0].split()[1]
            kind = obj[1].split()[1]
        if kind not in (b'commit', b'tag'):
            flag(oid, 'non-commit ref requires review')
    return {'commits': len(commits), 'file_revisions': len(seen), 'tags': len(tags),
            'findings': findings, 'binary_review_objects': len(visual),
            'manual_review_required': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('repository', type=Path)
    args = parser.parse_args()
    try:
        result = audit(args.repository)
    except (ValueError, subprocess.CalledProcessError, OSError):
        parser.exit(2, 'History audit incomplete: Git repository unavailable or invalid.\n')
    print(json.dumps(result, indent=2))
    return int(bool(result['findings']))


if __name__ == '__main__':
    raise SystemExit(main())
