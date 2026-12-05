"""Checksum parsing and post-download verification, without a display.

PyQt6.QtCore is replaced by a tiny stub (QObject + signal descriptor) so the
engine can run here.
Run: python tests/test_integrity.py
"""

from __future__ import annotations

import hashlib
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

from vireo import batch, integrity  # noqa: E402
from vireo.engine import DownloadManager  # noqa: E402
from vireo.store import Settings  # noqa: E402


# -- Parsing ----------------------------------------------------------------
def test_parse_hash_lines():
    payload = b"hello world"
    sha = hashlib.sha256(payload).hexdigest()
    md5 = hashlib.md5(payload).hexdigest()
    text = (
        f"{sha}  MyGame.part01.rar\n"
        f"{sha.upper()} *MyGame.part02.rar\n"
        f"sha256:{sha} MyGame.part03.rar\n"
        f"{md5}  old.part1.rar\n"
        "https://files.test/abc#MyGame.part04.rar\n"
        "# a comment line\n"
        "not a checksum at all\n"
    )
    hashes = integrity.parse_hashes(text)
    assert hashes["mygame.part01.rar"] == ("sha256", sha), hashes
    assert hashes["mygame.part02.rar"] == ("sha256", sha), hashes
    assert hashes["mygame.part03.rar"] == ("sha256", sha), hashes
    assert hashes["old.part1.rar"] == ("md5", md5), hashes
    assert len(hashes) == 4, hashes


def test_checksum_lines_are_not_links():
    sha = "a" * 64
    text = f"https://files.test/a#Game.part01.rar\nsha256:{sha}  Game.part01.rar\n"
    links = batch.parse_links(text)
    assert links == ["https://files.test/a#Game.part01.rar"], links
    assert integrity.parse_hashes(text)["game.part01.rar"] == ("sha256", sha)


def test_check_file():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "file.bin")
        payload = os.urandom(300_000)
        with open(path, "wb") as handle:
            handle.write(payload)
        sha = hashlib.sha256(payload).hexdigest()
        md5 = hashlib.md5(payload).hexdigest()

        ok, algo, value, problem = integrity.check(path, expected_size=len(payload),
                                                   expected=("sha256", sha))
        assert ok and algo == "sha256" and value == sha and not problem, (ok, algo, value, problem)

        ok, algo, value, problem = integrity.check(path, expected=("md5", md5))
        assert ok and algo == "md5" and value == md5, (ok, algo, value, problem)

        ok, _, value, problem = integrity.check(path, expected=("sha256", "0" * 64))
        assert not ok and value == sha and problem == "SHA-256 mismatch", (ok, value, problem)

        ok, _, _, problem = integrity.check(path, expected_size=len(payload) + 10)
        assert not ok and problem.startswith("Incomplete:"), problem

        ok, _, value, problem = integrity.check(path)
        assert ok and value == sha and not problem, (ok, value, problem)


# -- Engine -----------------------------------------------------------------
FILES = {
    "/Good.part01.bin": os.urandom(256 * 1024),
    "/Bad.part01.bin": os.urandom(200 * 1024),
}


REQUESTS: list[str] = []


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        REQUESTS.append(self.path)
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


def test_engine_verifies_checksums():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        good = base + "/Good.part01.bin"
        bad = base + "/Bad.part01.bin"
        hashes = {
            "good.part01.bin": ("sha256", hashlib.sha256(FILES["/Good.part01.bin"]).hexdigest()),
            "bad.part01.bin": ("sha256", "0" * 64),
        }
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(download_dir=tmp, connections=2, max_parallel=2,
                                require_adapter=False)
            manager = DownloadManager(settings)
            manager.add_batch([good, bad], tmp, "Check", False, hashes)
            manager.start_all()
            assert _wait_until(
                lambda: all(manager.jobs[i].status in ("done", "error") for i in manager.order)
            ), [manager.jobs[i].status for i in manager.order]

            jobs = {manager.jobs[i].filename: manager.jobs[i] for i in manager.order}
            ok_job = jobs["Good.part01.bin"]
            assert ok_job.status == "done", (ok_job.status, ok_job.error)
            assert ok_job.hash == hashes["good.part01.bin"][1], ok_job.hash
            assert ok_job.hash_algo == "sha256"
            assert ok_job.detail == "SHA-256 verified", ok_job.detail

            bad_job = jobs["Bad.part01.bin"]
            assert bad_job.status == "error", bad_job.status
            assert bad_job.error == "SHA-256 mismatch", bad_job.error
            manager.shutdown()
    finally:
        server.shutdown()
        server.server_close()


def test_existing_files_are_checked():
    """A file that is already there must pass the check or be downloaded again."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    payload = FILES["/Good.part01.bin"]
    sha = hashlib.sha256(payload).hexdigest()
    hashes = {"good.part01.bin": ("sha256", sha)}

    def run(folder: str, existing, pasted) -> tuple:
        path = os.path.join(tmp, folder)
        os.makedirs(path, exist_ok=True)
        if existing is not None:
            with open(os.path.join(path, "Good.part01.bin"), "wb") as handle:
                handle.write(existing)
        manager = DownloadManager(Settings(download_dir=tmp, connections=2, max_parallel=2,
                                           require_adapter=False))
        manager.add_batch([base + "/Good.part01.bin"], tmp, folder, True, pasted)
        manager.start_all()
        try:
            job = manager.jobs[manager.order[0]]
            assert _wait_until(lambda: job.status in ("done", "error", "skipped")), job.status
            return job.status, job.detail, job.hash, os.path.getsize(job.dest)
        finally:
            manager.shutdown()

    try:
        with tempfile.TemporaryDirectory() as tmp:
            # intact file + checksum: skipped without contacting the host
            REQUESTS.clear()
            status, detail, digest, size = run("Intact", payload, hashes)
            assert status == "skipped", (status, detail)
            assert detail == "Already there – SHA-256 verified", detail
            assert digest == sha and size == len(payload), (digest, size)
            assert REQUESTS == [], REQUESTS

            # truncated file + checksum: check fails, file is downloaded again
            status, detail, digest, size = run("Truncated", payload[:40_000], hashes)
            assert status == "done", (status, detail)
            assert digest == sha and size == len(payload), (digest, size)

            # same size but wrong content: replaced instead of kept
            corrupt = payload[:-1000] + b"\0" * 1000
            status, detail, digest, size = run("Corrupt", corrupt, hashes)
            assert status == "done", (status, detail)
            assert digest == sha and size == len(payload), (digest, size)

            # intact file without checksum: size is probed, match -> skipped
            status, detail, _digest, size = run("Plain", payload, {})
            assert status == "skipped", (status, detail)
            assert detail == "Already there – size ok", detail
            assert size == len(payload), size

            # truncated file without checksum: size mismatch -> downloaded again
            status, detail, _digest, size = run("Short", payload[:40_000], {})
            assert status == "done", (status, detail)
            assert size == len(payload), size
    finally:
        server.shutdown()
        server.server_close()


def test_hashes_survive_queue_roundtrip():
    with tempfile.TemporaryDirectory() as tmp:
        manager = DownloadManager(Settings(download_dir=tmp, require_adapter=False))
        manager.add_batch(["https://x.test/a#Round.part01.rar"], tmp, "Round", False,
                          {"round.part01.rar": ("sha256", "b" * 64)})
        entry = manager.snapshot()[0]
        assert entry["expected"] == ["sha256", "b" * 64], entry

        other = DownloadManager(Settings(download_dir=tmp, require_adapter=False))
        other.restore([entry])
        job = other.jobs[other.order[0]]
        assert job.expected == ("sha256", "b" * 64), job.expected


def main() -> None:
    tests = [test_parse_hash_lines, test_checksum_lines_are_not_links, test_check_file,
             test_engine_verifies_checksums, test_existing_files_are_checked,
             test_hashes_survive_queue_roundtrip]
    for test in tests:
        test()
        print(f"OK  {test.__name__}")
    print("checksum tests OK")


if __name__ == "__main__":
    main()
