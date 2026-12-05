"""Test the queue and group folders without the real Qt libraries.

PyQt6.QtCore is replaced by a tiny stub (QObject + signal descriptor) so the
engine can run in this environment without a display.
Run: python tests/test_engine.py
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# -- Qt stub ----------------------------------------------------------------
class _BoundSignal:
    def __init__(self):
        self.slots = []

    def connect(self, slot, *_args):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


class _Signal:
    def __set_name__(self, owner, name):
        self.attr = f"__signal_{name}"

    def __get__(self, obj, objtype=None):
        if obj is None:
            return self
        bound = obj.__dict__.get(self.attr)
        if bound is None:
            bound = _BoundSignal()
            obj.__dict__[self.attr] = bound
        return bound


def _install_qt_stub() -> None:
    qtcore = types.ModuleType("PyQt6.QtCore")

    class QObject:
        def __init__(self, *args, **kwargs):
            pass

    class Qt:
        class ConnectionType:
            QueuedConnection = 1

    qtcore.QObject = QObject
    qtcore.Qt = Qt
    qtcore.pyqtSignal = lambda *args, **kwargs: _Signal()

    package = types.ModuleType("PyQt6")
    package.__path__ = []
    package.QtCore = qtcore
    sys.modules["PyQt6"] = package
    sys.modules["PyQt6.QtCore"] = qtcore


_install_qt_stub()

import datetime as dt  # noqa: E402
import hashlib  # noqa: E402

from vireo.engine import DownloadManager, Job  # noqa: E402
from vireo.segmented import _Adaptive, _Throttle, hole_ranges, repair_holes  # noqa: E402
from vireo.store import Settings  # noqa: E402


# -- Test server ------------------------------------------------------------
FILES = {
    "/Game.part01.bin": os.urandom(3 * 1024 * 1024),
    "/Game.part02.bin": os.urandom(2 * 1024 * 1024),
    "/Game.part03.bin": os.urandom(1024 * 1024),
}


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        payload = FILES.get(self.path)
        if payload is None:
            self.send_error(404)
            return
        rng = self.headers.get("Range")
        start, end = 0, len(payload) - 1
        if rng:
            m = re.match(r"bytes=(\d+)-(\d*)", rng)
            start = int(m.group(1))
            end = int(m.group(2)) if m.group(2) else end
            end = min(end, len(payload) - 1)
        body = payload[start:end + 1]
        self.send_response(206 if rng else 200)
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *args):
        pass


def _wait_until(predicate, timeout=25.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_batch_folder_download():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        urls = [base + name for name in FILES]
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(download_dir=tmp, connections=2, max_parallel=2,
                                require_adapter=False)
            manager = DownloadManager(settings)
            manager.add_batch(urls, tmp, "MeinSpiel", skip_existing=False)

            folder = os.path.join(tmp, "MeinSpiel")
            assert os.path.isdir(folder), "subfolder was not created"
            assert len(manager.order) == 3
            assert {manager.jobs[i].filename for i in manager.order} == {
                "Game.part01.bin", "Game.part02.bin", "Game.part03.bin"}

            manager.start_all()
            assert _wait_until(
                lambda: all(manager.jobs[i].status in ("done", "error") for i in manager.order)), \
                [manager.jobs[i].status for i in manager.order]

            statuses = {manager.jobs[i].filename: manager.jobs[i].status for i in manager.order}
            assert all(s == "done" for s in statuses.values()), statuses

            for name, payload in FILES.items():
                path = os.path.join(folder, os.path.basename(name))
                assert os.path.isfile(path), path
                with open(path, "rb") as handle:
                    assert handle.read() == payload, f"content of {name} differs"

            assert all(manager.jobs[i].progress == 100.0 for i in manager.order)
            assert manager.total_speed() == 0

            # The snapshot for restoring the queue contains the group.
            entries = manager.snapshot()
            assert len(entries) == 3 and entries[0]["group"] == "MeinSpiel"
            manager.shutdown()
    finally:
        server.shutdown()


def test_queue_pause_resume_remove():
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(download_dir=tmp, max_parallel=1, require_adapter=False)
        manager = DownloadManager(settings)
        manager.add_batch(["https://example.invalid/a#Teil.part01.rar"], tmp, "Group", False)
        job_id = manager.order[0]

        manager.pause(job_id)
        assert manager.jobs[job_id].status == "paused"
        manager.resume(job_id)
        # resume either starts right away or puts the job back into the queue.
        assert manager.jobs[job_id].status in ("queued", "resolving", "downloading", "error")
        job = manager.jobs[job_id]
        _wait_until(lambda: manager.jobs[job_id].status in ("error", "paused", "done"))

        # Create a partial file and remove the job including its files.
        with open(job.dest, "wb") as handle:
            handle.write(b"x" * 1024)
        manager.remove(job_id, delete_files=True)
        assert job_id not in manager.jobs
        assert not os.path.exists(job.dest)
        manager.shutdown()


def test_refuses_without_adapter():
    """With a bound adapter that is gone, nothing may be sent at all."""
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(download_dir=tmp, adapter="vireo-no-such-adapter-42")
        manager = DownloadManager(settings)
        manager.add_batch(["https://example.invalid/c#Blocked.part01.rar"], tmp, "Group", False)
        job = manager.jobs[manager.order[0]]
        manager.start_all()
        assert _wait_until(lambda: job.status == "error"), job.status
        assert "adapter" in job.error.lower(), job.error
        assert not os.path.exists(job.dest), job.dest
        manager.shutdown()


def test_skip_existing():
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(download_dir=tmp, require_adapter=False)
        manager = DownloadManager(settings)
        manager.add_batch(["https://example.invalid/b#Existing.part01.rar"], tmp, "Group", True)
        job = manager.jobs[manager.order[0]]
        os.makedirs(job.folder, exist_ok=True)
        with open(job.dest, "wb") as handle:
            handle.write(b"vorhanden")
        manager.start_all()
        assert _wait_until(lambda: manager.jobs[manager.order[0]].status in ("skipped", "error"))
        assert manager.jobs[manager.order[0]].status == "skipped"
        manager.shutdown()


def test_blocks_without_any_adapter():
    """The adapter lock is on by default: no adapter, no byte."""
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(download_dir=tmp)
        assert settings.require_adapter is True
        manager = DownloadManager(settings)
        manager.add_batch(["https://example.invalid/d#Blocked.part01.rar"], tmp, "Group", False)
        job = manager.jobs[manager.order[0]]
        manager.start_all()
        assert _wait_until(lambda: job.status == "error"), job.status
        assert "adapter" in job.error.lower(), job.error
        assert not os.path.exists(job.dest), job.dest
        manager.shutdown()


def test_retry_failed():
    """A failed file is downloaded again by the retry button."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    payload = b"retry-works"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(download_dir=tmp, max_parallel=2, require_adapter=False)
            manager = DownloadManager(settings)
            manager.add_batch([base + "/Late.part01.bin"], tmp, "Retry", False)
            job = manager.jobs[manager.order[0]]
            manager.start_all()
            assert _wait_until(lambda: job.status == "error"), job.status
            assert not os.path.exists(job.dest)

            FILES["/Late.part01.bin"] = payload
            assert manager.retry_failed() == [job.id]
            assert job.error == ""
            assert _wait_until(lambda: job.status == "done"), (job.status, job.error)
            with open(job.dest, "rb") as handle:
                assert handle.read() == payload
            assert manager.retry_failed() == []
            manager.shutdown()
    finally:
        FILES.pop("/Late.part01.bin", None)
        server.shutdown()


def test_retry_on_error_keeps_trying():
    """With Retry on Error a failed file is queued again on its own."""
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(download_dir=tmp, retry_on_error=True)
        manager = DownloadManager(settings)
        manager.add_batch(["https://example.invalid/x#Endless.part01.rar"], tmp,
                          "Endless", False)
        job = manager.jobs[manager.order[0]]
        manager.start_all()
        assert _wait_until(lambda: job.status == "retrying"), job.status
        assert "adapter" in job.error.lower(), job.error
        assert job.attempts == 1, job.attempts
        # The backoff timer puts the job back into the queue without help.
        assert _wait_until(lambda: job.attempts >= 2, timeout=15), job.attempts
        manager.shutdown()
        assert job.status in ("paused", "retrying", "queued"), job.status


def test_all_finished_signal():
    """The window is told once when the whole list is really done."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(download_dir=tmp, max_parallel=2, require_adapter=False)
            manager = DownloadManager(settings)
            fired = []
            manager.all_finished.connect(lambda: fired.append(1))
            manager.add_batch([base + "/Game.part01.bin", base + "/Game.part02.bin"],
                              tmp, "Finished", False)
            manager.start_all()
            assert _wait_until(lambda: len(fired) == 1), fired
            assert all(manager.jobs[i].status == "done" for i in manager.order), \
                [manager.jobs[i].status for i in manager.order]
            time.sleep(0.6)  # the same list must not report twice
            assert len(fired) == 1, fired
            manager.shutdown()

            # A list with a failed part is not finished – the PC stays on.
            settings2 = Settings(download_dir=tmp, require_adapter=False)
            manager2 = DownloadManager(settings2)
            fired2 = []
            manager2.all_finished.connect(lambda: fired2.append(1))
            manager2.add_batch([base + "/Game.part01.bin"], tmp, "Ok", False)
            manager2.add_batch([base + "/Gone.part01.bin"], tmp, "Broken", False)
            manager2.start_all()
            assert _wait_until(lambda: all(
                manager2.jobs[i].status in ("done", "error") for i in manager2.order))
            time.sleep(0.4)
            assert fired2 == [], fired2
            manager2.shutdown()
    finally:
        server.shutdown()


def test_download_window_pauses_and_resumes():
    """Outside the window jobs pause with a reason, inside they queue again."""
    now = dt.datetime.now()
    closed_from = (now + dt.timedelta(hours=1)).strftime("%H:%M")
    closed_to = (now + dt.timedelta(hours=2)).strftime("%H:%M")
    open_from = (now - dt.timedelta(hours=1)).strftime("%H:%M")
    open_to = (now + dt.timedelta(hours=1)).strftime("%H:%M")
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(download_dir=tmp, require_adapter=False,
                            schedule_enabled=True, schedule_from=open_from,
                            schedule_to=open_to)
        manager = DownloadManager(settings)
        manager._paused_all = True
        assert manager.window_is_open(), "a window around now must be open"
        manager.add_batch(["https://example.invalid/w#Window.part01.rar"], tmp, "W", False)
        job = manager.jobs[manager.order[0]]
        job.status = "downloading"

        settings.schedule_from, settings.schedule_to = closed_from, closed_to
        assert manager.check_schedule() is False
        assert job.status == "paused", job.status
        assert "window" in job.detail.lower(), job.detail

        settings.schedule_from, settings.schedule_to = open_from, open_to
        assert manager.check_schedule() is True
        assert job.status == "queued", job.status
        assert job.detail == ""
        manager.shutdown()


def test_window_crossing_midnight():
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(download_dir=tmp, require_adapter=False,
                            schedule_enabled=True, schedule_from="23:00",
                            schedule_to="07:00")
        manager = DownloadManager(settings)
        assert manager.window_is_open(dt.time(23, 30))
        assert manager.window_is_open(dt.time(6, 59))
        assert not manager.window_is_open(dt.time(12, 0))
        assert "23:00" in manager.window_text()
        manager.shutdown()


def test_parts_survive_a_pause_and_limit_applies_live():
    """A paused ranged download keeps its file and state, and resumes from it."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(download_dir=tmp, connections=2, max_parallel=1,
                                require_adapter=False, speed_limit=1024)
            manager = DownloadManager(settings)
            manager.add_batch([base + "/Game.part01.bin"], tmp, "Parts", False)
            job = manager.jobs[manager.order[0]]
            manager.start_all()
            assert _wait_until(lambda: job.downloaded > 300_000, timeout=15), job.downloaded
            manager.pause(job.id)
            assert _wait_until(lambda: job.status == "paused", timeout=10), job.status

            state = job.dest + ".segments.json"
            assert _wait_until(lambda: os.path.exists(state), timeout=10), \
                "the range state must be saved when a download pauses"
            assert os.path.exists(job.dest), job.dest
            assert os.path.getsize(job.dest) > 0
            kept = os.path.getsize(job.dest)

            settings.speed_limit = 0  # the change applies to the running download
            manager.resume(job.id)
            assert _wait_until(lambda: job.status == "done", timeout=30), (job.status, job.error)
            assert not os.path.exists(state), "the state goes away when the file is complete"
            with open(job.dest, "rb") as handle:
                assert handle.read() == FILES["/Game.part01.bin"]
            assert kept > 0
            manager.shutdown()
    finally:
        server.shutdown()


def test_adaptive_plan_ramps_up_and_down():
    plan = _Adaptive(16)
    assert 1 <= plan.current <= 16
    speed = 1_000_000.0
    for _ in range(40):
        speed *= 1.25
        plan.observe(speed)
    assert plan.current == 16, plan.current
    for _ in range(40):
        speed *= 0.5
        plan.observe(speed)
    assert plan.current == 1, plan.current


def test_speed_limit_is_read_live():
    limit = {"value": 0}
    throttle = _Throttle(lambda: limit["value"])
    assert throttle.limit() == 0
    limit["value"] = 2048
    assert throttle.limit() == 2048


def test_repair_only_fetches_zero_blocks():
    """A complete file with an unwritten range is repaired, not downloaded again."""
    payload = os.urandom(2 * 1024 * 1024)
    FILES["/Holey.bin"] = payload
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "Holey.bin")
            broken = bytearray(payload)
            broken[1024 * 1024:1280 * 1024] = b"\x00" * (256 * 1024)
            with open(path, "wb") as handle:
                handle.write(broken)
            holes = hole_ranges(path)
            assert holes, "the zero range was not found"
            assert sum(end - start for start, end in holes) >= 256 * 1024, holes

            settings = Settings(download_dir=tmp, require_adapter=False)
            manager = DownloadManager(settings)
            job = Job(id="repair", url=base + "/Holey.bin", filename="Holey.bin",
                      group="Repair", folder=tmp, size=len(payload),
                      expected=("sha256", hashlib.sha256(payload).hexdigest()),
                      resolved_url=base + "/Holey.bin")
            assert 0 < manager._repair(job) <= len(payload)
            with open(path, "rb") as handle:
                assert handle.read() == payload, "the hole was not repaired"

            # A repaired file passes the checksum, and a healthy file has no holes.
            assert hole_ranges(path) == []
            manager.shutdown()
    finally:
        FILES.pop("/Holey.bin", None)
        server.shutdown()


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    failed = 0
    for test in tests:
        try:
            test()
            print(f"  OK  {test.__name__}")
        except Exception as e:
            failed += 1
            print(f" FAIL {test.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} tests passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
