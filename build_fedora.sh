#!/usr/bin/env bash
# Baut eine einzelne ausführbare Datei für Fedora/Linux.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
    python3 -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate

python -m pip install --upgrade pip
pip install -r requirements.txt pyinstaller

pyinstaller --noconfirm --clean --onefile --windowed \
    --name "MDM-Fork" \
    --collect-all nodriver \
    --collect-all curl_cffi \
    main.py

echo
echo "Fertig: $(pwd)/dist/MDM-Fork"
echo "Hinweis: chromium (oder google-chrome) muss installiert sein: sudo dnf install chromium"
