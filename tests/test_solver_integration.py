"""End-to-end test of the captcha solver – without a real hoster.

Phase 1: A real Chrome walks through all three solver paths: token
         (Turnstile token + POST /f/<id>/go), steps (button click + JSON
         url) and htmx (htmx button + HX-Redirect).
Phase 2: The full app pipeline: create a batch -> the engine resolves the link
         through the solver -> the download (with the browser cookies) lands in
         the automatically created subfolder.

The hoster names are redirected to a local HTTPS server with
``--host-resolver-rules``, so no foreign server is contacted.
The file itself comes from a local HTTP server (like a CDN).

Requirements: Chrome/Chromium, openssl and PyQt6. Without a display Chrome
runs headless (then only showing the solver window is untested).

Run: python tests/test_solver_integration.py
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

from vireo import providers  # noqa: E402

# The known hosts are not spelled out in this repository.
TOKEN_HOST, STEPS_HOST, HTMX_HOST = providers.RESOLVER_HOSTS
HOSTS = (TOKEN_HOST, STEPS_HOST, HTMX_HOST)
PAYLOAD = os.urandom(12 * 1024 * 1024)
COOKIE = "cf_clearance=test123"

TOKEN_PAGE = """<!doctype html><html><head><title>File host (token)</title></head><body>
<div class="cf-turnstile"></div>
<script>window.turnstileToken = "0" + "x".repeat(40);</script>
</body></html>"""

STEPS_PAGE = """<!doctype html><html><head><title>File host (steps)</title></head><body>
<button id="go">Continue to Download</button>
<script>
document.getElementById('go').onclick = () => { fetch('/api/dn', {method: 'POST'}); };
</script>
</body></html>"""

HTMX_PAGE = """<!doctype html><html><head><title>File host (htmx)</title></head><body>
<a class="download-btn" hx-get="/bzz/download?t=1">Download File</a>
</body></html>"""

# Turnstile widget, but never a token: the solver has to abort cleanly.
BROKEN_PAGE = """<!doctype html><html><head><title>File host (token)</title></head><body>
<div class="cf-turnstile"></div>
</body></html>"""


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    # Set in main() once the file server knows its port.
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
            # Like a CDN: no download without the cookies of the solved browser.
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
            self._send(200, TOKEN_PAGE.encode(), headers={"Set-Cookie": COOKIE + "; Path=/; Secure"})
        elif path == "/broken":
            self._send(200, BROKEN_PAGE.encode())
        elif path == "/xyz":
            self._send(200, STEPS_PAGE.encode(), headers={"Set-Cookie": COOKIE + "; Path=/; Secure"})
        elif path == "/bzz":
            self._send(200, HTMX_PAGE.encode(), headers={"Set-Cookie": COOKIE + "; Path=/; Secure"})
        elif path == "/bzz/download":
            self._send(204, headers={"HX-Redirect": self.directs["htmx"]})
        elif path == "/api/dn":
            self._send(200, b'{"url": "' + self.directs["steps"].encode() + b'"}',
                       content_type="application/json")
        else:
            self._send(404, b"not found", content_type="text/plain")

    def do_POST(self):
        path = self.path.split("?")[0]
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if path == "/f/abc123/go":
            self._send(200, b"", headers={"HX-Redirect": self.directs["token"]})
        elif path == "/api/dn":
            self._send(200, b'{"url": "' + self.directs["steps"].encode() + b'"}',
                       content_type="application/json")
        else:
            self._send(404, b"not found", content_type="text/plain")

    def log_message(self, *args):
        pass


def _make_cert(tmp: str) -> tuple[str, str]:
    cert, key = os.path.join(tmp, "cert.pem"), os.path.join(tmp, "key.pem")
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-keyout", key, "-out", cert, "-subj", f"/CN={TOKEN_HOST}",
         "-addext", "subjectAltName=" + ",".join(f"DNS:{h}" for h in HOSTS)],
        check=True, capture_output=True,
    )
    return cert, key


def _engine_phase(tmp: str, expected_url: str) -> str:
    """Batch -> solver -> download into the automatically created folder."""
    from PyQt6.QtCore import QCoreApplication

    from vireo.engine import DownloadManager
    from vireo.store import Settings

    app = QCoreApplication.instance() or QCoreApplication([])
    target = os.path.join(tmp, "downloads")
    settings = Settings(download_dir=target, connections=2, max_parallel=1, solver_timeout=8,
                        require_adapter=False)
    manager = DownloadManager(settings)
    manager.add_batch([f"https://{TOKEN_HOST}/abc123#Fake.part01.rar"], target, "Fake", False)
    job = manager.jobs[manager.order[0]]
    manager.start_all()

    deadline = time.monotonic() + 150
    while job.status not in ("done", "error", "skipped") and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.05)
    try:
        assert job.status == "done", f"Status {job.status}: {job.error or job.detail}"
        path = os.path.join(target, "Fake", "Fake.part01.rar")
        assert os.path.isfile(path), f"{path} is missing"
        with open(path, "rb") as handle:
            assert handle.read() == PAYLOAD, "downloaded file differs"
        assert job.resolved_url == expected_url, job.resolved_url
        assert job.size == len(PAYLOAD), job.size
        return f"{job.size // (1024 * 1024)} MB into Fake/Fake.part01.rar"
    finally:
        manager.shutdown()


def main() -> int:
    from vireo import solver as solver_module
    from vireo.solver import TurnstileSolver, find_browsers

    if solver_module.nodriver is None:
        print("SKIPPED: nodriver is not installed")
        return 0
    if not find_browsers():
        print("SKIPPED: no Chrome/Chromium found")
        return 0
    try:
        subprocess.run(["openssl", "version"], check=True, capture_output=True)
    except Exception:
        print("SKIPPED: openssl is missing (needed for the local test certificate)")
        return 0

    tmp = tempfile.mkdtemp(prefix="vireo-solver-test-")
    cert, key = _make_cert(tmp)

    # File server (HTTP, like a CDN) – the downloader does not verify certificates.
    file_server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    file_port = file_server.server_address[1]
    threading.Thread(target=file_server.serve_forever, daemon=True).start()
    base = f"http://localhost:{file_port}"
    _Handler.directs = {
        "token": f"{base}/files/Fake.part01.rar",
        "steps": f"{base}/files/Steps.part01.rar",
        "htmx": f"{base}/files/Htmx.rar",
    }

    # Hoster pages (HTTPS) – Chrome is told to resolve the names here.
    web_server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    web_server.socket = context.wrap_socket(web_server.socket, server_side=True)
    web_port = web_server.server_address[1]
    threading.Thread(target=web_server.serve_forever, daemon=True).start()
    print(f"Fake hosters: HTTPS 127.0.0.1:{web_port}, files HTTP 127.0.0.1:{file_port}")

    original_start = solver_module.nodriver.start
    rules = ", ".join(f"MAP {host} 127.0.0.1:{web_port}" for host in HOSTS)
    headless = not any(os.environ.get(v) for v in ("DISPLAY", "WAYLAND_DISPLAY"))
    if headless:
        print("Note: no display – Chrome runs headless (showing the solver window is untested)")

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
                ("token", f"https://{TOKEN_HOST}/abc123#Fake.part01.rar", _Handler.directs["token"]),
                ("steps", f"https://{STEPS_HOST}/xyz#Steps.part01.rar", _Handler.directs["steps"]),
                ("htmx", f"https://{HTMX_HOST}/bzz#Htmx.rar", _Handler.directs["htmx"]),
            ]
            for name, link, expected in cases:
                try:
                    result = solver.get_direct_link(link, timeout=8)
                    direct = result.get("direct_url")
                    assert direct == expected, f"direct_url={direct!r}, expected {expected!r}"
                    assert result.get("user_agent"), "no user agent read"
                    if name == "token":
                        cookies = result.get("cookies") or {}
                        assert "cf_clearance" in cookies, f"Cookies: {list(cookies)}"
                    print(f"  OK   {name}: {direct}")
                except Exception as e:
                    failures += 1
                    print(f"  FAIL {name}: {type(e).__name__}: {e}")
            # Error path: no token -> abort, and afterwards the solver has to
            # work again (no broken browser is left behind).
            try:
                original_user_time = TurnstileSolver.USER_SOLVE_TIME
                TurnstileSolver.USER_SOLVE_TIME = 0
                try:
                    started = time.monotonic()
                    try:
                        solver.get_direct_link(f"https://{TOKEN_HOST}/broken#X.rar", timeout=1)
                        raise AssertionError("solver should have aborted without a token")
                    except RuntimeError as e:
                        assert "Turnstile" in str(e), str(e)
                    print(f"  OK   error path: aborted cleanly without a token "
                          f"({time.monotonic() - started:.1f}s)")
                finally:
                    TurnstileSolver.USER_SOLVE_TIME = original_user_time
                again = solver.get_direct_link(f"https://{TOKEN_HOST}/abc123#Fake.part01.rar", timeout=8)
                assert again["direct_url"] == _Handler.directs["ff"], again.get("direct_url")
                print("  OK   recovery after error: next link resolved again")
            except Exception as e:
                failures += 1
                print(f"  FAIL error path/recovery: {type(e).__name__}: {e}")
        finally:
            solver.stop()

        try:
            detail = _engine_phase(tmp, _Handler.directs["token"])
            print(f"  OK   app pipeline (batch -> solver -> download): {detail}")
        except Exception as e:
            failures += 1
            print(f"  FAIL app pipeline: {type(e).__name__}: {e}")
    finally:
        solver_module.nodriver.start = original_start
        web_server.shutdown()
        file_server.shutdown()

    cookies_seen = [cookie for _, cookie in _Handler.file_requests if COOKIE in cookie]
    print()
    if cookies_seen:
        print(f"File requests with browser cookies: {len(cookies_seen)}")
    if failures:
        print(f"{failures} check(s) failed")
        return 1
    print("Solver end-to-end OK (3/3 solver paths + app pipeline, real Chrome)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
