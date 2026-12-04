"""Checksums for finished downloads.

Every completed file is hashed (SHA-256 by default). If the pasted batch also
contains checksums – the output of ``sha256sum``/``md5sum`` or lines like
``sha256:<hex>  MyGame.part1.rar`` – the downloaded file is compared against
them and a mismatch turns the download into an error instead of a silent
corrupt file.
"""

from __future__ import annotations

import hashlib
import os
import re

ALGORITHMS = ("md5", "sha1", "sha256", "sha512")
_DIGEST_SIZES = {"md5": 32, "sha1": 40, "sha256": 64, "sha512": 128}
_LABELS = {"md5": "MD5", "sha1": "SHA-1", "sha256": "SHA-256", "sha512": "SHA-512"}
_CHUNK = 1024 * 1024

# "<algo>:<hex>  <filename>" or "<hex>  <filename>" (the *binary* marker of
# sha256sum is accepted as well).
_LINE = re.compile(
    r"^(?:(?P<algo>[A-Za-z0-9]+)\s*[:=]\s*)?"
    r"(?P<digest>[0-9a-fA-F]{32,128})\s+\*?(?P<name>\S.*)$"
)


def label(algo: str) -> str:
    """Display name of an algorithm, e.g. ``SHA-256``."""
    return _LABELS.get((algo or "").lower(), (algo or "").upper())


def _algorithm(digest: str, hint: str | None = None) -> str:
    """Algorithm for a hex digest, by explicit hint or by its length."""
    digest = digest.strip()
    if hint:
        name = hint.strip().lower()
        if name in _DIGEST_SIZES and len(digest) == _DIGEST_SIZES[name]:
            return name
        return ""
    for name, size in _DIGEST_SIZES.items():
        if len(digest) == size:
            return name
    return ""


def parse_line(line: str) -> tuple[str, str, str] | None:
    """``(algorithm, digest, filename)`` for a checksum line, else ``None``."""
    line = (line or "").strip()
    if not line or line.startswith("#"):
        return None
    match = _LINE.match(line)
    if not match:
        return None
    name = match.group("name").strip()
    if not name or "://" in name:
        return None
    digest = match.group("digest").lower()
    algo = _algorithm(digest, match.group("algo"))
    if not algo:
        return None
    return algo, digest, name


def looks_like_hash(line: str) -> bool:
    """True for checksum lines, so they are not mistaken for links."""
    return parse_line(line) is not None


def parse_hashes(text: str) -> dict[str, tuple[str, str]]:
    """Checksums from pasted text: lower-case filename -> (algorithm, digest)."""
    found: dict[str, tuple[str, str]] = {}
    for line in (text or "").splitlines():
        parsed = parse_line(line)
        if parsed is None:
            continue
        algo, digest, name = parsed
        found[name.lower()] = (algo, digest)
    return found


def digest(path: str, algo: str = "sha256", should_stop=None) -> str:
    """Hex digest of a file; empty string when cancelled."""
    hasher = hashlib.new(algo)
    with open(path, "rb") as handle:
        while True:
            if should_stop is not None and should_stop():
                return ""
            chunk = handle.read(_CHUNK)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def check(path: str, expected_size: int = 0,
          expected: tuple[str, str] | None = None,
          should_stop=None) -> tuple[bool, str, str, str]:
    """Verify a finished file.

    Returns ``(ok, algorithm, digest, problem)`` – ``problem`` is empty when the
    file is fine.
    """
    if not os.path.exists(path):
        return False, "", "", "File is missing"
    actual = os.path.getsize(path)
    if expected_size and actual != expected_size:
        return False, "", "", f"Incomplete: {actual} of {expected_size} bytes"

    algo, wanted = expected if expected else ("sha256", "")
    value = digest(path, algo, should_stop=should_stop)
    if not value:
        return False, algo, "", "check cancelled"
    if wanted and value != wanted:
        return False, algo, value, f"{label(algo)} mismatch"
    return True, algo, value, ""
