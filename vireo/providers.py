"""Link classification and resolution of download pages.

Adapted from SilverSpoon (billysams21/SilverSpoon), GPL-3.0.
Deliberately free of Qt dependencies so it stays testable headless.

Three classes of links:

* ``resolver`` – Cloudflare/Turnstile page, needs the browser solver.
* ``form``     – countdown + form post on the page, no browser needed.
* ``direct``   – everything else: a normal HTTP download.

The hosts this app knows are stored encoded on purpose: the project does not
spell out which sites it works with. ``solver.py`` picks the matching flow by
the variant key from :func:`resolver_variant`.
"""

from __future__ import annotations

import base64
import html
import http.cookiejar
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from . import network


def _stored(value: str) -> str:
    """Decode a built-in host name (see the module docstring)."""
    return base64.b64decode(value.encode("ascii")).decode("ascii")


# Hosts resolved by the Turnstile solver and the flow each one needs.
_RESOLVER_HOSTS = {
    _stored("ZnVja2luZ2Zhc3QuY28="): "token",   # Turnstile token -> POST /f/<id>/go
    _stored("ZGF0YW5vZGVzLnRv"): "steps",      # button steps -> JSON url
    _stored("Ynp6aHIudG8="): "htmx",           # htmx button -> HX-Redirect
}
RESOLVER_HOSTS = tuple(_RESOLVER_HOSTS)

# Solver hosts whose result can be downloaded directly without browser cookies.
DIRECT_AFTER_SOLVE_HOSTS = tuple(
    host for host, variant in _RESOLVER_HOSTS.items() if variant == "htmx")

# Hosts with countdown + form (op=download2).
FORM_HOSTS = (_stored("ZmlsZWtlZXBlci5uZXQ="),)

_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"
)


class ResolveError(Exception):
    """A download page could not be turned into a direct link."""


def _host_matches(link: str, hosts) -> bool:
    try:
        host = urllib.parse.urlparse(link).hostname or ""
    except Exception:
        return False
    if host.startswith("www."):
        host = host[4:]
    return any(host == h or host.endswith("." + h) for h in hosts)


def host_of(link: str) -> str:
    """Display name of the host (without www., without port)."""
    try:
        host = urllib.parse.urlparse(link).hostname or ""
    except Exception:
        return ""
    return host[4:] if host.startswith("www.") else host


def needs_resolution(link: str) -> bool:
    return _host_matches(link, RESOLVER_HOSTS)


def needs_form_resolution(link: str) -> bool:
    return _host_matches(link, FORM_HOSTS)


def resolver_variant(link: str) -> str | None:
    """``token`` | ``steps`` | ``htmx`` for a solver host, else ``None``."""
    host = host_of(link)
    for name, variant in _RESOLVER_HOSTS.items():
        if host == name or host.endswith("." + name):
            return variant
    return None


def classify(link: str) -> str:
    """``resolver`` | ``form`` | ``direct``."""
    if needs_resolution(link):
        return "resolver"
    if needs_form_resolution(link):
        return "form"
    return "direct"


def download_resolved_directly(link: str) -> bool:
    return _host_matches(link, DIRECT_AFTER_SOLVE_HOSTS)


def filename_from_content_disposition(value: str | None) -> str | None:
    """File name from a Content-Disposition header (RFC 6266/5987)."""
    if not value:
        return None
    m = re.search(r"filename\*\s*=\s*([\w-]+)'[^']*'([^;]+)", value, re.IGNORECASE)
    if m:
        try:
            raw = urllib.parse.unquote(m.group(2).strip().strip('"'), encoding=m.group(1))
        except LookupError:
            raw = urllib.parse.unquote(m.group(2).strip().strip('"'))
    else:
        m = re.search(r'filename\s*=\s*"([^"]*)"|filename\s*=\s*([^;]+)', value, re.IGNORECASE)
        if not m:
            return None
        raw = (m.group(1) if m.group(1) is not None else m.group(2)).strip()
    name = _INVALID_FILENAME_CHARS.sub("_", raw.replace("\\", "/").split("/")[-1]).strip(" .")
    return name or None


def filename_from_link(link: str) -> str:
    """Local file name for a link.

    Some hosts carry the name in the fragment (``.../id#name.rar``), otherwise
    the last path segment is used (without the query, so signed URLs do not
    produce unusable names).
    """
    link = link.strip()
    if "#" in link:
        raw = link.split("#")[-1]
    else:
        try:
            parsed = urllib.parse.urlparse(link)
            raw = parsed.path.rstrip("/").split("/")[-1] or parsed.hostname or ""
        except Exception:
            raw = link.rstrip("/").split("/")[-1]
    name = _INVALID_FILENAME_CHARS.sub("_", urllib.parse.unquote(raw)).strip(" .")
    return name or "download"


def parse_countdown(page: str) -> dict:
    """data-* attributes of the page's #download-countdown element."""
    m = re.search(r'<[a-z]+\s[^>]*\bid="download-countdown"[^>]*>', page, re.IGNORECASE)
    if not m:
        return {}
    return {
        name.lower(): html.unescape(value)
        for name, value in re.findall(r'\bdata-([\w-]+)="([^"]*)"', m.group(0))
    }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def resolve_form_link(link: str, should_stop=None, on_wait=None, timeout: int = 30) -> dict:
    """Get the direct download link for a countdown-and-form page.

    Open the page, wait for the countdown, then submit the same form the
    "Free download" button submits (op=download2) and return the redirect
    target. Return value like the solver: dict with direct_url/cookies/user_agent.
    """
    should_stop = should_stop or (lambda: False)
    on_wait = on_wait or (lambda seconds: None)

    jar = http.cookiejar.CookieJar()
    opener = network.build_opener(urllib.request.HTTPCookieProcessor(jar))
    headers = {"User-Agent": BROWSER_UA}

    with opener.open(urllib.request.Request(link, headers=headers), timeout=timeout) as r:
        page_url = r.geturl()
        page = r.read().decode("utf-8", "replace")

    info = parse_countdown(page)
    if not info.get("code"):
        raise ResolveError(
            "The file page has no download button. The file may have been removed "
            "or the page layout has changed."
        )
    if info.get("has-captcha") == "true":
        raise ResolveError("This host requires a CAPTCHA for this file that cannot be solved automatically.")
    if info.get("has-password") == "true":
        raise ResolveError("This file is password protected.")

    try:
        countdown = int(info.get("countdown") or 0)
    except ValueError:
        countdown = 0
    if countdown > 0:
        on_wait(countdown)
        end = time.monotonic() + countdown + 1
        while time.monotonic() < end:
            if should_stop():
                raise RuntimeError("Cancelled.")
            time.sleep(0.25)

    form = urllib.parse.urlencode({
        "op": "download2",
        "id": info["code"],
        "rand": info.get("rand", ""),
        "referer": info.get("referer", ""),
        "method_free": info.get("method") or "Free download",
        "down_direct": "1",
    }).encode()
    poster = network.build_opener(urllib.request.HTTPCookieProcessor(jar), _NoRedirect)
    request = urllib.request.Request(page_url, data=form, headers={**headers, "Referer": page_url})
    location = None
    status = 0
    try:
        with poster.open(request, timeout=timeout) as r:
            status = r.status
    except urllib.error.HTTPError as e:
        location = e.headers.get("Location") if e.code in (301, 302, 303, 307, 308) else None
        status = e.code
    if not location:
        raise ResolveError(
            f"The host did not return a download link (HTTP {status}). "
            "The file may be unavailable or the download limit has been reached."
        )
    cookies = {c.name: c.value for c in jar}
    return {
        "direct_url": urllib.parse.urljoin(page_url, location),
        "cookies": cookies,
        "user_agent": BROWSER_UA,
    }
