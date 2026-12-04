"""Multi-connection (segmented) downloads.

Ported/adapted from SilverSpoon (billysams21/SilverSpoon), GPL-3.0.
Deliberately without Qt dependencies so it stays testable headless.

The file is split into byte ranges that are fetched in parallel and written
straight to their position. On Windows the file is marked sparse first, so far
away offsets do not fill everything before them with zeros. Progress lives in
``<file>.segments.json`` so pause and restart continue where each range stopped.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request

STATE_SUFFIX = ".segments.json"
MIN_SEGMENT = 4 * 1024 * 1024
CHUNK = 64 * 1024
THROTTLE_CODES = (403, 429, 503)
FATAL_CODES = (401, 404, 410)
MAX_WORKER_FAILURES = 5


class RangeNotSupported(Exception):
    """The server ignores range requests, so the file cannot be segmented."""


def state_path(path: str) -> str:
    return path + STATE_SUFFIX


def probe(url: str, headers: dict | None = None, timeout: int = 30) -> tuple[int, bool]:
    """(total size, accepts ranges) via a one-byte range request."""
    req = urllib.request.Request(url, headers={**(headers or {}), "Range": "bytes=0-0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        status = getattr(r, "status", 200) or 200
        content_range = r.headers.get("Content-Range") or ""
        m = re.search(r"/(\d+)\s*$", content_range)
        if status == 206 and m:
            return int(m.group(1)), True
        try:
            return int(r.headers.get("Content-Length") or 0), False
        except ValueError:
            return 0, False


def _make_sparse(f) -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes
        import msvcrt
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.DeviceIoControl.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
            wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
        k32.DeviceIoControl.restype = wintypes.BOOL
        returned = wintypes.DWORD()
        fsctl_set_sparse = 0x000900C4
        k32.DeviceIoControl(msvcrt.get_osfhandle(f.fileno()), fsctl_set_sparse,
                            None, 0, None, 0, ctypes.byref(returned), None)
    except Exception:
        pass


class _Throttle:
    def __init__(self, bytes_per_second: int):
        self.rate = bytes_per_second
        self.lock = threading.Lock()
        self.next_time = time.monotonic()

    def consume(self, n: int, stop: threading.Event) -> None:
        if self.rate <= 0:
            return
        with self.lock:
            now = time.monotonic()
            start = max(now, self.next_time)
            self.next_time = start + n / self.rate
            wait = start - now
        if wait > 0:
            stop.wait(wait)


class _Segment:
    __slots__ = ("start", "end", "pos", "owner")

    def __init__(self, start: int, end: int, pos: int | None = None):
        self.start, self.end = start, end
        self.pos = start if pos is None else pos
        self.owner = None

    @property
    def remaining(self) -> int:
        return max(0, self.end - self.pos)


class SegmentedDownload:
    """Download ``url`` to ``path`` over up to ``connections`` parallel ranges.

    ``run()`` blocks until the file is complete (True) or ``should_stop()``
    becomes true (False, progress saved). Errors are raised.
    """

    def __init__(self, url: str, path: str, total: int, connections: int = 4,
                 headers: dict | None = None, should_stop=None, on_progress=None,
                 bytes_per_second: int = 0, timeout: int = 30):
        self.url, self.path, self.total = url, path, total
        self.connections = max(1, int(connections))
        self.headers = dict(headers or {})
        self.should_stop = should_stop or (lambda: False)
        self.on_progress = on_progress or (lambda n: None)
        self.timeout = timeout
        self.throttle = _Throttle(bytes_per_second)
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.segments: list[_Segment] = []
        self.max_active = self.connections
        self.active = 0
        self.errors: list[Exception] = []

    # -- State --------------------------------------------------------------
    def _load_state(self) -> None:
        size = os.path.getsize(self.path) if os.path.exists(self.path) else 0
        try:
            with open(state_path(self.path), encoding="utf-8") as f:
                data = json.load(f)
            if data.get("total") == self.total and size <= self.total and os.path.exists(self.path):
                self.segments = [_Segment(s, e, p) for s, e, p in data["segments"]]
                return
        except (OSError, ValueError, KeyError, TypeError):
            pass
        done = size if 0 < size <= self.total else 0
        if size > self.total:
            os.remove(self.path)
        self.segments = [_Segment(0, self.total, done)] if self.total else []

    def _save_state(self) -> None:
        with self.lock:
            data = {"total": self.total,
                    "segments": [[s.start, s.end, s.pos] for s in self.segments]}
        tmp = state_path(self.path) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, state_path(self.path))

    def downloaded(self) -> int:
        with self.lock:
            return sum(s.pos - s.start for s in self.segments)

    # -- Planning -----------------------------------------------------------
    def _split(self, seg: _Segment):
        if seg.remaining < 2 * MIN_SEGMENT:
            return None
        mid = seg.pos + seg.remaining // 2
        new = _Segment(mid, seg.end)
        seg.end = mid
        self.segments.append(new)
        return new

    def _claim(self, worker: int):
        if self.active > self.max_active:
            return None
        free = [s for s in self.segments if s.owner is None and s.remaining > 0]
        if free:
            seg = max(free, key=lambda s: s.remaining)
        else:
            busy = [s for s in self.segments if s.remaining > 0]
            seg = self._split(max(busy, key=lambda s: s.remaining)) if busy else None
        if seg is not None:
            seg.owner = worker
        return seg

    # -- Worker -------------------------------------------------------------
    def _fetch(self, seg: _Segment, worker: int, fh) -> None:
        req = urllib.request.Request(
            self.url, headers={**self.headers, "Range": f"bytes={seg.pos}-{seg.end - 1}"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            status = getattr(r, "status", 200) or 200
            m = re.match(r"bytes (\d+)-", r.headers.get("Content-Range") or "")
            if status != 206 or not m or int(m.group(1)) != seg.pos:
                raise RangeNotSupported(f"Server answered a range request with {status}")
            while not self.stop.is_set():
                with self.lock:
                    want = min(CHUNK, seg.remaining)
                if want <= 0:
                    return
                data = r.read(want)
                if not data:
                    if seg.remaining > 0:
                        raise ConnectionError("Connection closed before the end of the range")
                    return
                self.throttle.consume(len(data), self.stop)
                with self.lock:
                    n = min(len(data), seg.end - seg.pos)
                    offset = seg.pos
                if n > 0:
                    fh.seek(offset)
                    fh.write(data[:n])
                    with self.lock:
                        seg.pos += n

    def _worker(self, worker: int) -> None:
        failures = 0
        with open(self.path, "r+b") as fh:
            while not self.stop.is_set():
                with self.lock:
                    seg = self._claim(worker)
                    if seg is None:
                        self.active -= 1
                        return
                try:
                    self._fetch(seg, worker, fh)
                    failures = 0
                except Exception as e:
                    code = getattr(e, "code", None)
                    if isinstance(e, RangeNotSupported) or code in FATAL_CODES:
                        with self.lock:
                            seg.owner = None
                            self.errors.append(e)
                            self.active -= 1
                        self.stop.set()
                        return
                    with self.lock:
                        seg.owner = None
                        self.errors.append(e)
                        if code in THROTTLE_CODES and self.max_active > 1 and self.active > 1:
                            self.max_active -= 1
                            self.active -= 1
                            return
                    failures += 1
                    if failures >= MAX_WORKER_FAILURES:
                        with self.lock:
                            self.active -= 1
                        return
                    self.stop.wait(min(2 ** failures, 15))
                    continue
                with self.lock:
                    if seg.owner == worker:
                        seg.owner = None

    def run(self) -> bool:
        os.makedirs(os.path.dirname(os.path.abspath(self.path)) or ".", exist_ok=True)
        self._load_state()
        with open(self.path, "r+b" if os.path.exists(self.path) else "wb") as f:
            _make_sparse(f)
        if not any(s.remaining for s in self.segments):
            return self._finish()

        threads = []
        with self.lock:
            unfinished = sum(1 for s in self.segments if s.remaining)
            count = max(1, min(self.connections,
                               max(unfinished, sum(s.remaining for s in self.segments) // MIN_SEGMENT)))
            while sum(1 for s in self.segments if s.remaining) < count:
                if self._split(max(self.segments, key=lambda s: s.remaining)) is None:
                    break
            self.active = count
        for i in range(count):
            t = threading.Thread(target=self._worker, args=(i,), daemon=True)
            t.start()
            threads.append(t)

        last_save = time.monotonic()
        while any(t.is_alive() for t in threads):
            if self.should_stop():
                self.stop.set()
            time.sleep(0.25)
            self.on_progress(self.downloaded())
            if time.monotonic() - last_save > 1:
                self._save_state()
                last_save = time.monotonic()
        for t in threads:
            t.join()
        self.on_progress(self.downloaded())

        if any(s.remaining for s in self.segments):
            self._save_state()
            if self.should_stop():
                return False
            raise self.errors[-1] if self.errors else ConnectionError("Download ended unexpectedly")
        return self._finish()

    def _finish(self) -> bool:
        try:
            os.remove(state_path(self.path))
        except OSError:
            pass
        if os.path.getsize(self.path) != self.total:
            raise IOError(f"File is {os.path.getsize(self.path)} bytes, expected {self.total}")
        return True
