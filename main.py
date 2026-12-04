#!/usr/bin/env python3
"""Startpunkt des MDM-Fork (Batch-Downloader mit Captcha-Löser)."""

from __future__ import annotations

import logging
import sys

from PyQt6.QtWidgets import QApplication

from mdmfork import APP_NAME, VERSION
from mdmfork.store import Settings
from mdmfork.ui.mainwindow import MainWindow
from mdmfork.ui.theme import STYLESHEET


def _report_startup_error(error: BaseException) -> None:
    """Startfehler sichtbar machen – die EXE läuft ohne Konsole."""
    import traceback

    from mdmfork.store import config_dir

    details = "".join(traceback.format_exception(error))
    log_path = None
    try:
        log_path = config_dir() / "error.log"
        log_path.write_text(details, encoding="utf-8")
    except OSError:
        pass
    try:
        from PyQt6.QtWidgets import QMessageBox

        QMessageBox.critical(
            None, f"{APP_NAME} konnte nicht starten",
            details[-1500:] + (f"\n\nProtokoll: {log_path}" if log_path else ""))
    except Exception:
        print(details, file=sys.stderr)


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(VERSION)
    app.setStyleSheet(STYLESHEET)

    try:
        window = MainWindow(Settings.load())
    except Exception as error:  # noqa: BLE001 - Startfehler der EXE sichtbar machen
        _report_startup_error(error)
        return 1
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
