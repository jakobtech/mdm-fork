"""Queue, scheduling and group folders."""

from __future__ import annotations

import datetime as dt
import os
import threading
import time
import uuid
from dataclasses import dataclass, field

from PyQt6.QtCore import QObject, Qt, pyqtSignal

from . import network, providers
from . import integrity
from .batch import plural_links
from .segmented import SegmentedDownload, probe, repair_holes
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


def _expected_from(value) -> tuple[str, str] | None:
    """Expected checksum from a queue entry (``["sha256", "abc..."]``)."""
    try:
        algo, digest = value
    except (TypeError, ValueError):
        return None
    if not algo or not digest:
        return None
    return str(algo), str(digest)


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
    headers: dict = field(default_factory=dict)
    expected: tuple[str, str] | None = None
    hash_algo: str = ""
    hash: str = ""
    skip_existing: bool = False
    attempts: int = 0
    retry_timer: threading.Timer | None = None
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
            "expected": list(self.expected) if self.expected else [],
            "hash_algo": self.hash_algo, "hash": self.hash,
        }


def _clock(value, fallback: dt.time) -> dt.time:
    """A time from the settings (``"01:30"``), falling back to a default."""
    try:
        hour, minute = str(value).strip().split(":")[:2]
        return dt.time(int(hour) % 24, int(minute) % 60)
    except (AttributeError, TypeError, ValueError):
        return fallback


def _cancel_retry(job: Job) -> None:
    """Drop a pending automatic retry so it cannot start a removed job."""
    if job.retry_timer is not None:
        job.retry_timer.cancel()
        job.retry_timer = None


class DownloadManager(QObject):
    job_added = pyqtSignal(str)
    job_updated = pyqtSignal(str)
    jobs_removed = pyqtSignal(list)
    log = pyqtSignal(str)
    solver_state = pyqtSignal(str)
    all_finished = pyqtSignal()
    _wake = pyqtSignal()

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.jobs: dict[str, Job] = {}
        self.order: list[str] = []
        self._lock = threading.RLock()
        self._paused_all = True
        self._finished_fired = False
        self._solver: TurnstileSolver | None = None
        self._window_open = self.window_is_open()
        self._window_paused: set[str] = set()
        self._wake.connect(self._schedule, Qt.ConnectionType.QueuedConnection)

    # -- Adding -------------------------------------------------------------
    def add_batch(self, urls: list[str], base_dir: str, folder_name: str,
                  skip_existing: bool = False,
                  hashes: dict[str, tuple[str, str]] | None = None) -> list[str]:
        path = os.path.join(base_dir, folder_name) if folder_name else base_dir
        os.makedirs(path, exist_ok=True)
        group = folder_name or os.path.basename(os.path.normpath(base_dir)) or "Downloads"
        used: set[str] = set()
        ids: list[str] = []
        hashes = hashes or {}
        for url in urls:
            original = providers.filename_from_link(url)
            name = _unique_name(original, used)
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
                expected=hashes.get(original.lower()),
            )
            with self._lock:
                self.jobs[job.id] = job
                self.order.append(job.id)
            ids.append(job.id)
            self.job_added.emit(job.id)
        self._finished_fired = False
        self.log.emit(f"{plural_links(len(ids))} → {path}")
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
                    expected=_expected_from(entry.get("expected")),
                    hash_algo=entry.get("hash_algo") or "",
                    hash=entry.get("hash") or "",
                )
            except (KeyError, TypeError, ValueError):
                continue
            if job.status in ACTIVE_STATES or job.status == "retrying":
                job.status = "paused"
            with self._lock:
                self.jobs[job.id] = job
                self.order.append(job.id)
            self.job_added.emit(job.id)
        if entries:
            self._finished_fired = False

    def snapshot(self) -> list[dict]:
        with self._lock:
            return [self.jobs[i].as_dict() for i in self.order]

    # -- Scheduling ---------------------------------------------------------
    def _schedule(self) -> None:
        if self._paused_all or not self._window_open:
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
            # Work is going on again, so the “everything is finished” report
            # has to be allowed to fire once the list drains again.
            self._finished_fired = False
            job.status = "resolving" if job.kind in ("resolver", "form") else "downloading"
            job.error = ""
        job.stop.clear()
        thread = threading.Thread(target=self._run, args=(job,), name=f"dl-{job.id[:6]}", daemon=True)
        job.thread = thread
        thread.start()
        self.job_updated.emit(job.id)

    # -- Download window ----------------------------------------------------
    def window(self) -> tuple[dt.time, dt.time] | None:
        """The configured download window, or ``None`` when scheduling is off."""
        if not self.settings.schedule_enabled:
            return None
        return (_clock(self.settings.schedule_from, dt.time(1, 0)),
                _clock(self.settings.schedule_to, dt.time(7, 0)))

    def window_is_open(self, now=None) -> bool:
        """Is downloading allowed right now? A window may cross midnight."""
        window = self.window()
        if window is None:
            return True
        start, end = window
        if isinstance(now, dt.datetime):
            moment = now.time()
        elif isinstance(now, dt.time):
            moment = now
        else:
            moment = dt.datetime.now().time()
        if start == end:
            return True
        if start < end:
            return start <= moment < end
        return moment >= start or moment < end

    def window_text(self) -> str:
        """Short status line for the footer: the window and whether it is open."""
        window = self.window()
        if window is None:
            return ""
        start, end = window
        state = "open" if self.window_is_open() else "paused"
        return f"Window {start:%H:%M}–{end:%H:%M} · {state}"

    def check_schedule(self) -> bool:
        """Pause outside the window and pick the work up again inside it."""
        opens = self.window_is_open()
        if opens != self._window_open:
            self._window_open = opens
            if opens:
                self._resume_after_window()
            else:
                self._pause_for_window()
        return opens

    def _pause_for_window(self) -> None:
        start, end = self.window() or (dt.time(1, 0), dt.time(7, 0))
        label = f"{start:%H:%M}–{end:%H:%M}"
        paused: list[str] = []
        with self._lock:
            for job in self.jobs.values():
                if job.status in ACTIVE_STATES or job.status in ("queued", "retrying"):
                    _cancel_retry(job)
                    job.stop.set()
                    job.status = "paused"
                    job.speed = 0.0
                    job.detail = f"Outside the download window ({label})"
                    self._window_paused.add(job.id)
                    paused.append(job.id)
        for job_id in paused:
            self.job_updated.emit(job_id)
        if paused:
            self.log.emit(f"Download window closed – paused {plural_links(len(paused))}")

    def _resume_after_window(self) -> None:
        with self._lock:
            ids = list(self._window_paused)
            self._window_paused.clear()
            jobs = [self.jobs[i] for i in ids if i in self.jobs and self.jobs[i].status == "paused"]
            for job in jobs:
                job.stop.clear()
                job.status = "queued"
                job.detail = ""
        for job in jobs:
            self.job_updated.emit(job.id)
        if jobs:
            self.log.emit(f"Download window open – resuming {plural_links(len(jobs))}")
        if not self._paused_all:
            self._wake.emit()

    # -- Download -----------------------------------------------------------
    def _run(self, job: Job) -> None:
        try:
            # Fail closed: an adapter is mandatory by default, so nothing ever
            # leaves over the default route by accident.
            if self.settings.require_adapter and not (self.settings.adapter or "").strip():
                self._fail(job, "No network adapter selected – nothing is downloaded. "
                                "Pick your adapter to protect your IP address.")
                return
            try:
                network.configure(self.settings.adapter)
            except network.AdapterError as e:
                self._fail(job, str(e))
                return
            os.makedirs(job.folder, exist_ok=True)
            partial = os.path.exists(job.dest + ".segments.json")
            if (job.skip_existing and os.path.exists(job.dest)
                    and os.path.getsize(job.dest) > 0 and not partial):
                if self._skip(job):
                    return
            url, headers = self._resolve(job)
            job.resolved_url = url
            job.headers = headers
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
                self.log.emit(f"{job.filename}: could not determine size ({e}) – single connection")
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
                    bytes_per_second=self._limit,
                    adaptive=bool(self.settings.adaptive_connections),
                )
                ok = download.run()
            else:
                ok = download_single(
                    url, job.dest, headers=headers,
                    should_stop=job.stop.is_set,
                    on_progress=lambda n: self._progress(job, n),
                    on_size=lambda n: self._set_size(job, n),
                    bytes_per_second=self._limit,
                )

            if ok:
                self._verify(job)
                if job.status == "downloading":
                    job.status = "done"
                    job.error = ""
                    job.attempts = 0
                    job.downloaded = job.size or (os.path.getsize(job.dest) if os.path.exists(job.dest) else 0)
                    note = " – checksum ok" if job.hash and job.expected else ""
                    self.log.emit(f"Done: {job.filename}{note}")
            else:
                job.status = "paused"
        except Exception as e:
            if job.stop.is_set():
                job.status = "paused"
            else:
                self._fail(job, str(e))
        finally:
            job.speed = 0.0
            job._samples = []
            self.job_updated.emit(job.id)
            self._note_all_finished()
            self._wake.emit()

    def _limit(self) -> int:
        """Current speed limit in bytes/s – read live, so changes apply at once."""
        try:
            return max(0, int(self.settings.speed_limit)) * 1024
        except (TypeError, ValueError):
            return 0

    def _note_all_finished(self) -> None:
        """Report once when every file in the list is really done.

        Only a list where nothing is queued, running, paused, retrying or
        failed counts as finished – so a shutdown never happens while there is
        still work (or a retry) left.
        """
        with self._lock:
            if self._finished_fired or not self.jobs:
                return
            if any(job.status not in ("done", "skipped") for job in self.jobs.values()):
                return
            self._finished_fired = True
        self.log.emit("All downloads finished")
        self.all_finished.emit()

    def _skip(self, job: Job) -> bool:
        """Check a file that is already there before it is skipped.

        The file has to pass the same check as a fresh download – the size the
        host reports and the pasted checksum. Returns ``True`` when the job is
        finished, ``False`` when the file is broken and has to be fetched again.
        """
        self._detail(job, "Checking existing file...")
        if not job.expected:
            self._set_size(job, self._remote_size(job))
        ok, algo, value, problem = integrity.check(
            job.dest, expected_size=job.size, expected=job.expected,
            should_stop=job.stop.is_set,
        )
        if not value and problem == "check cancelled":
            job.status = "paused"
            return True
        job.hash_algo = algo
        job.hash = value
        job.downloaded = os.path.getsize(job.dest)
        if not ok:
            self._discard(job, problem)
            return False
        job.status = "skipped"
        if job.expected:
            job.detail = f"Already there – {integrity.label(algo)} verified"
        elif job.size:
            job.detail = "Already there – size ok"
        else:
            job.detail = "Already there – nothing to compare"
        self.log.emit(f"Skipped: {job.filename} ({job.detail})")
        return True

    def _discard(self, job: Job, problem: str) -> None:
        """Drop an existing file that failed the check so it downloads clean.

        A file that is only short is kept – the download continues at its end
        instead of starting over."""
        short = job.size and os.path.getsize(job.dest) < job.size
        if short:
            self.log.emit(f"{job.filename}: existing file is incomplete "
                          f"({problem}) – continuing from there")
            return
        try:
            os.remove(job.dest)
        except OSError:
            pass
        self.log.emit(f"{job.filename}: existing file failed the check "
                      f"({problem}) – downloading again")

    def _remote_size(self, job: Job) -> int:
        """Size the host reports, so an existing file has something to match."""
        try:
            url, headers = self._resolve(job)
            total, _ranges = probe(url, headers or None)
        except Exception as e:
            self.log.emit(f"{job.filename}: could not check the size ({e})")
            return 0
        return total

    def _verify(self, job: Job) -> None:
        """Check size and checksum of the finished file.

        Catches truncated batches and corrupt transfers: a wrong size or a
        checksum that does not match the pasted one turns into an error."""
        if not os.path.exists(job.dest):
            return
        actual = os.path.getsize(job.dest)
        job.downloaded = actual
        if job.size and actual != job.size:
            self._fail(job, f"Incomplete: {actual} of {job.size} bytes")
            return
        if not actual:
            return
        self._detail(job, "Checking checksum...")
        ok, algo, value, problem = integrity.check(
            job.dest, expected_size=job.size, expected=job.expected,
            should_stop=job.stop.is_set,
        )
        if not value and problem == "check cancelled":
            job.status = "paused"
            return
        job.hash_algo = algo
        job.hash = value
        if ok:
            name = integrity.label(algo)
            job.detail = f"{name} verified" if job.expected else f"{name}: {value}"
            return
        # A full-size file with a wrong checksum is often only missing a few
        # ranges; refetch just the empty blocks and check again before starting
        # the whole download over.
        if not job.stop.is_set() and self._repair(job):
            ok, algo, value, problem = integrity.check(
                job.dest, expected_size=job.size, expected=job.expected,
                should_stop=job.stop.is_set,
            )
            job.hash_algo = algo
            job.hash = value
            if ok:
                job.detail = f"{integrity.label(algo)} verified after a repair"
                return
        self._fail(job, problem)

    def _repair(self, job: Job) -> int:
        """Refetch zero-filled ranges of a complete file; 0 when there is nothing."""
        if not (job.expected and job.size):
            return 0
        try:
            if os.path.getsize(job.dest) != job.size:
                return 0
        except OSError:
            return 0
        url = job.resolved_url or job.url
        self._detail(job, "Repairing empty blocks...")
        try:
            done = repair_holes(url, job.dest, job.size, headers=job.headers,
                                should_stop=job.stop.is_set)
        except Exception as e:  # repair is best effort, the full download follows
            self.log.emit(f"{job.filename}: repair failed ({e})")
            return 0
        if done:
            self.log.emit(f"{job.filename}: refetched {done} bytes of empty blocks")
        return done

    def _fail(self, job: Job, message: str) -> bool:
        """Record a failure – or queue the job again (Retry on Error).

        Returns ``True`` when the job was put back into the queue instead of
        ending in the error state.
        """
        if self._retry_later(job, message):
            return True
        job.status = "error"
        job.error = message
        job.detail = message
        self.log.emit(f"Error on {job.filename}: {message}")
        return False

    def _retry_later(self, job: Job, message: str) -> bool:
        """Wait a little, then try the same file again – until it works."""
        if not self.settings.retry_on_error or job.stop.is_set():
            return False
        job.attempts += 1
        delay = min(60, 5 * job.attempts)
        job.status = "retrying"
        job.error = message
        job.detail = f"{message} – retrying in {delay}s"
        self.log.emit(f"{job.filename}: {message} – retrying in {delay}s")
        _cancel_retry(job)
        timer = threading.Timer(delay, self._requeue, args=(job.id,))
        timer.daemon = True
        job.retry_timer = timer
        timer.start()
        return True

    def _requeue(self, job_id: str) -> None:
        """Timer callback of a retry: put the job back into the queue."""
        with self._lock:
            job = self.jobs.get(job_id)
            if job is None or job.status != "retrying" or job.stop.is_set():
                return
            job.retry_timer = None
            job.status = "queued"
        self.job_updated.emit(job_id)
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
            self._detail(job, "Captcha: window opened – please check")
            self.solver_state.emit("Captcha window opened – please confirm in the browser")
        else:
            self._detail(job, "Captcha solved")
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

    # -- Controls -----------------------------------------------------------
    def start_all(self) -> None:
        self._paused_all = False
        if not self._window_open and self.jobs:
            window = self.window()
            if window is not None:
                start, end = window
                self.log.emit(
                    f"Waiting for the download window ({start:%H:%M}–{end:%H:%M})")
        with self._lock:
            for job in self.jobs.values():
                if job.status in ("paused", "retrying"):
                    _cancel_retry(job)
                    job.status = "queued"
                    job.stop.clear()
        for job_id in list(self.order):
            self.job_updated.emit(job_id)
        self._wake.emit()

    def pause_all(self) -> None:
        self._paused_all = True
        with self._lock:
            for job in self.jobs.values():
                if job.status in ACTIVE_STATES or job.status in ("queued", "retrying"):
                    _cancel_retry(job)
                    job.stop.set()
                    job.status = "paused"
                    job.speed = 0.0
        for job_id in list(self.order):
            self.job_updated.emit(job_id)

    def pause(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        if not job:
            return
        if job.status in ACTIVE_STATES or job.status in ("queued", "retrying"):
            _cancel_retry(job)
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

    def retry_failed(self) -> list[str]:
        """Queue every failed job again and download it once more."""
        with self._lock:
            jobs = [self.jobs[i] for i in self.order if self.jobs[i].status == "error"]
        ids: list[str] = []
        for job in jobs:
            self._reset_for_retry(job)
            ids.append(job.id)
            self.job_updated.emit(job.id)
        if ids:
            self._paused_all = False
            self.log.emit(f"Retrying {plural_links(len(ids))}")
            self._wake.emit()
        return ids

    @staticmethod
    def _reset_for_retry(job: Job) -> None:
        """Clear the failed attempt; a complete but broken file is dropped."""
        _cancel_retry(job)
        job.stop.clear()
        job.attempts = 0
        try:
            complete = bool(job.size) and os.path.getsize(job.dest) >= job.size
        except OSError:
            complete = False
        if complete:
            for path in (job.dest, job.dest + ".segments.json"):
                try:
                    os.remove(path)
                except OSError:
                    pass
        job.error = ""
        job.detail = ""
        job.downloaded = 0
        job.speed = 0.0
        job._samples = []
        job.status = "queued"

    def remove_many(self, job_ids: list[str], delete_files: bool = False) -> list[str]:
        """Remove several jobs in one go; the window rebuilds only once."""
        removed: list[Job] = []
        with self._lock:
            for job_id in job_ids:
                job = self.jobs.pop(job_id, None)
                if job is None:
                    continue
                if job_id in self.order:
                    self.order.remove(job_id)
                removed.append(job)
        for job in removed:
            _cancel_retry(job)
            job.stop.set()
            if delete_files:
                for path in (job.dest, job.dest + ".segments.json"):
                    try:
                        os.remove(path)
                    except OSError:
                        pass
        if removed:
            self.jobs_removed.emit([job.id for job in removed])
        return [job.id for job in removed]

    def remove(self, job_id: str, delete_files: bool = False) -> None:
        self.remove_many([job_id], delete_files)

    def total_speed(self) -> float:
        with self._lock:
            return sum(j.speed for j in self.jobs.values() if j.status in ACTIVE_STATES)

    def shutdown(self) -> None:
        self._paused_all = True
        with self._lock:
            jobs = list(self.jobs.values())
        for job in jobs:
            _cancel_retry(job)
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
        network.shutdown()
