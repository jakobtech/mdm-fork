"""Host-Erkennung und Auflösen von Download-Seiten.

Übernommen/angepasst aus SilverSpoon (billysams21/SilverSpoon), GPL-3.0.
Bewusst ohne Qt-Abhängigkeit, damit es headless testbar bleibt.

Drei Klassen von Links:

* ``resolver`` – Cloudflare/Turnstile-Seite, braucht den Browser-Solver
  (fuckingfast.co, datanodes.to, bzzhr.to).
* ``form``     – Countdown + Formular-Post auf der Seite, kein Browser nötig
  (filekeeper.net).
* ``direct``   – alles andere: ganz normaler HTTP-Download.
"""

from __future__ import annotations

import html
import http.cookiejar
import re
import time
import urllib.error
import urllib.parse
import urllib.request

# Hosts, die der Turnstile-Solver (solver.py) auflöst.
RESOLVER_HOSTS = ("fuckingfast.co", "datanodes.to", "bzzhr.to")

# Solver-Hosts, deren Ergebnis ohne Browser-Cookies direkt ladbar ist.
DIRECT_AFTER_SOLVE_HOSTS = ("bzzhr.to",)

# Hosts mit Countdown + Formular (op=download2).
FORM_HOSTS = ("filekeeper.net",)

_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"
)


class ResolveError(Exception):
    """Eine Download-Seite ließ sich nicht in einen direkten Link umwandeln."""


def _host_matches(link: str, hosts) -> bool:
    try:
        host = urllib.parse.urlparse(link).hostname or ""
    except Exception:
        return False
    if host.startswith("www."):
        host = host[4:]
    return any(host == h or host.endswith("." + h) for h in hosts)


def host_of(link: str) -> str:
    """Anzeigename des Hosts (ohne www., ohne Port)."""
    try:
        host = urllib.parse.urlparse(link).hostname or ""
    except Exception:
        return ""
    return host[4:] if host.startswith("www.") else host


def needs_resolution(link: str) -> bool:
    return _host_matches(link, RESOLVER_HOSTS)


def needs_form_resolution(link: str) -> bool:
    return _host_matches(link, FORM_HOSTS)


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
    """Dateiname aus einem Content-Disposition-Header (RFC 6266/5987)."""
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
    """Lokaler Dateiname für einen Link.

    FuckingFast-Links tragen den Namen im Fragment (``.../id#name.rar``),
    sonst wird das letzte Pfadsegment genommen (ohne Query, damit signierte
    URLs keine unbrauchbaren Namen erzeugen).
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
    """data-* Attribute des #download-countdown-Elements der Seite."""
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
    """Direkten Download-Link für einen FileKeeper-artigen Link holen.

    Seite öffnen, Countdown abwarten, dann dasselbe Formular absenden, das der
    "Free download"-Knopf absendet (op=download2) und das Redirect-Ziel
    zurückgeben. Rückgabe wie beim Solver: dict mit direct_url/cookies/user_agent.
    """
    should_stop = should_stop or (lambda: False)
    on_wait = on_wait or (lambda seconds: None)

    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    headers = {"User-Agent": BROWSER_UA}

    with opener.open(urllib.request.Request(link, headers=headers), timeout=timeout) as r:
        page_url = r.geturl()
        page = r.read().decode("utf-8", "replace")

    info = parse_countdown(page)
    if not info.get("code"):
        raise ResolveError(
            "Die Dateiseite hat keinen Download-Knopf. Die Datei wurde evtl. entfernt "
            "oder das Seitenlayout hat sich geändert."
        )
    if info.get("has-captcha") == "true":
        raise ResolveError("Der Host verlangt für diese Datei ein CAPTCHA, das nicht automatisch lösbar ist.")
    if info.get("has-password") == "true":
        raise ResolveError("Diese Datei ist passwortgeschützt.")

    try:
        countdown = int(info.get("countdown") or 0)
    except ValueError:
        countdown = 0
    if countdown > 0:
        on_wait(countdown)
        end = time.monotonic() + countdown + 1
        while time.monotonic() < end:
            if should_stop():
                raise RuntimeError("Abgebrochen.")
            time.sleep(0.25)

    form = urllib.parse.urlencode({
        "op": "download2",
        "id": info["code"],
        "rand": info.get("rand", ""),
        "referer": info.get("referer", ""),
        "method_free": info.get("method") or "Free download",
        "down_direct": "1",
    }).encode()
    poster = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), _NoRedirect)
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
            f"Der Host hat keinen Download-Link geliefert (HTTP {status}). "
            "Die Datei ist evtl. nicht verfügbar oder das Download-Limit erreicht."
        )
    cookies = {c.name: c.value for c in jar}
    return {
        "direct_url": urllib.parse.urljoin(page_url, location),
        "cookies": cookies,
        "user_agent": BROWSER_UA,
    }
