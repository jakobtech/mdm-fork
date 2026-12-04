"""Warteschlange, Zeitplanung und Gruppen-Ordner."""

from __future__ import annotations

import os
import threading
import time
import uuid
from dataclasses import dataclass, field

from PyQt6.QtCore import QObject, Qt, pyqtSignal

from . import providers
from .segmented import SegmentedDownload, probe
from .single import download_single
from .solver import TurnstileSolver

ACTIVE_STATES = ("resolving", "downloading")


def _unique_name(name: str, used: set[str]) -> str:
    if name.lower() not in used:
        return name
    stem, ext = os.path.splitext(name)
    n = 2
    while f"{stem} ({n}){ext}".lower() in used:
        n += 1
    return f"{stem} ({n}){ext}"


@dataclass
class Job:
    id: str
    url: str
    filename: str
    group: str
    folder: str
    host: str = ""
    kind: str = "direct"
    status: str = "queued"
    size: int = 0
    downloaded: int = 0
    speed: float = 0.0
    error: str = ""
    detail: str = ""
    resolved_url: str = ""
    skip_existing: bool = False
    stop: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None
    _last_emit: float = 0.0
    _samples: list = field(default_factory=list)

    @property
    def dest(self) -> str:
        return os.path.join(self.folder, self.filename)

    @property
    def progress(self) -> float:
        if self.size > 0:
            return min(100.0, self.downloaded * 100.0 / self.size)
        return 100.0 if self.status in ("done", "skipped") else 0.0

    def as_dict(self) -> dict:
        return {
            "id": self.id, "url": self.url, "filename": self.filename,
            "group": self.group, "folder": self.folder, "host": self.host,
            "kind": self.kind, "size": self.size, "downloaded": self.downloaded,
            "status": self.status,
        }


class DownloadManager(QObject):
    job_added = pyqtSignal(str)
    job_updated = pyqtSignal(str)
    job_removed = pyqtSignal(str)
    log = pyqtSignal(str)
    solver_state = pyqtSignal(str)
    _wake = pyqtSignal()

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.jobs: dict[str, Job] = {}
        self.order: list[str] = []
        self._lock = threading.RLock()
        self._paused_all = True
        self._solver: TurnstileSolver | None = None
        self._wake.connect(self._schedule, Qt.ConnectionType.QueuedConnection)

    # -- Hinzufügen ---------------------------------------------------------
    def add_batch(self, urls: list[str], base_dir: str, folder_name: str,
                  skip_existing: bool = False) -> list[str]:
        path = os.path.join(base_dir, folder_name) if folder_name else base_dir
        os.makedirs(path, exist_ok=True)
        group = folder_name or os.path.basename(os.path.normpath(base_dir)) or "Downloads"
        used: set[str] = set()
        ids: list[str] = []
        for url in urls:
            name = _unique_name(providers.filename_from_link(url), used)
            used.add(name.lower())
            job = Job(
                id=uuid.uuid4().hex[:12],
                url=url,
                filename=name,
                group=group,
                folder=path,
                host=providers.host_of(url),
                kind=providers.classify(url),
                skip_existing=skip_existing,
            )
            with self._lock:
                self.jobs[job.id] = job
                self.order.append(job.id)
            ids.append(job.id)
            self.job_added.emit(job.id)
        self.log.emit(f"{len(ids)} Link(s) → {path}")
        self._wake.emit()
        return ids

    def restore(self, entries: list[dict]) -> None:
        for entry in entries:
            try:
                job = Job(
                    id=entry.get("id") or uuid.uuid4().hex[:12],
                    url=entry["url"],
                    filename=entry.get("filename") or providers.filename_from_link(entry["url"]),
                    group=entry.get("group") or "Downloads",
                    folder=entry.get("folder") or self.settings.download_dir,
                    host=entry.get("host") or providers.host_of(entry["url"]),
                    kind=entry.get("kind") or providers.classify(entry["url"]),
                    size=int(entry.get("size") or 0),
                    downloaded=int(entry.get("downloaded") or 0),
                    status=entry.get("status") or "paused",
                )
            except (KeyError, TypeError, ValueError):
                continue
            if job.status in ACTIVE_STATES:
                job.status = "paused"
            with self._lock:
                self.jobs[job.id] = job
                self.order.append(job.id)
            self.job_added.emit(job.id)

    def snapshot(self) -> list[dict]:
        with self._lock:
            return [self.jobs[i].as_dict() for i in self.order]

    # -- Zeitplanung --------------------------------------------------------
    def _schedule(self) -> None:
        if self._paused_all:
            return
        with self._lock:
            active = sum(1 for j in self.jobs.values() if j.status in ACTIVE_STATES)
            capacity = max(0, int(self.settings.max_parallel) - active)
            queued = [self.jobs[i] for i in self.order if self.jobs[i].status == "queued"]
        for job in queued[:capacity]:
            self._start(job)

    def _start(self, job: Job) -> None:
        with self._lock:
            if job.status != "queued":
                return
            job.status = "resolving" if job.kind in ("resolver", "form") else "downloading"
            job.error = ""
        job.stop.clear()
        thread = threading.Thread(target=self._run, args=(job,), name=f"dl-{job.id[:6]}", daemon=True)
        job.thread = thread
        thread.start()
        self.job_updated.emit(job.id)

    # -- Download -----------------------------------------------------------
    def _run(self, job: Job) -> None:
        try:
            os.makedirs(job.folder, exist_ok=True)
            partial = os.path.exists(job.dest + ".segments.json")
            if (job.skip_existing and os.path.exists(job.dest)
                    and os.path.getsize(job.dest) > 0 and not partial):
                job.status = "skipped"
                job.detail = "Datei existiert bereits"
                return
            url, headers = self._resolve(job)
            job.resolved_url = url
            with self._lock:
                job.status = "downloading"
                job.detail = ""
            self.job_updated.emit(job.id)
            if job.stop.is_set():
                job.status = "paused"
                return

            try:
                total, ranges = probe(url, headers or None)
            except Exception as e:
                total, ranges = 0, False
                self.log.emit(f"{job.filename}: Größe nicht ermittelbar ({e}) – Einzelverbindung")
            if total:
                job.size = total
            if job.stop.is_set():
                job.status = "paused"
                return

            if ranges and total:
                download = SegmentedDownload(
                    url, job.dest, total,
                    connections=self.settings.connections,
                    headers=headers,
                    should_stop=job.stop.is_set,
                    on_progress=lambda n: self._progress(job, n),
                )
                ok = download.run()
            else:
                ok = download_single(
                    url, job.dest, headers=headers,
                    should_stop=job.stop.is_set,
                    on_progress=lambda n: self._progress(job, n),
                    on_size=lambda n: self._set_size(job, n),
                )

            if ok:
                job.status = "done"
                job.downloaded = job.size or (os.path.getsize(job.dest) if os.path.exists(job.dest) else 0)
                self.log.emit(f"Fertig: {job.filename}")
            else:
                job.status = "paused"
        except Exception as e:
            if job.stop.is_set():
                job.status = "paused"
            else:
                job.status = "error"
                job.error = str(e)
                job.detail = str(e)
                self.log.emit(f"Fehler bei {job.filename}: {e}")
        finally:
            job.speed = 0.0
            job._samples = []
            self.job_updated.emit(job.id)
            self._wake.emit()

    def _resolve(self, job: Job) -> tuple[str, dict]:
        if job.kind == "resolver":
            solver = self._get_solver()
            result = solver.get_direct_link(
                job.url,
                notify=lambda waiting: self._solver_notify(job, waiting),
                timeout=self.settings.solver_timeout,
            )
            headers = {"User-Agent": result.get("user_agent") or providers.BROWSER_UA,
                       "Referer": job.url}
            cookies = result.get("cookies") or {}
            if cookies:
                headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
            return result["direct_url"], headers
        if job.kind == "form":
            result = providers.resolve_form_link(
                job.url,
                should_stop=job.stop.is_set,
                on_wait=lambda seconds: self._detail(job, f"Countdown: {seconds}s"),
            )
            headers = {"User-Agent": result.get("user_agent") or providers.BROWSER_UA,
                       "Referer": job.url}
            cookies = result.get("cookies") or {}
            if cookies:
                headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
            return result["direct_url"], headers
        return job.url, {}

    def _get_solver(self) -> TurnstileSolver:
        if self._solver is None:
            self._solver = TurnstileSolver(
                timeout=self.settings.solver_timeout,
                show_window=self.settings.show_solver_window,
            )
        else:
            self._solver.TOKEN_TIMEOUT = self.settings.solver_timeout
            self._solver.show_window = self.settings.show_solver_window
        return self._solver

    def _solver_notify(self, job: Job, waiting: bool) -> None:
        if waiting:
            self._detail(job, "Captcha: Fenster geöffnet – bitte prüfen")
            self.solver_state.emit("Captcha-Fenster geöffnet – bitte im Browser bestätigen")
        else:
            self._detail(job, "Captcha gelöst")
            self.solver_state.emit("")

    def _detail(self, job: Job, text: str) -> None:
        job.detail = text
        self.job_updated.emit(job.id)

    def _set_size(self, job: Job, size: int) -> None:
        if size and size != job.size:
            job.size = size
            self.job_updated.emit(job.id)

    def _progress(self, job: Job, downloaded: int) -> None:
        now = time.monotonic()
        job.downloaded = downloaded
        if now - job._last_emit < 0.2:
            return
        job._samples.append((now, downloaded))
        job._samples = [(t, v) for t, v in job._samples if now - t <= 2.5]
        if len(job._samples) >= 2:
            t0, v0 = job._samples[0]
            elapsed = now - t0
            job.speed = (downloaded - v0) / elapsed if elapsed > 0.2 else 0.0
        job._last_emit = now
        self.job_updated.emit(job.id)

    # -- Steuerung ----------------------------------------------------------
    def start_all(self) -> None:
        self._paused_all = False
        with self._lock:
            for job in self.jobs.values():
                if job.status == "paused":
                    job.status = "queued"
                    job.stop.clear()
        for job_id in list(self.order):
            self.job_updated.emit(job_id)
        self._wake.emit()

    def pause_all(self) -> None:
        self._paused_all = True
        with self._lock:
            for job in self.jobs.values():
                if job.status in ACTIVE_STATES or job.status == "queued":
                    job.stop.set()
                    job.status = "paused"
                    job.speed = 0.0
        for job_id in list(self.order):
            self.job_updated.emit(job_id)

    def pause(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        if not job:
            return
        if job.status in ACTIVE_STATES or job.status == "queued":
            job.stop.set()
            job.status = "paused"
            job.speed = 0.0
            self.job_updated.emit(job.id)

    def resume(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        if not job or job.status in ("done", "skipped"):
            return
        job.stop.clear()
        job.status = "queued"
        self._paused_all = False
        self.job_updated.emit(job.id)
        self._wake.emit()

    def remove(self, job_id: str, delete_files: bool = False) -> None:
        job = self.jobs.get(job_id)
        if not job:
            return
        job.stop.set()
        if delete_files:
            for path in (job.dest, job.dest + ".segments.json"):
                try:
                    os.remove(path)
                except OSError:
                    pass
        with self._lock:
            self.jobs.pop(job_id, None)
            if job_id in self.order:
                self.order.remove(job_id)
        self.job_removed.emit(job_id)

    def total_speed(self) -> float:
        with self._lock:
            return sum(j.speed for j in self.jobs.values() if j.status in ACTIVE_STATES)

    def shutdown(self) -> None:
        self._paused_all = True
        with self._lock:
            jobs = list(self.jobs.values())
        for job in jobs:
            job.stop.set()
        for job in jobs:
            if job.thread is not None and job.thread.is_alive():
                job.thread.join(timeout=2)
        if self._solver is not None:
            try:
                self._solver.stop()
            except Exception:
                pass
            self._solver = None
