"""Single-connection download as a fallback (no range support, Cloudflare)."""

from __future__ import annotations

import os

try:  # curl_cffi imitates a real Chrome fingerprint
    from curl_cffi import requests as curl_requests
except Exception:  # pragma: no cover - optional dependency
    curl_requests = None

import urllib.request

from . import network


def download_single(url: str, path: str, headers: dict | None = None, should_stop=None,
                    on_progress=None, on_size=None, timeout: int = 60) -> bool:
    """Download a file over one connection, resuming a partial file if present.

    Returns True on success, False when the download was cancelled.
    """
    should_stop = should_stop or (lambda: False)
    on_progress = on_progress or (lambda n: None)
    on_size = on_size or (lambda n: None)
    headers = dict(headers or {})

    existing = os.path.getsize(path) if os.path.exists(path) else 0
    req_headers = dict(headers)
    if existing:
        req_headers["Range"] = f"bytes={existing}-"

    if curl_requests is not None:
        session = curl_requests.Session(impersonate="chrome")
        r = session.get(url, headers=req_headers, stream=True, timeout=timeout,
                        allow_redirects=True, interface=network.curl_interface())
        try:
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code} from server")
            partial = r.status_code == 206
            mode = "ab" if existing and partial else "wb"
            if not (existing and partial):
                existing = 0
            length = int(r.headers.get("Content-Length") or 0)
            total = existing + length if length else 0
            on_size(total)
            written = existing
            with open(path, mode) as f:
                for chunk in r.iter_content(chunk_size=64 * 1024):
                    if should_stop():
                        return False
                    if not chunk:
                        continue
                    f.write(chunk)
                    written += len(chunk)
                    on_progress(written)
            if total and written != total:
                raise IOError(f"Incomplete download ({written} of {total} bytes)")
            return True
        finally:
            r.close()

    # Fallback without curl_cffi: urllib
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        status = getattr(r, "status", 200) or 200
        partial = status == 206
        mode = "ab" if existing and partial else "wb"
        if not (existing and partial):
            existing = 0
        try:
            length = int(r.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        on_size(existing + length if length else 0)
        written = existing
        with open(path, mode) as f:
            while True:
                if should_stop():
                    return False
                chunk = r.read(64 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                written += len(chunk)
                on_progress(written)
    return True
