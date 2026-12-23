"""Fail-closed screening of publication payloads for common private artifacts.

This is a technical check, not a substitute for reviewing screenshots, examples,
repository history, and the final public documentation with the publisher.
"""
from pathlib import PurePosixPath
import io
import re

# Build patterns from fragments so the scanner and synthetic tests can themselves
# be included in the public source archive without triggering the detector.
PATTERNS = {
    'private key': re.compile(r'-----BEGIN ' + r'(?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----'),
    'access token': re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,}|AKIA[A-Z0-9]{16})\b'),
    'JWT': re.compile(r'eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}'),
    'private working path': re.compile(r'(?i)(?:[A-Z]:[\\/]+Users[\\/]+[^\s\\/]+|/home/[A-Za-z0-9._-]+/|/mnt[/]data[/])'),
    'credential in URL': re.compile(r'https?://[^\s/:@]+:[^\s/@]+@[^\s/]+'),
}
# Public regression and example UUID literals use a reserved, visibly artificial
# all-zero prefix. Runtime UUID generation remains unaffected.
FIXTURE_UUID = re.compile(r"(?i)\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b")
TEXT = {'.py','.js','.mjs','.cjs','.json','.md','.txt','.sql','.xml','.yaml','.yml','.toml','.html','.css','.svg','.csv','.tsv','.log','.ini','.cfg'}
PRIVATE_NAMES = {'secrets.yaml','secrets.yml','.env','credentials.json','service-account.json','id_rsa','id_ed25519','auth','auth_provider.homeassistant','core.config_entries','core.entity_registry','core.device_registry'}
PRIVATE_SUFFIXES = {'.pem','.key','.p12','.pfx','.bak','.orig','.sqlite','.sqlite3','.db','.db-wal','.db-shm','.sqlite-wal','.sqlite-shm','.sqlite3-wal','.sqlite3-shm'}


def private_path(name):
    path = PurePosixPath(name.replace('\\','/'))
    return (any(part.lower() in PRIVATE_NAMES or part.lower().startswith('.env.') for part in path.parts)
            or path.suffix.lower() in PRIVATE_SUFFIXES)


def _scan_text(name, text):
    path = PurePosixPath(name)
    if (path.name.startswith("test_") or "fixtures" in path.parts or path.suffix.lower() in {".md", ".sql", ".log"}):
        if any(not match.group().startswith("00000000-") for match in FIXTURE_UUID.finditer(text)):
            raise ValueError(f"Non-synthetic UUID literal in public example: {name}")
    for label, pattern in PATTERNS.items():
        if pattern.search(text):
            raise ValueError(f'Privacy screening: {label} in {name}')


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".tif", ".tiff", ".bmp", ".ico"}
# Publication graphics do not require personal metadata, EXIF, XMP, comments,
# embedded thumbnails or textual provenance. The approved assets contain none.
SAFE_IMAGE_INFO = {"dpi", "gamma", "srgb", "transparency", "aspect", "jfif",
                   "jfif_version", "jfif_unit", "jfif_density", "background",
                   "duration", "loop", "interlace", "icc_profile", "chromaticity"}

def scan_image(name, payload):
    """Validate raster data and reject unnecessary metadata (not pixel content)."""
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(io.BytesIO(payload)) as picture:
            for index in range(getattr(picture, "n_frames", 1)):
                picture.seek(index)
                if set(picture.info) - SAFE_IMAGE_INFO or picture.getexif():
                    raise ValueError(f"Unnecessary image metadata in {name}")
                # ICC profiles may be binary but can contain arbitrary textual
                # descriptions. Screen them as well, without echoing metadata.
                for key, value in picture.info.items():
                    if isinstance(value, bytes):
                        _scan_text(name, value.decode("utf-8", errors="replace"))
                    elif isinstance(value, str):
                        _scan_text(name, value)
                picture.load()
        with Image.open(io.BytesIO(payload)) as picture:
            picture.verify()
    except (OSError, SyntaxError, UnidentifiedImageError, Image.DecompressionBombError) as err:
        raise ValueError(f"Uninspectable image: {name}") from err


def scan_payload(name, payload):
    """Reject common credentials and runtime data; do not print their contents."""
    if private_path(name) or payload.startswith(b'SQLite format 3\x00'):
        raise ValueError(f'Private artifact in publication payload: {name}')
    suffix = PurePosixPath(name).suffix.lower()
    if payload.startswith(b'%PDF-') and suffix != '.pdf':
        raise ValueError(f'PDF with unexpected extension: {name}')
    if suffix in IMAGE_SUFFIXES:
        scan_image(name, payload)
    elif suffix in TEXT or (not suffix and b'\x00' not in payload):
        _scan_text(name, payload.decode('utf-8-sig', errors='strict'))
    elif suffix == '.pdf':
        import fitz
        with fitz.open(stream=payload, filetype='pdf') as document:
            if document.needs_pass or document.embfile_count():
                raise ValueError(f'Encrypted PDF or embedded file in publication payload: {name}')
            _scan_text(name, str(document.metadata))
            _scan_text(name, document.get_xml_metadata() or '')
            for page in document:
                _scan_text(name, page.get_text())
                for link in page.get_links():
                    if link.get('uri'):
                        _scan_text(name, link['uri'])
