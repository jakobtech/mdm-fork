<p align="center">
  <img src="docs/banner.svg" alt="Vireo – batch downloader with a built-in captcha solver" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12-2f6fed?style=flat-square&logo=python&logoColor=white" alt="Python 3.12">
  <img src="https://img.shields.io/badge/Platforms-Windows%20%7C%20Linux-2f6fed?style=flat-square" alt="Windows and Linux">
  <img src="https://img.shields.io/badge/Solver-Cloudflare%20Turnstile-2f6fed?style=flat-square" alt="Cloudflare Turnstile">
  <img src="https://img.shields.io/badge/Adapter-lock-2f6fed?style=flat-square" alt="Network adapter lock">
  <img src="https://img.shields.io/badge/License-GPL--3.0-2f6fed?style=flat-square" alt="GPL-3.0">
</p>

<p align="center">
  <img src="docs/logo.png" alt="Vireo logo" width="72"><br>
  <b>Paste a pile of links, get one tidy folder.</b><br>
  Vireo downloads a whole batch at once and sorts it into a subfolder it creates from the file names.<br>
  Links behind a Cloudflare challenge are cleared in a real Chrome, and everything can be pinned<br>
  to one network adapter so a dropped VPN can never fall back to your normal connection.
</p>

## Features

- **Two glass themes** – *Aurora* keeps the blue and violet acrylic look, *Mono* strips the chrome down to black and white while keeping what matters readable: running is blue, done green, waiting amber and failed red, and the progress bar takes the same colour. The logo follows the choice. Both themes are drawn entirely by the app, so Windows, macOS and Linux look the same.
- **One link or a hundred** – paste a single link or a whole list, one per line; the folder name is derived from the file names.
- **Captcha solved for you** – Turnstile is cleared in a hidden Chrome; the window only shows up if a click is needed.
- **Segmented and fast** – up to 16 connections per file, several downloads in parallel. With *Adaptive connections* Vireo starts with a few ranges and adds one only while the speed keeps rising, so a host that throttles parallel requests ends up with fewer connections. A speed limit in KB/s applies to the whole app and can be changed while downloads are running.
- **An interruption never starts over** – ranged downloads write straight into their file and keep their progress in `<file>.segments.json`; a pause, a crash or a reboot continue exactly where each range stopped. Single-connection files resume from the byte they reached as long as the host supports ranges.
- **Only when you want it** – a download window (for example 01:00–07:00) pauses everything outside it and picks the queue up again when it opens; a window that crosses midnight works too.
- **Broken files are repaired first** – when a checksum fails on a complete file, Vireo refetches only the zero-filled ranges a dropped connection left behind and checks again before downloading the whole file anew.
- **Speed at a glance** – a live sparkline next to the action buttons shows the last minute of total throughput, so a stalled host is visible without reading the counter.
- **Keyboard and tray** – Shift/Ctrl selects several parts or games, Space pauses or resumes, Delete removes, Ctrl+O opens the folder, Ctrl+R retries failures. The tray icon offers the same controls, a progress tooltip and a notification when a batch finishes or a file fails.
- **One row per game** – a batch shows up as a single row with its own total size and overall progress. Open it to see the single parts; new batches start collapsed.
- **In control** – pause, resume and remove work for a part, a whole game or everything at once. Selecting a game and hitting **Remove** clears all of its parts in one step instead of one by one.
- **Verified** – every finished file is checked for the right size and gets a SHA-256. Paste the checksums from the release page and a mismatch is reported as an error (with **Copy SHA-256** in the context menu). Files that are already in the folder are checked the same way and only skipped when they pass.
- **Locked to your adapter** – the adapter dropdown sits right in the header. It is on the safe side by default: without a selected adapter **nothing is downloaded at all**, and if the chosen adapter disappears every transfer stops instead of falling back to the default route – no IP leak.
- **Retry failed** – the button above the list queues every file that ended in an error again and downloads it once more.
- **Retry on error** – switch it on in the settings and a failed file is queued again by itself: the pause starts at 5 s, grows to 60 s and it keeps trying until the download works.
- **Shut down when finished** – tick it in the settings and the PC powers itself off once the last file is done: a window counts down from 60 s and can still be cancelled. Works on Windows (`shutdown /s`) and Linux (`systemctl poweroff`). A paused, retrying or failed file keeps the computer on.

## Screenshots

<p align="center">
  <img src="docs/screenshot-main.png" alt="Main window with a running batch" width="880">
  <br>
  <sub><b>Main window</b> – one row per game, its parts opened up underneath, each with progress, speed, status and host. The adapter sits in the header; <b>Retry failed</b> sits above the list.</sub>
</p>

<p align="center">
  <img src="docs/screenshot-main-mono.png" alt="Main window in the black and white theme" width="880">
  <br>
  <sub><b>Mono theme</b> – the same glass panels, stripped down to black and white. Picked under Settings → Theme.</sub>
</p>

| Add links | Settings |
|:--:|:--:|
| <img src="docs/screenshot-add.png" alt="Add links dialog" width="420"> | <img src="docs/screenshot-settings.png" alt="Settings dialog" width="330"> |
| <sub>One link or a whole list – the subfolder is created automatically.</sub> | <sub>Theme, speed and connections, captcha, schedule, notifications, tray, the adapter and the adapter lock.</sub> |

## Adapter lock

Pick the adapter that should carry the traffic – your VPN interface, for example – either in the
**adapter dropdown in the header** or in **Settings → Network adapter**. The list shows every
interface found on the machine; you can also type a local IP address. From then on:

- HTTP downloads, size probes and the page resolver bind their sockets to the adapter's address.
- The solver's Chrome cannot bind a socket itself, so it is pointed at a small local tunnel that
  binds every connection for it (QUIC and non-proxied WebRTC are switched off as well).
- If the adapter is gone – VPN dropped, cable pulled – the bind fails and every job stops with
  *“Network adapter … is not available … nothing is sent to avoid an IP leak.”*
  Nothing falls back to the default route.
- The status bar shows which adapter is in use, in green while it is up and in red when it vanished.

**On by default:** the switch *“Never download without a selected adapter”* is enabled out of the
box. While no adapter is selected, every job stops with
*“No network adapter selected – nothing is downloaded”*, so a forgotten selection cannot leak your
real IP address over the default route. The switch can be turned off in the settings if you really
want to download unbound.

**What the binding covers**

- Every download connection (segmented and single), every size probe and the page resolver, als
  after redirects.
- The solver's Chrome, through the tunnel – including its cookies and the direct link it returns.
- Changing the adapter (or clearing it) while files are running pauses them first, so no job can
  open a new connection over a route you did not pick. Press **Start** to carry on with the new
  adapter.
- The solver browser is restarted when the adapter changes; it never keeps an old proxy (or none)
  from an earlier setting.

**What it does not cover:** the DNS lookup. Host names are resolved by the system resolver before
a socket is bound, and that resolver may ask your router over the normal connection. A full-tunnel
VPN that pushes its own DNS server (for example `DNS = 10.2.0.1` in a WireGuard config) keeps those
queries inside the tunnel; with a split tunnel your provider can still see which hosts you contact
even though no download byte ever leaves the tunnel. If that matters for you, use a full tunnel.

## Quick start

**Windows**

```bat
py -3 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

**Fedora**

```bash
sudo dnf install python3 python3-pip chromium
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

**No Python at hand?** Open the **Actions** tab, pick the latest successful run and download the
`Vireo-Windows` or `Vireo-Linux` artifact – nothing to install.

**Build it yourself**

- Windows: `build_windows.bat` → `dist\Vireo.exe`
- Fedora: `chmod +x build_fedora.sh && ./build_fedora.sh` → `dist/Vireo`
- Both are built by GitHub Actions on every push.

## How to use

1. Click **Add links** and paste your links – a single one, or as many as you like, one per line.
   The folder name is suggested from the file names. If the release page lists checksums,
   paste those lines into the same box (`sha256:…` or `sha256sum` output) – each file is
   compared against them once it is downloaded.
2. Pick the target folder and confirm.
3. Hit **Start**. Downloads land in `<target folder>/<folder name>`. Each batch is one row –
   click it to open its parts.

## Tests

```bash
python selftest.py                       # environment check
python tests/test_core.py                # folder names, hosts, download core
python tests/test_engine.py              # queue, groups, resume, adapter lock
python tests/test_integrity.py           # checksum parsing and verification
python tests/test_network.py             # adapter binding, solver tunnel, fail-closed
python tests/test_app_flow.py            # dialog → download → filters → persistence
python tests/test_solver_integration.py  # real Chrome against a local fake hoster
```

## Good to know

- Chrome or Chromium is needed for the captcha solver; without it plain downloads still work.
- No torrent support.
- Settings live in `%APPDATA%\Vireo` (Windows) and `~/.config/vireo` (Linux).
- A wrong size or a wrong checksum makes the download fail instead of appearing as done – resume it to download the rest. A complete but corrupt file is first repaired block by block and only downloaded again when that does not fix the checksum.
- A paused or interrupted download keeps its `.segments.json` next to the file; that is what lets it continue instead of starting over. Removing the download can delete both files.
- A file that is already in the folder is checked by size and checksum before it is skipped; if the check fails, it is downloaded again.
- “Shut down when every download has finished” only fires when nothing is left: a paused, queued, retrying or failed file keeps the PC on.
- Only download content you have the rights to.

## Credits

Solver, host detection and segmented downloader are adapted from SilverSpoon (GPL-3.0).
Licensed under **GPL-3.0-or-later** – see [LICENSE](LICENSE).
