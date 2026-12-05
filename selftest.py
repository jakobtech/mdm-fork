#!/usr/bin/env python3
"""Self-test for Vireo.

One run checks dependencies, folder names, host detection, the download core
(local test server), the browser found for the captcha solver and whether the
window opens and renders.

Usage:  python selftest.py
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
os.environ.setdefault("VIREO_HOME", tempfile.mkdtemp(prefix="vireo-selftest-"))
if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

FAILURES: list[str] = []
WARNINGS: list[str] = []


def check(name: str, fn, warn_only: bool = False) -> None:
    try:
        detail = fn()
        print(f"  OK      {name}" + (f"  ({detail})" if detail else ""))
    except Exception as e:  # noqa: BLE001 - the self-test must report every error
        if warn_only:
            WARNINGS.append(name)
            print(f"  WARNING {name}: {e}")
        else:
            FAILURES.append(name)
            print(f"  FAIL    {name}: {type(e).__name__}: {e}")


# -- Individual checks ------------------------------------------------------
def check_python():
    if sys.version_info < (3, 10):
        raise RuntimeError("Python too old, 3.10 or newer required")
    return sys.version.split()[0]


def check_deps():
    from PyQt6.QtCore import PYQT_VERSION_STR, QT_VERSION_STR

    import curl_cffi  # noqa: F401
    import nodriver  # noqa: F401

    return f"PyQt6 {PYQT_VERSION_STR}, Qt {QT_VERSION_STR}, curl_cffi, nodriver"


def check_naming():
    from vireo import batch

    urls = [
        "https://files.test/a#MyGame.part01.rar",
        "https://files.test/b#MyGame.part02.rar",
        "https://files.test/c#MyGame.part03.rar",
    ]
    assert batch.group_name_for(urls) == "MyGame", batch.group_name_for(urls)
    assert batch.parse_links("x.test/a\nx.test/a") == ["https://x.test/a"]
    return "MyGame.part01–03.rar → folder “MyGame”"


def check_hosts():
    from vireo import providers

    for host in providers.RESOLVER_HOSTS:
        assert providers.classify(f"https://{host}/a#x.rar") == "resolver", host
        assert providers.resolver_variant(f"https://{host}/a#x.rar") in ("token", "steps", "htmx"), host
    for host in providers.FORM_HOSTS:
        assert providers.classify(f"https://{host}/x") == "form", host
    assert providers.classify("https://example.com/x.zip") == "direct"
    return f"{len(providers.RESOLVER_HOSTS)} solver hosts, {len(providers.FORM_HOSTS)} form host"


def check_adapter():
    from vireo import network
    from vireo.store import Settings

    assert Settings().require_adapter is True, "the adapter lock must be on by default"
    assert network.resolve("") == ""
    assert network.resolve("127.0.0.1") == "127.0.0.1"
    try:
        network.resolve("vireo-no-such-adapter-42")
    except network.AdapterError:
        pass
    else:
        raise AssertionError("a missing adapter must be refused")
    found = network.adapters()
    return f"{len(found)} adapters found, lock on by default, missing ones are refused"


def check_extract():
    from vireo import extract

    with tempfile.TemporaryDirectory() as tmp:
        for name in ("Demo.part01.rar", "Demo.part02.rar"):
            with open(os.path.join(tmp, name), "wb") as handle:
                handle.write(b"x")
        archives = extract.find_volumes(tmp)
        assert len(archives) == 1 and archives[0].parts == 2, archives
    tool = extract.find_tool()
    if tool is None:
        raise RuntimeError(extract.tool_hint())
    return f"{tool.name} found, 2-part archive detected"


PAYLOAD = os.urandom(2 * 1024 * 1024)


class _RangeHandler(BaseHTTPRequestHandler):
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
            pass

    def log_message(self, *args):
        pass


def check_download():
    from vireo.segmented import SegmentedDownload, probe

    server = ThreadingHTTPServer(("127.0.0.1", 0), _RangeHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/test.bin"
    try:
        total, ranges = probe(url)
        assert total == len(PAYLOAD) and ranges, (total, ranges)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "test.bin")
            assert SegmentedDownload(url, path, total, connections=4).run() is True
            with open(path, "rb") as handle:
                assert handle.read() == PAYLOAD, "downloaded file differs"
        return "2 MB over 4 connections, content verified"
    finally:
        server.shutdown()


def check_browser():
    from vireo.solver import find_browsers

    browsers = find_browsers()
    if not browsers:
        raise RuntimeError(
            "no Chrome/Chromium found – the captcha solver needs one "
            "(Fedora: sudo dnf install chromium; Windows: Google Chrome)")
    return browsers[0]


def check_gui():
    from PyQt6.QtWidgets import QApplication

    from vireo.store import Settings
    from vireo.ui.mainwindow import MainWindow
    from vireo.ui.theme import STYLESHEET

    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyleSheet(STYLESHEET)
    window = MainWindow(Settings.load())
    window.resize(1000, 640)
    window.show()
    app.processEvents()

    target = tempfile.mkdtemp(prefix="vireo-selftest-dl-")
    window.engine.add_batch(
        ["https://example.com/demo#Demo.part01.rar"], target, "Demo", False)
    app.processEvents()
    assert window.table.rowCount() == 1, window.table.rowCount()

    pixmap = window.grab()
    assert not pixmap.isNull() and pixmap.width() > 100, "window renders nothing"

    window.close()
    app.processEvents()
    return f"window opened, {pixmap.width()}×{pixmap.height()} px rendered"


def main() -> int:
    print("Vireo – self-test\n")
    check("Python version", check_python)
    check("Dependencies", check_deps)
    check("Batch folder name", check_naming)
    check("Host detection", check_hosts)
    check("Adapter lock", check_adapter)
    check("Download core", check_download)
    check("Browser for the captcha solver", check_browser, warn_only=True)
    check("Archive extractor", check_extract, warn_only=True)
    check("User interface", check_gui)

    print()
    if FAILURES:
        print(f"{len(FAILURES)} check(s) failed: {', '.join(FAILURES)}")
        return 1
    if WARNINGS:
        print(f"Note: {', '.join(WARNINGS)} missing – downloads work, captcha solving does not.")
    print("All good. Start with:  python main.py")
    print("Deeper solver test (real Chrome, local fake hoster):")
    print("  python tests/test_solver_integration.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
