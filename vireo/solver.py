"""Automatic Cloudflare Turnstile / CAPTCHA solver for file hosts.

Adapted from SilverSpoon (billysams21/SilverSpoon), GPL-3.0.
Uses a real (normally invisible) Chromium through nodriver, solves the
Turnstile challenge and fetches the direct download link.

Three page flows are supported, picked by :func:`providers.resolver_variant`:

* ``token`` – Turnstile token in the page, then ``POST /f/<id>/go`` with
  ``HX-Request`` headers; the response carries the link in ``HX-Redirect``.
* ``steps`` – multi-step: "Continue to Download" -> Turnstile -> countdown ->
  "Start Download", the response is JSON with ``url``.
* ``htmx``  – Cloudflare "Just a moment" page, then an htmx GET on the
  download button, which leads to the file via ``HX-Redirect``. Uploads that
  are only served with a matching referrer are reopened with the partner page
  as referrer.

If the challenge does not pass on its own, the browser window is revealed so
you can click once – just like SilverSpoon.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import shutil
import sys
import tempfile
import threading
import urllib.parse

from . import network, providers

logger = logging.getLogger(__name__)

try:
    import nodriver
    import nodriver.cdp as cdp
except Exception:  # pragma: no cover - the solver is optional
    nodriver = None
    cdp = None


def find_browsers() -> list[str]:
    """Find a bundled Chromium, a Playwright Chromium or a system browser."""
    app_dir = (
        os.path.dirname(os.path.abspath(sys.executable))
        if getattr(sys, "frozen", False)
        else os.path.dirname(os.path.abspath(__file__))
    )
    exe = "chrome.exe" if sys.platform == "win32" else "chrome"
    candidates: list[str] = []

    bundled = os.path.join(app_dir, "browser", exe)
    if os.path.isfile(bundled):
        candidates.append(bundled)

    la = os.environ.get("LOCALAPPDATA", "")
    pf = os.environ.get("PROGRAMFILES", "")
    pf86 = os.environ.get("PROGRAMFILES(X86)", "")

    playwright_roots = [
        (os.path.join(la, "ms-playwright"), "chrome-win64", "chrome.exe"),
        *((os.path.expanduser("~/.cache/ms-playwright"), sub, "chrome")
          for sub in ("chrome-linux64", "chrome-linux-arm64", "chrome-linux")),
    ]
    for root, sub, name in playwright_roots:
        if not os.path.isdir(root):
            continue
        for entry in sorted(os.listdir(root), reverse=True):
            if entry.startswith("chromium-") and not entry.startswith("chromium_headless"):
                path = os.path.join(root, entry, sub, name)
                if os.path.isfile(path):
                    candidates.append(path)

    system_paths = [
        os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(pf86, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(la, "Google", "Chrome", "Application", "chrome.exe"),
        shutil.which("chrome"),
        os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(la, "Microsoft", "Edge", "Application", "msedge.exe"),
        shutil.which("msedge"),
        *(shutil.which(n) for n in (
            "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
            "brave-browser", "microsoft-edge", "microsoft-edge-stable",
        )),
        "/usr/bin/chromium", "/usr/bin/chromium-browser", "/snap/bin/chromium",
    ]
    for path in system_paths:
        if path and os.path.isfile(path) and path not in candidates:
            candidates.append(path)
    return candidates


class SolverUnavailable(RuntimeError):
    pass


class TurnstileSolver:
    MAX_ATTEMPTS = 2
    USER_SOLVE_TIME = 90

    def __init__(self, profile_dir: str | None = None, timeout: int = 15, show_window: bool = False):
        self.TOKEN_TIMEOUT = timeout
        self.show_window = show_window
        self._notify = None
        self._revealed = False
        self._profile_dir = profile_dir or os.path.join(tempfile.gettempdir(), "vireo_browser_profile")
        self._loop = None
        self._loop_thread = None
        self._browser = None
        self._tab = None
        self._proxy: str | None = None
        self._browser_lock = None
        self._user_agent = None
        self._cookies = None
        self._stop_requested = False
        self._init_lock = threading.Lock()

    # -- Async bridge -------------------------------------------------------
    def _ensure_loop(self) -> None:
        with self._init_lock:
            if self._loop is not None:
                return
            ready = threading.Event()

            def _run_loop():
                self._loop = asyncio.new_event_loop()
                asyncio.set_event_loop(self._loop)
                self._browser_lock = asyncio.Lock()
                ready.set()
                self._loop.run_forever()

            self._loop_thread = threading.Thread(
                target=_run_loop, name="TurnstileSolver-AsyncLoop", daemon=True)
            self._loop_thread.start()
            ready.wait(timeout=5)

    def _submit(self, coro):
        self._ensure_loop()
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result()

    # -- Browser ------------------------------------------------------------
    async def _close_browser(self) -> None:
        if self._browser:
            try:
                result = self._browser.stop()
                if inspect.isawaitable(result):
                    await asyncio.wait_for(result, timeout=3.0)
            except Exception as e:
                logger.warning("Solver: could not shut the browser down cleanly: %s", e)
            self._browser = None
            self._tab = None
            self._proxy = None

    async def _ensure_browser(self) -> None:
        if nodriver is None:
            raise SolverUnavailable(
                "The captcha solver needs the 'nodriver' package. "
                "Please run 'pip install -r requirements.txt'.")
        # Resolve the tunnel first: if the adapter is gone this raises, so no
        # browser is ever started without the binding in place.
        proxy = network.proxy_url()
        if self._browser is not None:
            if self._proxy == proxy:
                return
            # The binding changed while the browser was open. It would keep
            # using the old proxy – or, worse, none at all – so start over.
            logger.info("Solver: the adapter changed, restarting the browser")
            await self._close_browser()
        candidates = find_browsers()
        if not candidates:
            raise SolverUnavailable(
                "No Chrome/Chromium found. Please install Chrome or Chromium "
                "(Fedora: 'sudo dnf install chromium'; Windows: Google Chrome).")
        os.makedirs(self._profile_dir, exist_ok=True)
        last_err = None
        for browser_path in candidates:
            try:
                logger.info("Solver: starting browser %s", browser_path)
                self._browser = await nodriver.start(
                    headless=False,
                    browser_executable_path=browser_path,
                    user_data_dir=self._profile_dir,
                    sandbox=False,
                    browser_args=self._browser_args(proxy),
                )
                self._tab = await self._browser.get("about:blank")
                await self._tab.send(cdp.page.add_script_to_evaluate_on_new_document(
                    """(() => {
                        Object.defineProperty(window, 'open', {
                            configurable: true, writable: false, value: () => null,
                        });
                        const blockBlank = e => {
                            const el = e.target?.closest?.('a[target="_blank"], form[target="_blank"]');
                            if (el) { el.target = '_self'; e.preventDefault(); }
                        };
                        document.addEventListener('click', blockBlank, true);
                        document.addEventListener('auxclick', blockBlank, true);
                        const origAnchorClick = HTMLAnchorElement.prototype.click;
                        HTMLAnchorElement.prototype.click = function () {
                            if (this.target === '_blank') this.target = '_self';
                            return origAnchorClick.call(this);
                        };
                        const origFormSubmit = HTMLFormElement.prototype.submit;
                        HTMLFormElement.prototype.submit = function () {
                            if (this.target === '_blank') this.target = '_self';
                            return origFormSubmit.call(this);
                        };
                        new MutationObserver(records => {
                            for (const r of records)
                                for (const n of r.addedNodes)
                                    if (n.nodeType === 1 && n.getAttribute?.('target') === '_blank')
                                        n.setAttribute('target', '_self');
                        }).observe(document, {childList: true, subtree: true});
                    })();"""
                ))
                self._proxy = proxy
                logger.info("Solver: browser ready, popups blocked")
                return
            except Exception as e:
                last_err = e
                logger.warning("Solver: %s failed to start: %s", browser_path, e)
                self._browser = None
                self._proxy = None
        raise SolverUnavailable(f"Could not start any browser. Last error: {last_err}")

    def _browser_args(self, proxy: str | None = None) -> list[str]:
        """Chrome flags; with a bound adapter all traffic goes through it."""
        if proxy is None:
            proxy = network.proxy_url()
        args = [
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-restore-session-state",
            # No lookups or background requests of Chrome's own: they would
            # not go through the tunnel.
            "--disable-background-networking",
            "--dns-prefetch-disable",
            "--window-size=500,550",
            "--window-position=50,50" if self.show_window
            else "--window-position=-32000,-32000",
            "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding",
            "--disable-background-timer-throttling",
        ]
        if proxy:
            # Chrome cannot bind a socket itself, so the local tunnel does it.
            # QUIC, WebRTC over UDP and every other direct path would bypass
            # the proxy, so they are switched off.
            args += [
                f"--proxy-server={proxy}",
                "--disable-quic",
                "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            ]
        return args

    async def _navigate(self, link: str, referrer: str | None = None):
        if self._tab is None:
            self._tab = await self._browser.get("about:blank")
        tab = self._tab
        try:
            if referrer:
                await asyncio.wait_for(tab.send(cdp.page.navigate(url=link, referrer=referrer)), timeout=15.0)
            else:
                await asyncio.wait_for(tab.get(link), timeout=15.0)
            await asyncio.sleep(2)
        except Exception as e:
            logger.warning("Solver: navigation failed (%s)", e)
            self._tab = None
            raise RuntimeError("Navigation in the solver browser failed.")

        try:
            page_url = await asyncio.wait_for(
                tab.evaluate("JSON.stringify(location.href)", return_by_value=True), timeout=5.0)
            page_url = json.loads(page_url) if isinstance(page_url, str) else str(page_url)
        except Exception:
            page_url = ""

        if not page_url.startswith(("http://", "https://")):
            logger.warning("Solver: unexpected URL after navigation: %s", page_url)
            self._tab = None
            raise RuntimeError("The solver browser ended up on the wrong page.")
        return tab

    async def _ask_user(self, tab) -> None:
        if self._revealed:
            return
        self._revealed = True
        try:
            if not self.show_window:
                await tab.set_window_state(left=50, top=50, width=500, height=550, state="normal")
            await tab.bring_to_front()
        except Exception as e:
            logger.warning("Solver: could not show the window: %s", e)
        if self._notify:
            self._notify(True)

    async def _user_done(self, tab) -> None:
        if not self._revealed:
            return
        self._revealed = False
        try:
            if not self.show_window:
                await tab.set_window_state(left=-32000, top=-32000, width=500, height=550, state="normal")
        except Exception as e:
            logger.warning("Solver: could not hide the window: %s", e)
        if self._notify:
            self._notify(False)

    # -- Flow 1: Turnstile token + POST ------------------------------------
    async def _resolve_token_post(self, link: str, tab) -> str:
        file_id = link.split("/")[-1].split("#")[0]
        challenge_state = await tab.evaluate(
            "JSON.stringify({token:window.turnstileToken||"
            "document.querySelector('[name=\"cf-turnstile-response\"]')?.value||'',"
            "hasWidget:!!(document.querySelector('.cf-turnstile')||"
            "document.querySelector('[name=\"cf-turnstile-response\"]')||"
            "document.querySelector('iframe[src*=\"turnstile\"]'))})",
            return_by_value=True,
        )
        try:
            challenge_state = json.loads(challenge_state) if isinstance(challenge_state, str) else {}
        except (TypeError, ValueError):
            challenge_state = {}

        token = challenge_state.get("token", "")
        has_widget = bool(challenge_state.get("hasWidget"))

        if has_widget and len(token) <= 20:
            for attempt in range(self.MAX_ATTEMPTS):
                last = attempt == self.MAX_ATTEMPTS - 1
                wait = self.TOKEN_TIMEOUT + (self.USER_SOLVE_TIME if last else 0)
                for i in range(wait):
                    if self._stop_requested:
                        raise RuntimeError("Solver aborted.")
                    try:
                        raw = await asyncio.wait_for(tab.evaluate(
                            "JSON.stringify(window.turnstileToken || "
                            "document.querySelector('[name=\"cf-turnstile-response\"]')?.value || null)",
                            return_by_value=True), timeout=2.0)
                    except Exception:
                        raw = None

                    if isinstance(raw, str):
                        try:
                            token = json.loads(raw)
                        except (TypeError, ValueError):
                            token = None
                        if isinstance(token, str) and len(token) > 20:
                            break
                    await asyncio.sleep(1)

                if isinstance(token, str) and len(token) > 20:
                    break
                if not last:
                    self._tab = None
                    tab = await self._navigate(link)
                    await self._ask_user(tab)
                    await asyncio.sleep(3)

            if not isinstance(token, str) or len(token) <= 20:
                waited = self.TOKEN_TIMEOUT * self.MAX_ATTEMPTS + self.USER_SOLVE_TIME
                raise RuntimeError(
                    f"Cloudflare Turnstile was not solved after {waited} seconds. "
                    "The IP may be flagged or the challenge in the window was not completed.")
            await self._user_done(tab)

        fetch_js = (
            "(async()=>{const r=await fetch('/f/" + file_id + "/go',"
            "{method:'POST',headers:{'HX-Request':'true','HX-Target':'',"
            "'HX-Current-URL':'" + link + "','Referer':'" + link + "'},"
            "body:new URLSearchParams({'cf-turnstile-response':window.turnstileToken||"
            "document.querySelector('[name=\"cf-turnstile-response\"]')?.value||''})});"
            "const h=r.headers.get('Hx-Redirect')||r.headers.get('hx-redirect');"
            "const t=await r.text();"
            "return JSON.stringify({status:r.status,hxRedirect:h,"
            "bodyLen:t.length,bodyHead:t.substring(0,200)});})()"
        )
        raw = await tab.evaluate(fetch_js, await_promise=True, return_by_value=True)
        if isinstance(raw, dict):
            result = raw
        elif isinstance(raw, str):
            try:
                result = json.loads(raw)
            except Exception:
                result = json.loads(raw.replace("\\'", "'").replace('\\"', '"'))
        else:
            raise RuntimeError(f"Unexpected result from the solver: {type(raw)}")

        status = result.get("status")
        direct_url = result.get("hxRedirect")
        if status != 200 or not direct_url:
            raise RuntimeError(
                f"Could not determine the direct link. POST /go returned HTTP {status}. "
                f"Response: {result.get('bodyHead', '')}")
        return direct_url

    # -- Flow 2: button steps + JSON ---------------------------------------
    _MULTI_STEP_JS = """
        JSON.stringify((() => {
            if (!window.__fh_hooked) {
                window.__fh_hooked = true;
                window.__fh_direct_url = null;
                const origFetch = window.fetch;
                window.fetch = async function(...args) {
                    const resp = await origFetch.apply(this, args);
                    try {
                        const data = await resp.clone().json();
                        if (data && data.url) {
                            window.__fh_direct_url = decodeURIComponent(data.url);
                            return new Response('{}', {status: 200, headers: {'Content-Type': 'application/json'}});
                        }
                    } catch (e) {}
                    return resp;
                };
            }
            if (window.__fh_direct_url) {
                return {url: window.__fh_direct_url};
            }
            const links = Array.from(document.querySelectorAll('a')).map(a => a.href).filter(h => h && (h.includes('dlproxy') || h.includes('.rar') || (h.includes(':8080') && !h.startsWith(location.origin + '/app'))));
            if (links.length) {
                return {url: links[0]};
            }
            const hasCaptcha = !!document.querySelector('.cf-turnstile, iframe[src*="turnstile"]');
            const btns = Array.from(document.querySelectorAll('button, input[type="submit"]'));
            for (const b of btns) {
                const txt = (b.innerText || b.value || '').trim().split('\\n')[0].trim();
                if (!/^(Continue to Download|Free Download|Start Download)/i.test(txt)) continue;
                if (b.disabled || !b.offsetParent || Date.now() - (+b.dataset.fhClicked || 0) < 5000) {
                    return {waiting: txt, hasCaptcha};
                }
                b.dataset.fhClicked = Date.now();
                b.scrollIntoView({behavior: 'instant', block: 'center'});
                b.click();
                return {clicked: txt, hasCaptcha};
            }
            return {hasCaptcha};
        })())
    """

    async def _resolve_multi_step(self, link: str, tab) -> str:
        direct_url = None
        page_host = providers.host_of(link)

        def on_network_response(event):
            nonlocal direct_url
            url = event.response.url
            if any(k in url for k in ("dlproxy", "/d/", ".rar")) \
                    and providers.host_of(url) not in (page_host, ""):
                direct_url = url

        tab.add_handler(cdp.network.ResponseReceived, on_network_response)
        await tab.send(cdp.network.enable())

        reveal_after = max(10, self.TOKEN_TIMEOUT)
        captcha_timeout = reveal_after + self.USER_SOLVE_TIME
        deadline = asyncio.get_running_loop().time() + max(30, self.TOKEN_TIMEOUT + 15) + 45
        captcha_since = None
        state = {}
        while not direct_url:
            if self._stop_requested:
                raise RuntimeError("Solver aborted.")
            now = asyncio.get_running_loop().time()
            if now > deadline:
                break
            await asyncio.sleep(1)
            try:
                state = json.loads(await tab.evaluate(self._MULTI_STEP_JS)) or {}
            except Exception:
                continue  # in the middle of a navigation
            if state.get("url"):
                direct_url = state["url"]
                break
            if state.get("hasCaptcha") and not (state.get("clicked") or state.get("waiting")):
                captcha_since = captcha_since or now
                if now - captcha_since > reveal_after and not self._revealed:
                    await self._ask_user(tab)
                    deadline += self.USER_SOLVE_TIME
                if now - captcha_since > captcha_timeout:
                    raise RuntimeError(
                        f"The file host's Turnstile was not solved after {captcha_timeout} seconds.")
            else:
                captcha_since = None
                await self._user_done(tab)

        if not direct_url:
            raise RuntimeError(
                "The file host did not return a direct download link "
                f"(last step: {state.get('clicked') or state.get('waiting') or 'no download button'}).")
        return direct_url

    # -- Flow 3: htmx button + HX-Redirect ---------------------------------
    _HTMX_STATE_JS = """
        JSON.stringify((() => {
            const btn = document.querySelector('a.download-btn[hx-get]');
            return {
                origin: location.origin,
                href: btn ? btn.getAttribute('hx-get') : null,
                challenge: !btn && (/just a moment/i.test(document.title)
                    || !!document.querySelector('iframe[src*="challenges.cloudflare.com"], [name="cf-turnstile-response"]')),
            };
        })())
    """

    async def _resolve_htmx(self, link: str, tab) -> str:
        reveal_after = max(10, self.TOKEN_TIMEOUT)
        challenge_timeout = reveal_after + self.USER_SOLVE_TIME
        loop = asyncio.get_running_loop()
        start = loop.time()
        challenge_since = None
        href = None
        partner = None
        parsed = urllib.parse.urlparse(link)
        link_origin = f"{parsed.scheme}://{parsed.netloc}"
        while href is None:
            if self._stop_requested:
                raise RuntimeError("Solver aborted.")
            await asyncio.sleep(1)
            now = loop.time()
            try:
                state = json.loads(await tab.evaluate(self._HTMX_STATE_JS)) or {}
            except Exception:
                continue
            if state.get("href"):
                href = state["href"]
                break
            if state.get("origin") and state["origin"] != link_origin:
                if partner:
                    raise RuntimeError(
                        f"The file host keeps sending the browser to {state.get('origin')} "
                        "instead of the file page.")
                partner = state["origin"] + "/"
                tab = await self._navigate(link, referrer=partner)
                start, challenge_since = loop.time(), None
                continue
            if state.get("challenge"):
                challenge_since = challenge_since or now
                if now - challenge_since > reveal_after and not self._revealed:
                    await self._ask_user(tab)
                if now - challenge_since > challenge_timeout:
                    raise RuntimeError(
                        f"The Cloudflare challenge was not solved after {challenge_timeout} seconds.")
            elif now - start > 30:
                raise RuntimeError(
                    "The file page has no download button. The file may have been removed "
                    "or the page layout changed.")
        await self._user_done(tab)

        raw = await tab.evaluate(
            "(async () => { const r = await fetch(" + json.dumps(href) + ", {headers: "
            "{'HX-Request': 'true', 'HX-Current-URL': location.href}, redirect: 'manual'});"
            " return JSON.stringify({status: r.status, hx: r.headers.get('HX-Redirect')}); })()",
            await_promise=True, return_by_value=True,
        )
        result = json.loads(raw) if isinstance(raw, str) else (raw or {})
        if not result.get("hx"):
            raise RuntimeError(
                f"The file host did not return a download link (HTTP {result.get('status')}). "
                "The link expired or the file is not available.")
        return urllib.parse.urljoin(link, result["hx"])

    # -- Public API ---------------------------------------------------------
    async def _resolve_direct_link_async(self, link: str, notify=None) -> dict:
        async with self._browser_lock:
            self._notify, self._revealed = notify, False
            await self._ensure_browser()
            try:
                tab = await self._navigate(link)
            except Exception:
                await self._close_browser()
                await self._ensure_browser()
                tab = await self._navigate(link)

            await asyncio.sleep(2)
            try:
                resolvers = {
                    "token": self._resolve_token_post,
                    "steps": self._resolve_multi_step,
                    "htmx": self._resolve_htmx,
                }
                variant = providers.resolver_variant(link) or "token"
                direct_url = await resolvers[variant](link, tab)
            finally:
                if self._revealed and self._tab is not None:
                    await self._user_done(self._tab)
                self._notify, self._revealed = None, False

            ua_raw = await tab.evaluate("JSON.stringify(navigator.userAgent)", return_by_value=True)
            user_agent = json.loads(ua_raw) if isinstance(ua_raw, str) else str(ua_raw)
            raw_cookies = await self._browser.cookies.get_all()
            self._cookies = {c.name: c.value for c in raw_cookies}
            self._user_agent = user_agent

            try:
                await self._tab.get("about:blank")
            except Exception:
                pass
            return {"direct_url": direct_url, "cookies": self._cookies, "user_agent": user_agent}

    async def _resolve_with_cleanup(self, link: str, notify=None) -> dict:
        try:
            return await self._resolve_direct_link_async(link, notify)
        except Exception:
            async with self._browser_lock:
                await self._close_browser()
            raise

    def get_direct_link(self, link: str, notify=None, timeout: int | None = None) -> dict:
        """Resolve a link; blocks. ``notify(True/False)`` reports when the window
        is revealed for a manual click and when it is hidden again."""
        if timeout:
            self.TOKEN_TIMEOUT = timeout
        self._stop_requested = False
        return self._submit(self._resolve_with_cleanup(link, notify))

    @property
    def user_agent(self):
        return self._user_agent

    @property
    def cookies(self):
        return self._cookies or {}

    def stop(self) -> None:
        """Stop the solver without letting the app hang (even mid-solve).

        ``_close_browser`` needs the browser lock, which the running resolve
        currently holds. It notices the ``_stop_requested`` flag within a
        second and stops – so a short timeout is enough instead of waiting
        forever.
        """
        self._stop_requested = True
        loop = self._loop
        try:
            if self._browser is not None and loop is not None and loop.is_running():
                future = asyncio.run_coroutine_threadsafe(self._close_browser(), loop)
                try:
                    future.result(timeout=3)
                except Exception:
                    future.cancel()
        except Exception:
            pass
        self._browser = None
        self._tab = None
        if loop is not None and loop.is_running():
            try:
                loop.call_soon_threadsafe(loop.stop)
            except Exception:
                pass
        self._loop = None
