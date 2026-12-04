# MDM Fork – Batch-Downloader mit Captcha-Löser

Ein eigener Fork im Look von **Mister Download Manager** (`anefzaoui/misterdownloadmanager`),
mit der Host- und Solver-Logik aus **SilverSpoon** (`billysams21/SilverSpoon`).

Kurz gesagt: Viele Links auf einmal einfügen → ein Unterordner wird automatisch
angelegt → alles landet gemeinsam darin. Links von `fuckingfast.co`, `datanodes.to`
und `bzzhr.to` gehen automatisch durch den eingebauten Cloudflare-Turnstile-Löser.

## Funktionen

- **Batch-Import:** beliebig viele Links einfügen (eine Zeile pro Link, auch ganze
  Textblöcke). Doppelte Links werden entfernt.
- **Automatischer Unterordner:** Der Ordnername wird aus den Dateinamen gebildet.
  `MeinSpiel.part01.rar`, `MeinSpiel.part02.rar` … → Ordner `MeinSpiel`.
  Der Name ist im Dialog änderbar; existiert der Ordner schon, wird
  `MeinSpiel (2)` verwendet. Ohne Unterordner-Option landet alles direkt im Zielordner.
- **Captcha-Löser (aus SilverSpoon):** Cloudflare Turnstile wird in einem
  unsichtbaren Chromium gelöst. Erst wenn eine Prüfung wirklich einen Klick
  braucht, wird das Fenster eingeblendet.
- **Host-Spezialisierung:**
  | Host | Vorgehen |
  | --- | --- |
  | `fuckingfast.co` | Turnstile lösen, `POST /f/<id>/go`, Link aus `HX-Redirect` |
  | `datanodes.to` | mehrstufig: „Continue to Download“ → Turnstile → Countdown → „Start Download“ |
  | `bzzhr.to` | Cloudflare-Check, htmx-Download-Knopf, Partner-Referrer falls nötig |
  | `filekeeper.net` | Countdown + Formular-Post, ganz ohne Browser |
  | alle anderen | normaler HTTP-Download |
- **Schnelle Downloads:** segmentiert über mehrere Verbindungen, mit Pause,
  Fortsetzen (auch nach Neustart) und automatischem Fallback auf eine Verbindung.
- **Warteschlange:** bleibt beim Beenden erhalten, Gruppen-Ordner werden in der
  Seitenleiste angezeigt.

## Installation

### Fedora Linux

```bash
sudo dnf install python3 python3-pip chromium
cd mdm-fork
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

Für das fertige Binary (unten) braucht ein **minimales** Fedora zusätzlich die
üblichen Desktop-Bibliotheken – auf einem normalen GNOME-/KDE-System sind sie
schon da:

```bash
sudo dnf install libxkbcommon-x11 xcb-util-errors mesa-libGL fontconfig
```

`chromium` (oder `google-chrome`) wird nur für den Captcha-Löser gebraucht.
Alternativ mit einem Klick bauen: `./build_fedora.sh` → `dist/MDM-Fork`.

### Windows

```bat
py -3 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

EXE bauen: `build_windows.bat` doppelklicken → `dist\MDM-Fork.exe`.
Chrome oder Edge muss installiert sein (für den Solver).

Die EXE wird auf Windows gebaut, weil PyInstaller nicht cross-kompilieren kann.
Wer das nicht selbst machen will: Der GitHub-Actions-Workflow
`.github/workflows/build.yml` baut bei jedem Push automatisch
`MDM-Fork.exe` (Windows) und `MDM-Fork` (Linux) als Artifact.

## Selbsttest

Nach der Installation einmal prüfen, ob alles bereit ist:

```bash
python selftest.py
```

Der Test prüft Abhängigkeiten, Ordnernamen, Host-Erkennung, den Download-Kern
über einen lokalen Testserver und ob sich das Fenster öffnet und zeichnet.
Fehlt Chrome/Chromium, kommt nur eine Warnung: Downloads funktionieren dann,
nur das Captcha-Lösen nicht.

### Alle Tests

```bash
python tests/test_core.py            # Ordnernamen, Hosts, Download-Kern
python tests/test_engine.py          # Warteschlange, Gruppen, Resume
python tests/test_app_flow.py        # Dialog -> Download -> Filter -> Persistenz (ohne Bildschirm)
python tests/test_ui_smoke.py        # Fenster/Dialoge bauen und zeichnen
python selftest.py                   # Kurzcheck der Installation
```

### Captcha-Solver testen

Der Solver lässt sich ohne echten Hoster prüfen (braucht Chrome und openssl):

```bash
python tests/test_solver_integration.py
```

Der Test startet einen echten Chrome, biegt `fuckingfast.co`, `datanodes.to`
und `bzzhr.to` per Host-Mapping auf einen lokalen HTTPS-Server um und prüft
alle drei Solver-Pfade. Danach läuft die ganze Kette: Batch → Solver →
Download in den automatisch angelegten Ordner, wobei der Testserver die Datei
nur mit den Cookies des gelösten Browsers ausliefert. Ohne Display startet
Chrome headless.

## Bedienung

1. **Links hinzufügen** → Links einfügen. Anzahl und Hosts werden live angezeigt,
   der Ordnername automatisch vorgeschlagen.
2. Zielordner wählen, **Hinzufügen**.
3. **Start** – fertig. Pause/Fortsetzen wirken auf die Auswahl oder auf alles.
4. Doppelklick auf eine Zeile öffnet den Gruppen-Ordner.

Einstellungen: Verbindungen pro Download (1–16), parallele Downloads,
Captcha-Zeitlimit und ob das Solver-Fenster von Anfang an sichtbar ist.

## Grenzen

- Captcha-Lösen braucht ein installiertes Chrome/Chromium und Internet.
  Bei geflaggter IP oder geändertem Seitenlayout kann der Solver scheitern –
  dann erscheint das Fenster für einen manuellen Klick.
- Kein Torrent-Support, keine Browser-Extension, kein automatisches Entpacken.
- Getestet wurde (Linux, headless): Batch-Namen, Host-Erkennung, segmentierter
  Download inkl. Resume, Warteschlange/Gruppen-Ordner, die gesamte Oberfläche
  (Fenster, Tabellenzeilen, Dialoge, Filter, Rendering, Persistenz) und der
  Solver end-to-end mit echtem Chrome gegen einen lokalen Fake-Hoster
  (`tests/test_solver_integration.py`). Zusätzlich wurde ein PyInstaller-
  Onefile-Build erzeugt, gestartet und darin der komplette Solver-Test
  ausgeführt.
- Nicht getestet: ein echtes Cloudflare-Turnstile an einem echten Hoster-Link,
  das Einblenden des Solver-Fensters (braucht einen Display), der Lauf auf
  einem echten Windows-/Fedora-Desktop mit Fenstermanager und der
  Windows-Build selbst (PyInstaller kann nicht cross-kompilieren).

## Herkunft und Lizenz

- Oberfläche/Verhalten orientiert sich an Mister Download Manager (GPL-3.0).
- Solver, Host-Erkennung und der segmentierte Downloader sind Portierungen aus
  SilverSpoon (GPL-3.0) – siehe Dateiköpfe in `mdmfork/solver.py`,
  `mdmfork/providers.py` und `mdmfork/segmented.py`.
- Dieses Projekt steht ebenfalls unter der **GPL-3.0-or-later** (siehe `LICENSE`).

Bitte nur Inhalte herunterladen, für die du die nötigen Rechte hast.
