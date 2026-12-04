"""Adapter binding: source addresses, the solver tunnel and fail-closed rules.

Runs without a display and without touching the internet – every connection
stays on 127.0.0.1, which is used as the “adapter” for the tests.

Run: python tests/test_network.py
"""

from __future__ import annotations

import os
import re
import socket
import sys
import tempfile
import threading
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vireo import network  # noqa: E402
from vireo.segmented import SegmentedDownload, probe  # noqa: E402

PAYLOAD = os.urandom(2 * 1024 * 1024)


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
            pass

    def log_message(self, *args):
        pass


def _serve():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


def _read_until(sock: socket.socket, marker: bytes, limit: int = 65536) -> bytes:
    data = b""
    while marker not in data and len(data) < limit:
        chunk = sock.recv(4096)
        if not chunk:
            break
        data += chunk
    return data


def test_adapter_lookup():
    assert network.resolve("") == ""
    assert network.resolve("127.0.0.1") == "127.0.0.1"
    assert network.resolve("::1") == "::1"

    try:
        network.resolve("vireo-no-such-adapter-42")
    except network.AdapterError as e:
        assert "not available" in str(e), str(e)
    else:
        raise AssertionError("a missing adapter must be refused")

    found = network.adapters()
    assert found, "no network interfaces found"
    assert all(isinstance(name, str) for name, _ in found), found


def test_downloads_are_bound():
    server, port = _serve()
    url = f"http://127.0.0.1:{port}/file.bin"
    try:
        network.configure("127.0.0.1")
        assert network.curl_interface() == "127.0.0.1"
        total, ranges = probe(url)
        assert total == len(PAYLOAD) and ranges, (total, ranges)

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "file.bin")
            assert SegmentedDownload(url, path, total, connections=2).run() is True
            with open(path, "rb") as handle:
                assert handle.read() == PAYLOAD

        # The opener used by the single-connection fallback is bound as well.
        with urllib.request.urlopen(url) as response:
            assert len(response.read()) == len(PAYLOAD)
    finally:
        network.configure("")
        server.shutdown()


def test_tunnel_serves_existing_connections():
    server, port = _serve()
    try:
        network.configure("127.0.0.1")
        proxy_url = network.proxy_url()
        assert proxy_url, "no proxy url for a bound adapter"
        proxy = urllib.parse.urlsplit(proxy_url)

        # Plain HTTP through the proxy (absolute URI).
        with socket.create_connection((proxy.hostname, proxy.port), timeout=10) as sock:
            sock.sendall(
                f"GET http://127.0.0.1:{port}/file.bin HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{port}\r\n\r\n".encode())
            head, _, body = _read_until(sock, b"\r\n\r\n").partition(b"\r\n\r\n")
            assert b" 200 " in head.split(b"\r\n")[0], head[:80]
            while len(body) < len(PAYLOAD):
                chunk = sock.recv(65536)
                if not chunk:
                    break
                body += chunk
            assert body == PAYLOAD, len(body)

        # CONNECT tunnel, then a normal request inside it.
        with socket.create_connection((proxy.hostname, proxy.port), timeout=10) as sock:
            sock.sendall(f"CONNECT 127.0.0.1:{port} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
            answer = _read_until(sock, b"\r\n\r\n")
            assert b"200" in answer.split(b"\r\n")[0], answer[:80]
            sock.sendall(b"GET /file.bin HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                         b"Range: bytes=0-99\r\nConnection: close\r\n\r\n")
            head, _, body = _read_until(sock, b"\r\n\r\n").partition(b"\r\n\r\n")
            assert b" 206 " in head.split(b"\r\n")[0], head[:80]
            while len(body) < 100:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                body += chunk
            assert len(body) == 100, len(body)
    finally:
        network.configure("")
        server.shutdown()


def test_tunnel_refuses_when_adapter_is_gone():
    """The browser's tunnel must never fall back to the default route."""
    tunnel = network._Tunnel("vireo-no-such-adapter-42")
    try:
        proxy_url = tunnel.start()
        proxy = urllib.parse.urlsplit(proxy_url)
        with socket.create_connection((proxy.hostname, proxy.port), timeout=10) as sock:
            sock.sendall(b"CONNECT 127.0.0.1:9 HTTP/1.1\r\nHost: x\r\n\r\n")
            answer = _read_until(sock, b"\r\n\r\n")
        assert answer.startswith(b"HTTP/1.1 502"), answer[:80]
        assert b"not available" in answer, answer
    finally:
        tunnel.stop()


def main() -> int:
    tests = [test_adapter_lookup, test_downloads_are_bound,
             test_tunnel_serves_existing_connections,
             test_tunnel_refuses_when_adapter_is_gone]
    failed = 0
    for test in tests:
        try:
            test()
            print(f"  OK  {test.__name__}")
        except Exception as e:
            failed += 1
            print(f" FAIL {test.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} network tests passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
