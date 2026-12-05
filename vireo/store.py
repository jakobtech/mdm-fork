"""Settings and queue stored as JSON in the user profile."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path


def config_dir() -> Path:
    override = os.environ.get("VIREO_HOME")
    if override:
        base = Path(override)
    elif sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = (Path(appdata) if appdata else Path.home() / "AppData" / "Roaming") / "Vireo"
    else:
        base = Path.home() / ".config" / "vireo"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _default_download_dir() -> str:
    downloads = Path.home() / "Downloads"
    return str(downloads if downloads.is_dir() else Path.home())


@dataclass
class Settings:
    download_dir: str = field(default_factory=_default_download_dir)
    connections: int = 4
    max_parallel: int = 3
    adaptive_connections: bool = True
    speed_limit: int = 0  # KiB/s, 0 = unlimited
    schedule_enabled: bool = False
    schedule_from: str = "01:00"
    schedule_to: str = "07:00"
    notifications: bool = True
    close_to_tray: bool = False
    solver_timeout: int = 15
    show_solver_window: bool = False
    skip_existing: bool = False
    adapter: str = ""
    require_adapter: bool = True
    retry_on_error: bool = False
    shutdown_when_done: bool = False
    theme: str = "aurora"

    @classmethod
    def load(cls) -> "Settings":
        path = config_dir() / "settings.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})

    def save(self) -> None:
        path = config_dir() / "settings.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        os.replace(tmp, path)


QUEUE_FILE = "queue.json"


def save_queue(entries: list[dict]) -> None:
    path = config_dir() / QUEUE_FILE
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(entries, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def load_queue() -> list[dict]:
    path = config_dir() / QUEUE_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []
