"""End-to-End-Test des Captcha-Solvers – ohne echten Hoster.

Phase 1: Ein echter Chrome löst die drei Solver-Pfade durch:
         fuckingfast (Turnstile-Token + POST /f/<id>/go), datanodes
         (Button-Klick + JSON-URL) und bzzhr (htmx-Knopf + HX-Redirect).
Phase 2: Die ganze Kette der App: Batch anlegen -> Engine löst den Link über
         den Solver -> Download (mit den Cookies des Browsers) landet im
         automatisch angelegten Unterordner.

Die Hoster-Namen werden per ``--host-resolver-rules`` auf einen lokalen
HTTPS-Server umgebogen, es wird also kein fremder Server kontaktiert.
Die Datei selbst kommt von einem lokalen HTTP-Server (wie ein CDN).

Voraussetzungen: Chrome/Chromium, openssl und PyQt6. Ohne Display läuft
Chrome headless (dann ist nur das Einblenden des Solver-Fensters ungetestet).

Aufruf: python tests/test_solver_integration.py
"""

from __future__ import annotations

import os
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

HOSTS = ("fuckingfast.co", "datanodes.to", "bzzhr.to")
PAYLOAD = os.urandom(12 * 1024 * 1024)
COOKIE = "cf_clearance=test123"

FF_PAGE = """<!doctype html><html><head><title>FuckingFast</title></head><body>
<div class="cf-turnstile"></div>
<script>window.turnstileToken = "0" + "x".repeat(40);</script>
</body></html>"""

DN_PAGE = """<!doctype html><html><head><title>DataNodes</title></head><body>
<button id="go">Continue to Download</button>
<script>
document.getElementById('go').onclick = () => { fetch('/api/dn', {method: 'POST'}); };
</script>
</body></html>"""

BZZ_PAGE = """<!doctype html><html><head><title>BZZHR</title></head><body>
<a class="download-btn" hx-get="/bzz/download?t=1">Download File</a>
</body></html>"""

# Turnstile-Widget, aber nie ein Token: der Solver muss sauber abbrechen.
BROKEN_PAGE = """<!doctype html><html><head><title>FuckingFast</title></head><body>
<div class="cf-turnstile"></div>
</body></html>"""


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    # Werden in main() gesetzt, sobald der Datei-Server seinen Port kennt.
    directs: dict[str, str] = {}
    file_requests: list[tuple[str, str]] = []

    def _send(self, status: int, body: bytes = b"", content_type: str = "text/html; charset=utf-8",
              headers: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _serve_file(self) -> None:
        self.file_requests.append((self.path, self.headers.get("Cookie") or ""))
        if COOKIE not in (self.headers.get("Cookie") or ""):
            # Wie ein CDN: ohne die Cookies des gelösten Browsers kein Download.
            self._send(403, b"cookie required", content_type="text/plain")
            return
        rng = self.headers.get("Range")
        start, end = 0, len(PAYLOAD) - 1
        if rng:
            first, _, last = rng.split("=", 1)[1].partition("-")
            start = int(first or 0)
            end = int(last) if last else end
            end = min(end, len(PAYLOAD) - 1)
        body = PAYLOAD[start:end + 1]
        self.send_response(206 if rng else 200)
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(PAYLOAD)}")
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        path = self.path.split("?")[0]
        if path.startswith("/files/"):
            self._serve_file()
        elif path == "/abc123":
            self._send(200, FF_PAGE.encode(), headers={"Set-Cookie": COOKIE + "; Path=/; Secure"})
        elif path == "/broken":
            self._send(200, BROKEN_PAGE.encode())
        elif path == "/xyz":
            self._send(200, DN_PAGE.encode(), headers={"Set-Cookie": COOKIE + "; Path=/; Secure"})
        elif path == "/bzz":
            self._send(200, BZZ_PAGE.encode(), headers={"Set-Cookie": COOKIE + "; Path=/; Secure"})
        elif path == "/bzz/download":
            self._send(204, headers={"HX-Redirect": self.directs["bzz"]})
        elif path == "/api/dn":
            self._send(200, b'{"url": "' + self.directs["dn"].encode() + b'"}',
                       content_type="application/json")
        else:
            self._send(404, b"not found", content_type="text/plain")

    def do_POST(self):
        path = self.path.split("?")[0]
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if path == "/f/abc123/go":
            self._send(200, b"", headers={"HX-Redirect": self.directs["ff"]})
        elif path == "/api/dn":
            self._send(200, b'{"url": "' + self.directs["dn"].encode() + b'"}',
                       content_type="application/json")
        else:
            self._send(404, b"not found", content_type="text/plain")

    def log_message(self, *args):
        pass


def _make_cert(tmp: str) -> tuple[str, str]:
    cert, key = os.path.join(tmp, "cert.pem"), os.path.join(tmp, "key.pem")
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-keyout", key, "-out", cert, "-subj", "/CN=fuckingfast.co",
         "-addext", "subjectAltName=" + ",".join(f"DNS:{h}" for h in HOSTS)],
        check=True, capture_output=True,
    )
    return cert, key


def _engine_phase(tmp: str, expected_url: str) -> str:
    """Batch -> Solver -> Download in den automatisch angelegten Ordner."""
    from PyQt6.QtCore import QCoreApplication

    from mdmfork.engine import DownloadManager
    from mdmfork.store import Settings

    app = QCoreApplication.instance() or QCoreApplication([])
    target = os.path.join(tmp, "downloads")
    settings = Settings(download_dir=target, connections=2, max_parallel=1, solver_timeout=8)
    manager = DownloadManager(settings)
    manager.add_batch(["https://fuckingfast.co/abc123#Fake.part01.rar"], target, "Fake", False)
    job = manager.jobs[manager.order[0]]
    manager.start_all()

    deadline = time.monotonic() + 150
    while job.status not in ("done", "error", "skipped") and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.05)
    try:
        assert job.status == "done", f"Status {job.status}: {job.error or job.detail}"
        path = os.path.join(target, "Fake", "Fake.part01.rar")
        assert os.path.isfile(path), f"{path} fehlt"
        with open(path, "rb") as handle:
            assert handle.read() == PAYLOAD, "heruntergeladene Datei weicht ab"
        assert job.resolved_url == expected_url, job.resolved_url
        assert job.size == len(PAYLOAD), job.size
        return f"{job.size // (1024 * 1024)} MB nach Fake/Fake.part01.rar"
    finally:
        manager.shutdown()


def main() -> int:
    from mdmfork import solver as solver_module
    from mdmfork.solver import TurnstileSolver, find_browsers

    if solver_module.nodriver is None:
        print("ÜBERSPRUNGEN: nodriver ist nicht installiert")
        return 0
    if not find_browsers():
        print("ÜBERSPRUNGEN: kein Chrome/Chromium gefunden")
        return 0
    try:
        subprocess.run(["openssl", "version"], check=True, capture_output=True)
    except Exception:
        print("ÜBERSPRUNGEN: openssl fehlt (für das lokale Testzertifikat)")
        return 0

    tmp = tempfile.mkdtemp(prefix="mdm-solver-test-")
    cert, key = _make_cert(tmp)

    # Datei-Server (HTTP, wie ein CDN) – der Downloader prüft kein Zertifikat.
    file_server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    file_port = file_server.server_address[1]
    threading.Thread(target=file_server.serve_forever, daemon=True).start()
    base = f"http://localhost:{file_port}"
    _Handler.directs = {
        "ff": f"{base}/files/Fake.part01.rar",
        "dn": f"{base}/files/DN.part01.rar",
        "bzz": f"{base}/files/BZZ.rar",
    }

    # Hoster-Seiten (HTTPS) – die Namen werden in Chrome hierher umgebogen.
    web_server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    web_server.socket = context.wrap_socket(web_server.socket, server_side=True)
    web_port = web_server.server_address[1]
    threading.Thread(target=web_server.serve_forever, daemon=True).start()
    print(f"Fake-Hoster: HTTPS 127.0.0.1:{web_port}, Dateien HTTP 127.0.0.1:{file_port}")

    original_start = solver_module.nodriver.start
    rules = ", ".join(f"MAP {host} 127.0.0.1:{web_port}" for host in HOSTS)
    headless = not any(os.environ.get(v) for v in ("DISPLAY", "WAYLAND_DISPLAY"))
    if headless:
        print("Hinweis: kein Display – Chrome läuft headless (Fenster-Einblendung ungetestet)")

    def start_with_local_hosts(*args, **kwargs):
        kwargs["browser_args"] = list(kwargs.get("browser_args") or []) + [
            f"--host-resolver-rules={rules}",
            "--ignore-certificate-errors",
            "--no-sandbox",
            "--disable-gpu",
            "--disable-dev-shm-usage",
        ]
        if headless:
            kwargs["headless"] = True
        return original_start(*args, **kwargs)

    solver_module.nodriver.start = start_with_local_hosts
    failures = 0
    try:
        solver = TurnstileSolver(profile_dir=os.path.join(tmp, "profile"), timeout=8, show_window=False)
        try:
            cases = [
                ("fuckingfast", "https://fuckingfast.co/abc123#Fake.part01.rar", _Handler.directs["ff"]),
                ("datanodes", "https://datanodes.to/xyz#DN.part01.rar", _Handler.directs["dn"]),
                ("bzzhr", "https://bzzhr.to/bzz#BZZ.rar", _Handler.directs["bzz"]),
            ]
            for name, link, expected in cases:
                try:
                    result = solver.get_direct_link(link, timeout=8)
                    direct = result.get("direct_url")
                    assert direct == expected, f"direct_url={direct!r}, erwartet {expected!r}"
                    assert result.get("user_agent"), "kein User-Agent gelesen"
                    if name == "fuckingfast":
                        cookies = result.get("cookies") or {}
                        assert "cf_clearance" in cookies, f"Cookies: {list(cookies)}"
                    print(f"  OK   {name}: {direct}")
                except Exception as e:
                    failures += 1
                    print(f"  FAIL {name}: {type(e).__name__}: {e}")
            # Fehlerpfad: kein Token -> Abbruch, und danach muss der Solver
            # wieder funktionieren (kein kaputter Browser bleibt zurück).
            try:
                original_user_time = TurnstileSolver.USER_SOLVE_TIME
                TurnstileSolver.USER_SOLVE_TIME = 0
                try:
                    started = time.monotonic()
                    try:
                        solver.get_direct_link("https://fuckingfast.co/broken#X.rar", timeout=1)
                        raise AssertionError("Solver hätte ohne Token abbrechen müssen")
                    except RuntimeError as e:
                        assert "Turnstile" in str(e), str(e)
                    print(f"  OK   Fehlerpfad: ohne Token sauber abgebrochen "
                          f"({time.monotonic() - started:.1f}s)")
                finally:
                    TurnstileSolver.USER_SOLVE_TIME = original_user_time
                again = solver.get_direct_link("https://fuckingfast.co/abc123#Fake.part01.rar", timeout=8)
                assert again["direct_url"] == _Handler.directs["ff"], again.get("direct_url")
                print("  OK   Erholung nach Fehler: nächster Link wieder gelöst")
            except Exception as e:
                failures += 1
                print(f"  FAIL Fehlerpfad/Erholung: {type(e).__name__}: {e}")
        finally:
            solver.stop()

        try:
            detail = _engine_phase(tmp, _Handler.directs["ff"])
            print(f"  OK   App-Kette (Batch -> Solver -> Download): {detail}")
        except Exception as e:
            failures += 1
            print(f"  FAIL App-Kette: {type(e).__name__}: {e}")
    finally:
        solver_module.nodriver.start = original_start
        web_server.shutdown()
        file_server.shutdown()

    cookies_seen = [cookie for _, cookie in _Handler.file_requests if COOKIE in cookie]
    print()
    if cookies_seen:
        print(f"Datei-Anfragen mit Browser-Cookies: {len(cookies_seen)}")
    if failures:
        print(f"{failures} Prüfung(en) fehlgeschlagen")
        return 1
    print("Solver-End-to-End OK (3/3 Solver-Pfade + App-Kette, echter Chrome)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
