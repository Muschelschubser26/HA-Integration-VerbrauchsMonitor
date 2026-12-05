"""Explicit, read-only GitHub release-asset statistics; not part of HA runtime.

Save the snapshot before deleting assets. The immutable asset ID prevents
counting the same asset twice; deleted assets remain in the snapshot.
"""
import argparse
import json
import os
from pathlib import Path
import re
from xml.sax.saxutils import escape
from urllib.request import Request, urlopen

NAMES = {f'HA-Integration-VerbrauchsMonitor-{stage}.zip': stage for stage in ('Beta', 'Prod')}


def merge_assets(previous, assets):
    """Merge counts by immutable ID, preserving the last count of removed assets."""
    result = dict(previous)
    for asset in assets:
        stage = NAMES.get(asset.get('name'))
        if not stage:
            continue
        key = str(asset['id'])
        count = int(asset['download_count'])
        old = result.get(key, {})
        if old and old['stage'] != stage:
            raise ValueError(f'Asset {key} changed release channel')
        result[key] = {'stage': stage, 'downloads': max(count, old.get('downloads', 0))}
    return result


def totals(snapshot):
    """Return channel download counts, not installation counts."""
    result = {stage: sum(item['downloads'] for item in snapshot.values() if item['stage'] == stage) for stage in ('Beta', 'Prod')}
    return {**result, 'Total': sum(result.values())}


def pages(url, headers):
    """Read all GitHub API pages; raise on errors rather than save partial data."""
    for page in range(1, 10001):
        with urlopen(Request(f'{url}?per_page=100&page={page}', headers=headers), timeout=30) as response:
            items = json.load(response)
        if not isinstance(items, list):
            raise ValueError('Unexpected GitHub API response')
        yield from items
        if len(items) < 100:
            return
    raise RuntimeError('Page limit exceeded')


def write_badges(directory, counts):
    """Publish only aggregate counts, using standalone SVGs without third parties."""
    directory.mkdir(parents=True, exist_ok=True)
    for key, label in (("Beta", "Beta-Downloads"), ("Prod", "Prod-Downloads"), ("Total", "Gesamtdownloads")):
        count = str(counts[key])
        left = len(label) * 7 + 16
        right = max(34, len(count) * 8 + 16)
        width = left + right
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="20" role="img" aria-label="{escape(label)}: {count}">'
            f'<title>{escape(label)}: {count}</title><rect width="{width}" height="20" rx="3" fill="#555"/>'
            f'<rect x="{left}" width="{right}" height="20" rx="3" fill="#2678a2"/>'
            f'<g fill="#fff" text-anchor="middle" font-family="Verdana, sans-serif" font-size="11">'
            f'<text x="{left / 2}" y="14">{escape(label)}</text><text x="{left + right / 2}" y="14">{count}</text></g></svg>\n'
        )
        (directory / f"{key.lower()}.svg").write_text(svg, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('repository', help='OWNER/REPOSITORY')
    parser.add_argument('snapshot', type=Path, help='Explicitly requested release statistics snapshot')
    parser.add_argument("--badges-dir", type=Path, help="Write aggregate SVG badges")
    args = parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', args.repository):
        parser.error('Invalid repository')
    headers = {'Accept': 'application/vnd.github+json', 'User-Agent': 'VerbrauchsMonitor-release-tools'}
    if token := os.environ.get('GITHUB_TOKEN'):
        headers['Authorization'] = f'Bearer {token}'
    base = f'https://api.github.com/repos/{args.repository}/releases'
    old = json.loads(args.snapshot.read_text()) if args.snapshot.exists() else {'repository': args.repository, 'assets': {}}
    if old['repository'] != args.repository:
        raise ValueError('Snapshot belongs to another repository')
    assets = (asset for release in pages(base, headers) if not release.get('draft') for asset in pages(f'{base}/{int(release["id"])}/assets', headers))
    merged = merge_assets(old['assets'], assets)
    args.snapshot.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.snapshot.with_suffix(args.snapshot.suffix + '.tmp')
    temporary.write_text(json.dumps({'repository': args.repository, 'assets': merged}, indent=2) + '\n')
    temporary.replace(args.snapshot)
    counts = totals(merged)
    if args.badges_dir is not None:
        write_badges(args.badges_dir, counts)
    print(json.dumps(counts, indent=2))


if __name__ == '__main__':
    main()
