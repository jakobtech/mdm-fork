#!/usr/bin/env python3
"""Entry point of Vireo (batch downloader with a captcha solver)."""

from __future__ import annotations

import logging
import sys

from PyQt6.QtWidgets import QApplication

from vireo import APP_NAME, VERSION
from vireo.store import Settings
from vireo.ui.mainwindow import MainWindow
from vireo.ui.theme import stylesheet, theme_for


def _report_startup_error(error: BaseException) -> None:
    """Make startup errors visible – the EXE runs without a console."""
    import traceback

    from vireo.store import config_dir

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
            None, f"{APP_NAME} could not start",
            details[-1500:] + (f"\n\nLog: {log_path}" if log_path else ""))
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
    settings = Settings.load()
    app.setStyleSheet(stylesheet(theme_for(settings.theme)))

    try:
        window = MainWindow(settings)
    except Exception as error:  # noqa: BLE001 - make EXE startup errors visible
        _report_startup_error(error)
        return 1
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
