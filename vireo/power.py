"""Power the computer off once every download is finished.

Windows and Linux are handled with their own tools: ``shutdown /s`` on Windows
and logind (``systemctl poweroff``) on Linux, with the classic ``shutdown``
command as a fallback for systems without systemd.
"""

from __future__ import annotations

import shutil
import subprocess
import sys

# The window counts down this long before the command runs, so a shutdown that
# was not wanted can still be cancelled.
DELAY_SECONDS = 60


def commands() -> list[list[str]]:
    """Shutdown commands for this platform, the most likely one first."""
    if sys.platform == "win32":
        return [["shutdown", "/s", "/t", "0"]]
    return [
        ["systemctl", "poweroff"],   # logind, asks polkit for permission
        ["shutdown", "-h", "now"],   # classic fallback
        ["poweroff"],
    ]


def shutdown(timeout: int = 20) -> str:
    """Turn the machine off; returns the command that worked.

    Raises :class:`RuntimeError` when no command could run – the window reports
    that instead of pretending the PC will go down.
    """
    errors: list[str] = []
    for command in commands():
        if shutil.which(command[0]) is None:
            errors.append(f"{command[0]}: not installed")
            continue
        try:
            result = subprocess.run(command, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, timeout=timeout)
        except (OSError, subprocess.SubprocessError) as error:
            errors.append(f"{' '.join(command)}: {error}")
            continue
        if result.returncode == 0:
            return " ".join(command)
        message = result.stderr.decode("utf-8", "replace").strip()
        errors.append(f"{' '.join(command)}: {message or f'exit code {result.returncode}'}")
    raise RuntimeError("; ".join(errors) or "no shutdown command available")
