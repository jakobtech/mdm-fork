"""Find archive volumes and unpack them with WinRAR, unrar or 7-Zip.

A game release usually arrives as a multi-part set – ``Game.part01.rar``,
``Game.part02.rar``, … or the older ``Game.rar`` + ``Game.r00``. Only the first
volume is handed to the extractor; it reads the other volumes from the same
folder. Windows uses WinRAR's own ``Rar.exe`` / ``UnRAR.exe``, on Linux the
same job is done by ``unrar`` or ``7z`` (they are not bundled with the app).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field

_PART = re.compile(r"(?i)^(.+)\.part(\d{1,3})\.rar$")
_RAR = re.compile(r"(?i)^(.+)\.rar$")
_NUMBERED = re.compile(r"(?i)^(.+)\.(\d{3})$")
_OLD_VOLUME = re.compile(r"(?i)^(.+)\.r(\d{2,3})$")


def _natural(name: str) -> list:
    """Sort key that orders ``part2`` before ``part10``."""
    return [int(part) if part.isdigit() else part.lower()
            for part in re.split(r"(\d+)", name)]


@dataclass
class Archive:
    name: str
    first: str
    volumes: list[str] = field(default_factory=list)

    @property
    def size(self) -> int:
        total = 0
        for path in self.volumes or [self.first]:
            try:
                total += os.path.getsize(path)
            except OSError:
                pass
        return total

    @property
    def parts(self) -> int:
        return len(self.volumes) or 1


@dataclass
class Tool:
    name: str
    path: str
    kind: str  # "rar" | "7z" | "unar"


# -- What is in the folder --------------------------------------------------
def find_volumes(folder: str) -> list[Archive]:
    """Every archive set in ``folder``, each with its first volume first."""
    try:
        names = [name for name in os.listdir(folder) if not name.startswith(".")]
    except OSError:
        return []
    names.sort(key=_natural)
    found: list[Archive] = []
    claimed: set[str] = set()

    for name in names:
        if name.lower() in claimed:
            continue
        match = _PART.match(name)
        if match:
            base = match.group(1)
            volumes = [n for n in names
                       if (m := _PART.match(n)) and m.group(1).lower() == base.lower()]
            volumes.sort(key=lambda n: int(_PART.match(n).group(2)))
            if volumes:
                found.append(Archive(base, os.path.join(folder, volumes[0]),
                                     [os.path.join(folder, n) for n in volumes]))
                claimed.update(n.lower() for n in volumes)
            continue
        match = _NUMBERED.match(name)
        if match and match.group(2) == "001":
            base = match.group(1)
            volumes = [n for n in names
                       if (m := _NUMBERED.match(n)) and m.group(1).lower() == base.lower()]
            volumes.sort(key=lambda n: int(_NUMBERED.match(n).group(2)))
            found.append(Archive(base, os.path.join(folder, volumes[0]),
                                 [os.path.join(folder, n) for n in volumes]))
            claimed.update(n.lower() for n in volumes)
            continue
        match = _RAR.match(name)
        if match:
            base = match.group(1)
            others = [n for n in names
                      if (m := _OLD_VOLUME.match(n)) and m.group(1).lower() == base.lower()]
            volumes = [name] + others
            volumes.sort(key=lambda n: 0 if n.lower().endswith(".rar")
                         else int(_OLD_VOLUME.match(n).group(2)))
            found.append(Archive(base, os.path.join(folder, name),
                                 [os.path.join(folder, n) for n in volumes]))
            claimed.update(n.lower() for n in volumes)
    return found


# -- Which extractor is on this machine -------------------------------------
def _windows_candidates():
    for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if root:
            yield os.path.join(root, "WinRAR", "Rar.exe"), "rar", "WinRAR"
            yield os.path.join(root, "WinRAR", "UnRAR.exe"), "rar", "WinRAR"
            yield os.path.join(root, "7-Zip", "7z.exe"), "7z", "7-Zip"
    yield "rar", "rar", "WinRAR"
    yield "unrar", "rar", "UnRAR"
    yield "7z", "7z", "7-Zip"


_LINUX_CANDIDATES = (
    ("unrar", "rar", "UnRAR"),
    ("rar", "rar", "RAR"),
    ("7z", "7z", "7-Zip"),
    ("7zz", "7z", "7-Zip"),
    ("unar", "unar", "unar"),
)


def find_tool() -> Tool | None:
    """The extractor to use, or ``None`` when none is installed."""
    candidates = _windows_candidates() if sys.platform == "win32" else _LINUX_CANDIDATES
    for candidate in candidates:
        if len(candidate) == 2 and not os.path.isabs(candidate[0]):
            path = shutil.which(candidate[0])
            if path:
                return Tool(candidate[2], path, candidate[1])
            continue
        path, kind, name = candidate
        if os.path.isfile(path):
            return Tool(name, path, kind)
    return None


def tool_hint() -> str:
    """What to install when no extractor was found."""
    if sys.platform == "win32":
        return "Install WinRAR – its Rar.exe/UnRAR.exe is used to unpack the parts."
    return ("Install an extractor: “sudo dnf install unrar” (or p7zip / unar). "
            "Windows' own unpacker often cannot read multi-part RAR sets either.")


# -- Unpacking --------------------------------------------------------------
def command(tool: Tool, first: str, target: str) -> list[str]:
    """Arguments that unpack ``first`` (and its volumes) into ``target``."""
    if tool.kind == "7z":
        return [tool.path, "x", "-y", f"-o{target}", first]
    if tool.kind == "unar":
        return [tool.path, "-o", target, "-f", first]
    # Rar.exe, UnRAR.exe and rar/unrar share the same command line.
    return [tool.path, "x", "-y", "-o+", first, target + os.sep]


def extract(first: str, target: str, tool: Tool, on_output=None) -> int:
    """Run the extractor; returns its exit code (0 = success)."""
    os.makedirs(target, exist_ok=True)
    flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
    try:
        process = subprocess.Popen(
            command(tool, first, target),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace", bufsize=1, creationflags=flags,
        )
    except OSError as e:
        raise RuntimeError(f"{tool.name} could not be started: {e}") from e
    assert process.stdout is not None
    for line in process.stdout:
        line = line.rstrip()
        if line and on_output is not None:
            on_output(line)
    return process.wait()


def target_for(folder: str) -> str:
    """Default folder the parts are unpacked into."""
    return os.path.join(folder, "extracted")
