"""Headless tests for batch folder names, host detection and the downloader.

Run: python tests/test_core.py
"""

from __future__ import annotations

import hashlib
import os
import re
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vireo import batch, providers
from vireo.segmented import SegmentedDownload, probe
from vireo.single import download_single

# The built-in hosts are not spelled out in this repository; tests use them
# through the module so the names never appear in the source.
TOKEN_HOST, STEPS_HOST, HTMX_HOST = providers.RESOLVER_HOSTS
FORM_HOST = providers.FORM_HOSTS[0]


# -- Batch / folder names ---------------------------------------------------
def test_group_names():
    urls = [
        "https://files.test/a#MeinSpiel.part01.rar",
        "https://files.test/b#MeinSpiel.part02.rar",
        "https://files.test/c#MeinSpiel.part03.rar",
    ]
    assert batch.group_name_for(urls) == "MeinSpiel", batch.group_name_for(urls)

    assert batch.group_name_for(["https://x.test/Game.part1.rar"]) == "Game"
    assert batch.group_name_for(["https://x.test/Spiel.r00"]) == "Spiel"
    assert batch.group_name_for(["https://x.test/Spiel.001"]) == "Spiel"
    assert batch.group_name_for(
        ["https://x.test/SteamRIP-Game.part01.rar", "https://x.test/SteamRIP-Game.part02.rar"]
    ) == "SteamRIP-Game"

    unrelated = batch.group_name_for(["https://x.test/a.zip", "https://x.test/b.zip"])
    assert unrelated.startswith("Downloads "), unrelated


def test_parse_links():
    text = "files.test/a#x.rar\nhttps://b.test/f.zip, https://b.test/f.zip\n# comment\n\n"
    links = batch.parse_links(text)
    assert links == ["https://files.test/a#x.rar", "https://b.test/f.zip"], links


def test_unique_folder():
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "Game"))
        assert batch.unique_folder(tmp, "Game") == "Game"
        open(os.path.join(tmp, "Game", "x"), "w").close()
        assert batch.unique_folder(tmp, "Game") == "Game (2)"


# -- Provider ---------------------------------------------------------------
def test_providers():
    assert providers.classify(f"https://{TOKEN_HOST}/abc123#a.rar") == "resolver"
    assert providers.classify(f"https://{STEPS_HOST}/xyz") == "resolver"
    assert providers.classify(f"https://{HTMX_HOST}/x") == "resolver"
    assert providers.classify(f"https://{FORM_HOST}/x") == "form"
    assert providers.classify("https://github.com/o/r/releases/download/v1/x.zip") == "direct"
    assert providers.classify(f"https://not{TOKEN_HOST}.evil.com/x") == "direct"

    assert providers.resolver_variant(f"https://{TOKEN_HOST}/abc123#a.rar") == "token"
    assert providers.resolver_variant(f"https://{STEPS_HOST}/xyz") == "steps"
    assert providers.resolver_variant(f"https://{HTMX_HOST}/x") == "htmx"
    assert providers.resolver_variant("https://b.test/x") is None

    assert providers.filename_from_link(f"https://{TOKEN_HOST}/abc#Cool.Game.part01.rar") == "Cool.Game.part01.rar"
    assert providers.filename_from_link("https://x.test/dir/file.zip?token=1") == "file.zip"
    assert providers.filename_from_link("https://x.test/") == "x.test"

    assert providers.host_of("https://www.Example.COM:8080/a") == "example.com"

    page = '<a id="download-countdown" data-countdown="5" data-code="abc" data-has-captcha="false">'
    info = providers.parse_countdown(page)
    assert info["code"] == "abc" and info["countdown"] == "5", info


# -- Downloader -------------------------------------------------------------
PAYLOAD = os.urandom(12 * 1024 * 1024)


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        rng = self.headers.get("Range")
        start, end = 0, len(PAYLOAD) - 1
        if rng:
            m = re.match(r"bytes=(\d+)-(\d*)", rng)
            start = int(m.group(1))
            end = int(m.group(2)) if m.group(2) else end
            end = min(end, len(PAYLOAD) - 1)
        body = PAYLOAD[start:end + 1]
        self.send_response(206 if rng else 200)
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(PAYLOAD)}")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the test deliberately aborts in the middle of a download

    def log_message(self, *args):
        pass


def _serve():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/file.bin"


def test_segmented_download_and_resume():
    server, url = _serve()
    try:
        total, ranges = probe(url)
        assert total == len(PAYLOAD) and ranges is True, (total, ranges)

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "file.bin")
            dl = SegmentedDownload(url, path, total, connections=4)
            assert dl.run() is True
            assert hashlib.sha256(open(path, "rb").read()).digest() == hashlib.sha256(PAYLOAD).digest()
            assert not os.path.exists(path + ".segments.json")

        # Abort after a short while, then resume.
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "file.bin")
            deadline = time.monotonic() + 1.2
            dl = SegmentedDownload(url, path, total, connections=4,
                                   bytes_per_second=1024 * 1024,
                                   should_stop=lambda: time.monotonic() > deadline)
            assert dl.run() is False
            partial = os.path.getsize(path)
            assert 0 < partial < total, partial
            assert os.path.exists(path + ".segments.json")

            dl2 = SegmentedDownload(url, path, total, connections=4)
            assert dl2.run() is True
            assert os.path.getsize(path) == total
            assert hashlib.sha256(open(path, "rb").read()).digest() == hashlib.sha256(PAYLOAD).digest()
    finally:
        server.shutdown()


def test_single_download():
    server, url = _serve()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "single.bin")
            sizes = []
            assert download_single(url, path, on_size=sizes.append) is True
            assert os.path.getsize(path) == len(PAYLOAD)
            assert sizes and sizes[0] == len(PAYLOAD), sizes
            assert hashlib.sha256(open(path, "rb").read()).digest() == hashlib.sha256(PAYLOAD).digest()

            # Resume: half of the file is already there, the server supports ranges.
            path2 = os.path.join(tmp, "resume.bin")
            with open(path2, "wb") as f:
                f.write(PAYLOAD[:5 * 1024 * 1024])
            assert download_single(url, path2) is True
            assert os.path.getsize(path2) == len(PAYLOAD)
            assert hashlib.sha256(open(path2, "rb").read()).digest() == hashlib.sha256(PAYLOAD).digest()
    finally:
        server.shutdown()


def test_power_commands():
    """Shutting down picks the right command for the platform – and reports it."""
    from vireo import power

    commands = power.commands()
    assert commands and all(isinstance(cmd, list) and cmd for cmd in commands), commands
    if sys.platform == "win32":
        assert commands[0] == ["shutdown", "/s", "/t", "0"], commands
    else:
        assert commands[0] == ["systemctl", "poweroff"], commands
    assert power.DELAY_SECONDS >= 10, power.DELAY_SECONDS

    # Patch the runner: the real command must never run in a test.
    class _Result:
        returncode = 0
        stderr = b""

    class _Failed(_Result):
        returncode = 1
        stderr = b"permission denied"

    ran: list[list[str]] = []
    original_which, original_run = power.shutil.which, power.subprocess.run
    power.shutil.which = lambda name: f"/usr/bin/{name}"
    try:
        power.subprocess.run = lambda cmd, **kwargs: ran.append(cmd) or _Result()
        assert power.shutdown() == " ".join(commands[0]), power.shutdown
        assert ran == [commands[0]], ran

        ran.clear()
        power.subprocess.run = lambda cmd, **kwargs: ran.append(cmd) or _Failed()
        try:
            power.shutdown()
        except RuntimeError as e:
            assert "permission denied" in str(e), str(e)
        else:
            raise AssertionError("a failing shutdown command has to be reported")
        assert ran == commands, ran
    finally:
        power.shutil.which, power.subprocess.run = original_which, original_run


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
