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


ZERO_BLOCK = 64 * 1024


def hole_ranges(path: str, block: int = ZERO_BLOCK) -> list[tuple[int, int]]:
    """Byte ranges of a finished file that are entirely zero.

    A dropped connection can leave a range unwritten (zeros) even though the
    file has its full size. Those holes are the only thing worth fetching
    again, so a broken checksum does not always mean the whole file.
    """
    try:
        size = os.path.getsize(path)
    except OSError:
        return []
    holes: list[tuple[int, int]] = []
    if not size:
        return holes
    start = None
    offset = 0
    with open(path, "rb") as fh:
        while offset < size:
            data = fh.read(min(block, size - offset))
            if not data:
                break
            empty = data.count(0) == len(data)
            if empty and start is None:
                start = offset
            elif not empty and start is not None:
                holes.append((start, offset))
                start = None
            offset += len(data)
        if start is not None:
            holes.append((start, size))
    return holes


def repair_holes(url: str, path: str, total: int, headers: dict | None = None,
                 should_stop=None, on_progress=None, block: int = ZERO_BLOCK) -> int:
    """Fetch only the zero-filled ranges of ``path`` again.

    Returns the number of bytes refetched. The caller re-checks the checksum
    afterwards; if the file is still broken it has to be downloaded whole.
    """
    stop = should_stop or (lambda: False)
    ranges = [r for r in hole_ranges(path, block) if r[1] <= total]
    if not ranges:
        return 0
    done = 0
    with open(path, "r+b") as fh:
        for start, end in ranges:
            if stop() or start >= end:
                break
            req = urllib.request.Request(
                url, headers={**(headers or {}), "Range": f"bytes={start}-{end - 1}"})
            with urllib.request.urlopen(req, timeout=60) as r:
                status = getattr(r, "status", 200) or 200
                m = re.match(r"bytes (\d+)-", r.headers.get("Content-Range") or "")
                if status != 206 or not m or int(m.group(1)) != start:
                    raise RangeNotSupported(f"Server answered a repair range with {status}")
                pos = start
                while pos < end and not stop():
                    data = r.read(min(CHUNK, end - pos))
                    if not data:
                        raise ConnectionError("Connection closed during the repair")
                    data = data[:end - pos]
                    fh.seek(pos)
                    fh.write(data)
                    pos += len(data)
                    done += len(data)
                    if on_progress is not None:
                        on_progress(done)
    return done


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
    """Shared byte budget – one limit for every connection of the download.

    ``bytes_per_second`` may be a callable, so a changed limit in the settings
    applies to a running download instead of only to the next one.
    """

    def __init__(self, bytes_per_second):
        self.rate = bytes_per_second
        self.lock = threading.Lock()
        self.next_time = time.monotonic()

    def limit(self) -> float:
        rate = self.rate() if callable(self.rate) else self.rate
        try:
            return max(0.0, float(rate))
        except (TypeError, ValueError):
            return 0.0

    def consume(self, n: int, stop: threading.Event) -> None:
        if self.limit() <= 0:
            self.next_time = time.monotonic()
            return
        with self.lock:
            now = time.monotonic()
            start = max(now, self.next_time)
            self.next_time = start + n / self.limit()
            wait = start - now
        if wait > 0:
            stop.wait(wait)


class _Adaptive:
    """Choose how many connections are worth using.

    Starts with a few, adds one connection whenever the measured speed keeps
    rising, and gives one back when the speed drops clearly. So a host that
    throttles parallel ranges ends up with few, a fast one with all of them.
    """

    def __init__(self, ceiling: int, start: int = 0):
        self.ceiling = max(1, int(ceiling))
        self.current = max(1, min(self.ceiling, start or min(4, self.ceiling)))
        self._last = 0.0
        self.best = 0.0

    def observe(self, speed: float) -> int:
        """Feed one speed sample, get the connection count to use next."""
        if speed <= 0:
            return self.current
        previous, self._last = self._last, speed
        self.best = max(self.best, speed)
        if previous <= 0:
            return self.current
        if speed > previous * 1.05 and self.current < self.ceiling:
            self.current += 1
        elif speed < previous * 0.80 and self.current > 1:
            self.current -= 1
        return self.current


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
                 bytes_per_second=0, timeout: int = 30, adaptive: bool = False):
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
        self.plan = _Adaptive(self.connections) if adaptive else None
        self.max_active = self.plan.current if self.plan is not None else self.connections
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
                    seg = None
                    if self.active < self.max_active:
                        # Waiting workers stay alive, so the adaptive plan can
                        # ask for more connections later without new threads.
                        if any(s.remaining for s in self.segments):
                            seg = self._claim(worker)
                            if seg is not None:
                                self.active += 1
                if seg is None:
                    if self.stop.is_set():
                        return
                    with self.lock:
                        leftover = any(s.remaining for s in self.segments)
                    if not leftover:
                        return
                    self.stop.wait(0.15)
                    continue
                try:
                    self._fetch(seg, worker, fh)
                    failures = 0
                except Exception as e:
                    code = getattr(e, "code", None)
                    fatal = isinstance(e, RangeNotSupported) or code in FATAL_CODES
                    with self.lock:
                        seg.owner = None
                        self.errors.append(e)
                        self.active = max(0, self.active - 1)
                        if not fatal and code in THROTTLE_CODES and self.max_active > 1:
                            # The host pushes back – use fewer ranges from now on.
                            self.max_active -= 1
                            if self.plan is not None:
                                self.plan.current = min(self.plan.current, self.max_active)
                    if fatal:
                        self.stop.set()
                        return
                    failures += 1
                    if failures >= MAX_WORKER_FAILURES:
                        return
                    self.stop.wait(min(2 ** failures, 15))
                    continue
                with self.lock:
                    if seg.owner == worker:
                        seg.owner = None
                    self.active = max(0, self.active - 1)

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
            self.max_active = max(1, min(self.max_active, count))
            while sum(1 for s in self.segments if s.remaining) < self.max_active:
                if self._split(max(self.segments, key=lambda s: s.remaining)) is None:
                    break
            self.active = 0
        for i in range(count):
            t = threading.Thread(target=self._worker, args=(i,), daemon=True)
            t.start()
            threads.append(t)

        last_save = time.monotonic()
        last_sample = last_save
        last_bytes = self.downloaded()
        while any(t.is_alive() for t in threads):
            if self.should_stop():
                self.stop.set()
            time.sleep(0.25)
            self.on_progress(self.downloaded())
            now = time.monotonic()
            if self.plan is not None and now - last_sample >= 2.0:
                moved = self.downloaded() - last_bytes
                wanted = self.plan.observe(moved / max(0.5, now - last_sample))
                with self.lock:
                    self.max_active = max(1, min(self.connections, wanted))
                last_sample, last_bytes = now, self.downloaded()
            if now - last_save > 1:
                self._save_state()
                last_save = now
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
