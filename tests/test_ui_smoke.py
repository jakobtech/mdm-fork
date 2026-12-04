"""Smoke test of the user interface without a screen.

Run: QT_QPA_PLATFORM=offscreen python tests/test_ui_smoke.py
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MDM_FORK_HOME", tempfile.mkdtemp(prefix="mdm-fork-test-"))

from PyQt6.QtWidgets import QApplication  # noqa: E402

from mdmfork.store import Settings  # noqa: E402
from mdmfork.ui.theme import STYLESHEET  # noqa: E402
from mdmfork.ui.mainwindow import MainWindow  # noqa: E402
from mdmfork.ui.add_dialog import AddLinksDialog  # noqa: E402


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyleSheet(STYLESHEET)

    settings = Settings.load()
    window = MainWindow(settings)
    window.show()
    assert window.table.columnCount() == 7

    window.engine.add_batch(
        ["https://fuckingfast.co/a#Test.part01.rar", "https://fuckingfast.co/b#Test.part02.rar"],
        tempfile.mkdtemp(prefix="mdm-target-"),
        "Test",
        False,
    )
    app.processEvents()
    assert window.table.rowCount() == 2, window.table.rowCount()
    assert window.table.item(0, 1).text() == "Test"
    assert window.groups.count() == 1

    job_id = window.engine.order[0]
    window.engine.pause(job_id)
    window.engine.remove(job_id)
    app.processEvents()
    assert window.table.rowCount() == 1

    dialog = AddLinksDialog(settings, window)
    dialog.links.setPlainText(
        "https://fuckingfast.co/a#Spiel.part01.rar\nhttps://fuckingfast.co/b#Spiel.part02.rar"
    )
    app.processEvents()
    assert dialog.folder_edit.text() == "Spiel", dialog.folder_edit.text()
    assert "Spiel" in dialog.preview.text()
    urls, base, folder, skip = dialog.values()
    assert len(urls) == 2 and folder == "Spiel"

    window.close()
    print("UI smoke test OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
