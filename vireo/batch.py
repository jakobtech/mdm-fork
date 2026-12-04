"""Batch import: many links at once and an automatic target subfolder.

The folder name is derived from the file names of the links: archive parts
(``.part01.rar``, ``.r00``, ``.001``) are stripped and then the common name
prefix is used. Example::

    Game.part01.rar, Game.part02.rar, Game.part03.rar  ->  "Game"

If nothing matches, a dated folder is created.
"""

from __future__ import annotations

import os
import re
import time

from . import integrity, providers

_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

# Archive part suffixes: part01, part1, r00, z01, 001, (1), [1], cd1.
_PART_SUFFIXES = (
    re.compile(r"(?i)[._\- ]part[._\- ]?\d{1,3}$"),
    re.compile(r"(?i)[._\- ]r\d{2,3}$"),
    re.compile(r"(?i)[._\- ]z\d{2,3}$"),
    re.compile(r"[._\- ]\d{3}$"),
    re.compile(r"[._\- ]cd\d$"),
    re.compile(r"[._\- ]\(\d{1,2}\)$"),
    re.compile(r"[._\- ]\[\d{1,2}\]$"),
)


def parse_links(text: str) -> list[str]:
    """Links from pasted text: one or more lines, duplicates removed."""
    found: list[str] = []
    seen: set[str] = set()
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if integrity.looks_like_hash(line):
            continue  # checksum line, belongs to the batch but is no link
        for token in re.split(r"[\s,;\"']+", line):
            token = token.strip().strip("<>")
            if not token or token.startswith("#"):
                continue
            if not re.match(r"^[a-zA-Z][\w+.-]*://", token):
                token = "https://" + token.lstrip("/")
            if token in seen:
                continue
            seen.add(token)
            found.append(token)
    return found


def sanitize(name: str) -> str:
    name = _INVALID.sub("_", (name or "").strip())
    return name.strip(" ._-")


def _stem(filename: str) -> str:
    stem = os.path.splitext(filename)[0]
    for _ in range(2):
        for pattern in _PART_SUFFIXES:
            new = pattern.sub("", stem)
            if new != stem:
                stem = new
                break
    return stem.strip(" ._-")


def _common_prefix(names: list[str]) -> str:
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    prefix = os.path.commonprefix(names)
    cut = max((prefix.rfind(ch) for ch in " ._-(["), default=-1)
    if cut > 0:
        prefix = prefix[:cut]
    return prefix.strip(" ._-")


def group_name_for(links: list[str]) -> str:
    """Folder name for a batch of links."""
    names = [providers.filename_from_link(u) for u in links]
    stems = [_stem(n) for n in names]
    stems = [s for s in stems if s]
    if not stems:
        return time.strftime("Downloads %Y-%m-%d")
    if len(set(stems)) == 1:
        candidate = stems[0]
    else:
        candidate = _common_prefix(stems)
    candidate = sanitize(candidate)
    if len(candidate) < 3:
        candidate = time.strftime("Downloads %Y-%m-%d")
    return candidate[:120]


def unique_folder(base_dir: str, name: str) -> str:
    """Find a free folder name: "Game", "Game (2)", "Game (3)", ..."""
    candidate = sanitize(name) or time.strftime("Downloads %Y-%m-%d")
    path = os.path.join(base_dir, candidate)
    n = 2
    while os.path.isdir(path) and os.listdir(path):
        candidate = f"{sanitize(name)[:110]} ({n})"
        path = os.path.join(base_dir, candidate)
        n += 1
    return candidate


def plural_links(count: int) -> str:
    """\"1 link\" for a single link, \"12 links\" for a batch."""
    return f"{count} link" if count == 1 else f"{count} links"


def plural_checksums(count: int) -> str:
    """\"1 checksum\" / \"12 checksums\"."""
    return f"{count} checksum" if count == 1 else f"{count} checksums"


def describe(links: list[str]) -> str:
    """Short summary of the detected hosts for the dialog."""
    if not links:
        return "No links yet"
    counts: dict[str, int] = {}
    for link in links:
        counts[providers.host_of(link) or "unknown"] = counts.get(providers.host_of(link) or "unknown", 0) + 1
    parts = ", ".join(f"{host} ({n}×)" for host, n in sorted(counts.items(), key=lambda kv: -kv[1])[:4])
    return f"{plural_links(len(links))}: {parts}"
