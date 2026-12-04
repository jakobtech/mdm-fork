#!/usr/bin/env python3
"""Selbsttest für MDM Fork.

Ein Durchlauf prüft: Abhängigkeiten, Ordnernamen, Host-Erkennung,
den Download-Kern (lokaler Testserver), den gefundenen Browser für den
Captcha-Löser und ob sich die Oberfläche öffnet und zeichnet.

Aufruf:  python selftest.py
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
os.environ.setdefault("MDM_FORK_HOME", tempfile.mkdtemp(prefix="mdm-fork-selftest-"))
if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

FAILURES: list[str] = []
WARNINGS: list[str] = []


def check(name: str, fn, warn_only: bool = False) -> None:
    try:
        detail = fn()
        print(f"  OK      {name}" + (f"  ({detail})" if detail else ""))
    except Exception as e:  # noqa: BLE001 - Selftest soll jeden Fehler melden
        if warn_only:
            WARNINGS.append(name)
            print(f"  WARNUNG {name}: {e}")
        else:
            FAILURES.append(name)
            print(f"  FEHLER  {name}: {type(e).__name__}: {e}")


# -- Einzelprüfungen --------------------------------------------------------
def check_python():
    if sys.version_info < (3, 10):
        raise RuntimeError("Python zu alt, mindestens 3.10 nötig")
    return sys.version.split()[0]


def check_deps():
    from PyQt6.QtCore import PYQT_VERSION_STR, QT_VERSION_STR

    import curl_cffi  # noqa: F401
    import nodriver  # noqa: F401

    return f"PyQt6 {PYQT_VERSION_STR}, Qt {QT_VERSION_STR}, curl_cffi, nodriver"


def check_naming():
    from mdmfork import batch

    urls = [
        "https://fuckingfast.co/a#MeinSpiel.part01.rar",
        "https://fuckingfast.co/b#MeinSpiel.part02.rar",
        "https://fuckingfast.co/c#MeinSpiel.part03.rar",
    ]
    assert batch.group_name_for(urls) == "MeinSpiel", batch.group_name_for(urls)
    assert batch.parse_links("x.test/a\nx.test/a") == ["https://x.test/a"]
    return "MeinSpiel.part01–03.rar → Ordner „MeinSpiel“"


def check_hosts():
    from mdmfork import providers

    assert providers.classify("https://fuckingfast.co/a#x.rar") == "resolver"
    assert providers.classify("https://datanodes.to/x") == "resolver"
    assert providers.classify("https://bzzhr.to/x") == "resolver"
    assert providers.classify("https://filekeeper.net/x") == "form"
    assert providers.classify("https://example.com/x.zip") == "direct"
    return "fuckingfast/datanodes/bzzhr → Solver, filekeeper → Formular"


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
    from mdmfork.segmented import SegmentedDownload, probe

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
                assert handle.read() == PAYLOAD, "heruntergeladene Datei weicht ab"
        return "2 MB über 4 Verbindungen, Inhalt geprüft"
    finally:
        server.shutdown()


def check_browser():
    from mdmfork.solver import find_browsers

    browsers = find_browsers()
    if not browsers:
        raise RuntimeError(
            "kein Chrome/Chromium gefunden – der Captcha-Löser braucht einen "
            "(Fedora: sudo dnf install chromium; Windows: Google Chrome)")
    return browsers[0]


def check_gui():
    from PyQt6.QtWidgets import QApplication

    from mdmfork.store import Settings
    from mdmfork.ui.mainwindow import MainWindow
    from mdmfork.ui.theme import STYLESHEET

    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyleSheet(STYLESHEET)
    window = MainWindow(Settings.load())
    window.resize(1000, 640)
    window.show()
    app.processEvents()

    target = tempfile.mkdtemp(prefix="mdm-fork-selftest-dl-")
    window.engine.add_batch(
        ["https://example.com/demo#Demo.part01.rar"], target, "Demo", False)
    app.processEvents()
    assert window.table.rowCount() == 1, window.table.rowCount()

    pixmap = window.grab()
    assert not pixmap.isNull() and pixmap.width() > 100, "Fenster zeichnet nichts"

    window.close()
    app.processEvents()
    return f"Fenster geöffnet, {pixmap.width()}×{pixmap.height()} px gerendert"


def main() -> int:
    print("MDM Fork – Selbsttest\n")
    check("Python-Version", check_python)
    check("Abhängigkeiten", check_deps)
    check("Batch-Ordnername", check_naming)
    check("Host-Erkennung", check_hosts)
    check("Download-Kern", check_download)
    check("Browser für Captcha-Löser", check_browser, warn_only=True)
    check("Oberfläche", check_gui)

    print()
    if FAILURES:
        print(f"{len(FAILURES)} Prüfung(en) fehlgeschlagen: {', '.join(FAILURES)}")
        return 1
    if WARNINGS:
        print(f"Hinweis: {', '.join(WARNINGS)} fehlt – Downloads gehen, Captcha-Lösen nicht.")
    print("Alles in Ordnung. Starten mit:  python main.py")
    print("Tieferer Solver-Test (echter Chrome, lokaler Fake-Hoster):")
    print("  python tests/test_solver_integration.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
