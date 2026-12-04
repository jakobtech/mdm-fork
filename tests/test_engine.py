"""Warteschlange/Gruppen-Ordner testen, ohne echte Qt-Bibliotheken.

Ersetzt PyQt6.QtCore durch einen winzigen Stub (QObject + Signal-Descriptor),
damit die Engine in dieser Umgebung ohne Display laufen kann.
Ausführen: python tests/test_engine.py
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


# -- Qt-Stub ----------------------------------------------------------------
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

from mdmfork.engine import DownloadManager  # noqa: E402
from mdmfork.store import Settings  # noqa: E402


# -- Testserver -------------------------------------------------------------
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
            settings = Settings(download_dir=tmp, connections=2, max_parallel=2)
            manager = DownloadManager(settings)
            manager.add_batch(urls, tmp, "MeinSpiel", skip_existing=False)

            folder = os.path.join(tmp, "MeinSpiel")
            assert os.path.isdir(folder), "Unterordner wurde nicht erstellt"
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
                    assert handle.read() == payload, f"Inhalt von {name} weicht ab"

            assert all(manager.jobs[i].progress == 100.0 for i in manager.order)
            assert manager.total_speed() == 0

            # Snapshot für die Wiederherstellung enthält die Gruppe.
            entries = manager.snapshot()
            assert len(entries) == 3 and entries[0]["group"] == "MeinSpiel"
            manager.shutdown()
    finally:
        server.shutdown()


def test_queue_pause_resume_remove():
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(download_dir=tmp, max_parallel=1)
        manager = DownloadManager(settings)
        manager.add_batch(["https://example.invalid/a#Teil.part01.rar"], tmp, "Gruppe", False)
        job_id = manager.order[0]

        manager.pause(job_id)
        assert manager.jobs[job_id].status == "paused"
        manager.resume(job_id)
        # resume startet je nach Zeitplanung sofort oder stellt in die Warteschlange.
        assert manager.jobs[job_id].status in ("queued", "resolving", "downloading", "error")
        job = manager.jobs[job_id]
        _wait_until(lambda: manager.jobs[job_id].status in ("error", "paused", "done"))

        # Teildatei anlegen und mit "löschen" entfernen.
        with open(job.dest, "wb") as handle:
            handle.write(b"x" * 1024)
        manager.remove(job_id, delete_files=True)
        assert job_id not in manager.jobs
        assert not os.path.exists(job.dest)
        manager.shutdown()


def test_skip_existing():
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(download_dir=tmp)
        manager = DownloadManager(settings)
        manager.add_batch(["https://example.invalid/b#Fertig.part01.rar"], tmp, "Gruppe", True)
        job = manager.jobs[manager.order[0]]
        os.makedirs(job.folder, exist_ok=True)
        with open(job.dest, "wb") as handle:
            handle.write(b"vorhanden")
        manager.start_all()
        assert _wait_until(lambda: manager.jobs[manager.order[0]].status in ("skipped", "error"))
        assert manager.jobs[manager.order[0]].status == "skipped"
        manager.shutdown()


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
    print(f"\n{len(tests) - failed}/{len(tests)} Tests bestanden")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
