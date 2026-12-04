# MDM Fork – batch downloader with a built-in captcha solver

Paste many links at once and MDM Fork downloads all of them into one subfolder it creates automatically.
Links from `fuckingfast.co`, `datanodes.to` and `bzzhr.to` go through the built-in Cloudflare Turnstile
solver, which runs in a real Chrome; `filekeeper.net` works without a browser.

| Downloads | Add links |
|---|---|
| ![Main window](docs/screenshot-main.webp) | ![Add links](docs/screenshot-add.webp) |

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

**Single executable**

- Windows: `build_windows.bat` → `dist\MDM-Fork.exe`
- Fedora: `chmod +x build_fedora.sh && ./build_fedora.sh` → `dist/MDM-Fork`
- Both are built by GitHub Actions on every push and uploaded as artifacts.

No Python at hand? Open the **Actions** tab, pick the latest run and download the
`MDM-Fork.exe` (Windows) or `MDM-Fork` (Linux) artifact – nothing to install.

## How to use

1. **Add links** – paste one link per line; the folder name is suggested from the file names.
2. Pick the target folder and confirm.
3. **Start** – pause, resume and remove work on the selection or on everything.

## Tests

```bash
python selftest.py                       # environment check
python tests/test_core.py                # folder names, hosts, download core
python tests/test_engine.py              # queue, groups, resume
python tests/test_app_flow.py            # dialog → download → filters → persistence
python tests/test_solver_integration.py  # real Chrome against a local fake hoster
```

## Requirements and limits

- Chrome or Chromium is needed for the captcha solver; without it normal downloads still work.
- No torrent support and no automatic extraction.
- Settings: `%APPDATA%\MDM-Fork` on Windows, `~/.config/mdm-fork` on Linux.
- Only download content you have the rights to.

## Credits and license

- UI inspired by Mister Download Manager; solver, host detection and segmented downloader ported from SilverSpoon.
- GPL-3.0-or-later – see [LICENSE](LICENSE).
