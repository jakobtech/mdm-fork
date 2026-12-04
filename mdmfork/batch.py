"""Batch-Import: viele Links auf einmal und automatischer Ziel-Unterordner.

Der Ordnername wird aus den Dateinamen der Links abgeleitet: Archiv-Teile
(``.part01.rar``, ``.r00``, ``.001``) werden entfernt, danach zählt der
gemeinsame Namensanfang. Beispiel::

    Game.part01.rar, Game.part02.rar, Game.part03.rar  ->  "Game"

Passt nichts zusammen, wird ein Datumsordner erzeugt.
"""

from __future__ import annotations

import os
import re
import time

from . import providers

_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

# Teile-Suffixe von Archiven: part01, part1, r00, z01, 001, (1), [1], cd1.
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
    """Links aus eingefügtem Text: eine Zeile oder mehrere, Duplikate raus."""
    found: list[str] = []
    seen: set[str] = set()
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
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
    """Ordnername für eine Batch von Links."""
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
    """Freien Ordnernamen finden: "Game", "Game (2)", "Game (3)", ..."""
    candidate = sanitize(name) or time.strftime("Downloads %Y-%m-%d")
    path = os.path.join(base_dir, candidate)
    n = 2
    while os.path.isdir(path) and os.listdir(path):
        candidate = f"{sanitize(name)[:110]} ({n})"
        path = os.path.join(base_dir, candidate)
        n += 1
    return candidate


def describe(links: list[str]) -> str:
    """Kurze Zusammenfassung der erkannten Hosts für den Dialog."""
    if not links:
        return "Noch keine Links"
    counts: dict[str, int] = {}
    for link in links:
        counts[providers.host_of(link) or "unbekannt"] = counts.get(providers.host_of(link) or "unbekannt", 0) + 1
    parts = ", ".join(f"{host} ({n}×)" for host, n in sorted(counts.items(), key=lambda kv: -kv[1])[:4])
    return f"{len(links)} Link(s): {parts}"
