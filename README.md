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
  <b>Paste a pile of links, get one tidy folder.</b><br>
  Vireo downloads a whole batch at once and sorts it into a subfolder it creates from the file names.<br>
  Links behind a Cloudflare challenge are cleared in a real Chrome, and everything can be pinned<br>
  to one network adapter so a dropped VPN can never fall back to your normal connection.
</p>

## Features

- **One link or a hundred** – paste a single link or a whole list, one per line; the folder name is derived from the file names.
- **Captcha solved for you** – Turnstile is cleared in a hidden Chrome; the window only shows up if a click is needed.
- **Segmented and fast** – up to 16 connections per file, several downloads in parallel.
- **In control** – pause, resume and remove work for a selection or for everything, with live progress, speed and host.
- **Verified** – every finished file is checked for the right size and gets a SHA-256. Paste the checksums from the release page and a mismatch is reported as an error (with **Copy SHA-256** in the context menu). Files that are already in the folder are checked the same way and only skipped when they pass.
- **Locked to your adapter** – the adapter dropdown sits right in the toolbar. It is on the safe side by default: without a selected adapter **nothing is downloaded at all**, and if the chosen adapter disappears every transfer stops instead of falling back to the default route – no IP leak.
- **Retry failed** – the button at the bottom queues every file that ended in an error again and downloads it once more.
- **Unpack the parts** – once all parts of a group are done, Vireo offers to unpack the set into one folder using WinRAR (`Rar.exe`/`UnRAR.exe`) on Windows, or `unrar`/`7z` on Linux.

## Screenshots

<p align="center">
  <img src="docs/screenshot-main.png" alt="Main window with a running batch" width="880">
  <br>
  <sub><b>Main window</b> – downloads, groups and folders, with progress, speed, status and host. The adapter sits in the toolbar; the footer retries failed files and unpacks finished parts.</sub>
</p>

| Add links | Settings |
|:--:|:--:|
| <img src="docs/screenshot-add.png" alt="Add links dialog" width="420"> | <img src="docs/screenshot-settings.png" alt="Settings dialog" width="330"> |
| <sub>One link or a whole list – the subfolder is created automatically.</sub> | <sub>Connections, captcha timeout, the adapter and the adapter lock.</sub> |

## Adapter lock

Pick the adapter that should carry the traffic – your VPN interface, for example – either in the
**adapter dropdown in the toolbar** or in **Settings → Network adapter**. The list shows every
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

## Unpacking the parts

When every file of a group is finished, the footer says so and **Extract parts…** becomes active
(older parts are never unpacked half-way). The dialog detects the volume set in the download folder
– `Game.part01.rar …`, the older `Game.rar` + `Game.r00`, or `.001` splits – and unpacks the whole
set into one folder that you can choose. Only the first volume is handed to the extractor.

- **Windows:** WinRAR is used – `Rar.exe` or `UnRAR.exe` from `C:\Program Files\WinRAR` (or from
  `PATH`). Windows' own unpacker often cannot read multi-part RAR sets, so WinRAR is the reliable
  choice here.
- **Linux:** the app looks for `unrar`, `rar`, `7z` or `unar`. None of them ship with Vireo –
  `sudo dnf install unrar` (Fedora) or `sudo apt install unrar` (Debian/Ubuntu) is enough; `p7zip`
  or `unar` work as well.

If no extractor is installed, the dialog says which one is missing instead of failing silently.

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
3. Hit **Start**. Downloads land in `<target folder>/<folder name>`.

## Tests

```bash
python selftest.py                       # environment check
python tests/test_core.py                # folder names, hosts, download core
python tests/test_engine.py              # queue, groups, resume, adapter lock
python tests/test_integrity.py           # checksum parsing and verification
python tests/test_network.py             # adapter binding, solver tunnel, fail-closed
python tests/test_extract.py             # archive parts and extractor command lines
python tests/test_app_flow.py            # dialog → download → filters → persistence
python tests/test_solver_integration.py  # real Chrome against a local fake hoster
```

## Good to know

- Chrome or Chromium is needed for the captcha solver; without it plain downloads still work.
- No torrent support; nothing is unpacked until every part of the group has finished.
- On Linux the extractor has to be installed separately (`unrar`, `rar`, `7z` or `unar`).
- Settings live in `%APPDATA%\Vireo` (Windows) and `~/.config/vireo` (Linux).
- A wrong size or a wrong checksum makes the download fail instead of appearing as done – resume it to download the rest.
- A file that is already in the folder is checked by size and checksum before it is skipped; if the check fails, it is downloaded again.
- Only download content you have the rights to.

## Credits

Solver, host detection and segmented downloader are adapted from SilverSpoon (GPL-3.0).
Licensed under **GPL-3.0-or-later** – see [LICENSE](LICENSE).
