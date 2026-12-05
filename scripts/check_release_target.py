"""Fail closed if a published/draft release already exists for a new tag."""
import os
import re
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen


def assert_new_release(repository, tag, token):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository):
        raise ValueError('Invalid repository')
    if not token:
        raise ValueError('Missing GitHub API token')
    url = f'https://api.github.com/repos/{repository}/releases/tags/{quote(tag, safe="")}'
    request = Request(url, headers={'Accept':'application/vnd.github+json','Authorization':f'Bearer {token}','User-Agent':'VerbrauchsMonitor-release-tools'})
    try:
        with urlopen(request, timeout=30):
            raise RuntimeError('Release already exists; choose a new version/tag instead of replacing its assets')
    except HTTPError as exc:
        if exc.code != 404:
            raise


if __name__ == '__main__':
    assert_new_release(os.environ['GITHUB_REPOSITORY'], os.environ['GITHUB_REF_NAME'], os.environ['GITHUB_TOKEN'])
