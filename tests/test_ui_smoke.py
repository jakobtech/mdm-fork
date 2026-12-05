"""Smoke test of the user interface without a screen.

Run: QT_QPA_PLATFORM=offscreen python tests/test_ui_smoke.py
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("VIREO_HOME", tempfile.mkdtemp(prefix="vireo-test-"))

from PyQt6.QtWidgets import QApplication  # noqa: E402

from vireo.store import Settings  # noqa: E402
from vireo.ui.theme import STYLESHEET  # noqa: E402
from vireo.ui.mainwindow import MainWindow  # noqa: E402
from vireo.ui.add_dialog import AddLinksDialog  # noqa: E402


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyleSheet(STYLESHEET)

    settings = Settings.load()
    window = MainWindow(settings)
    window.show()
    assert window.tree.columnCount() == 7
    assert window.adapter_combo.count() >= 1
    assert window.retry_button.isEnabled() is False

    window.engine.add_batch(
        ["https://files.test/a#Test.part01.rar", "https://files.test/b#Test.part02.rar"],
        tempfile.mkdtemp(prefix="vireo-target-"),
        "Test",
        False,
    )
    app.processEvents()
    assert window.tree.topLevelItemCount() == 1
    group = window.tree.topLevelItem(0)
    assert group.childCount() == 2, group.childCount()
    assert group.text(0) == "Test"
    assert group.text(1) == "2 parts"
    assert group.isExpanded() is False, "the parts start collapsed"
    assert group.child(0).text(1) == "Test"
    assert window.groups.count() == 1

    job_id = window.engine.order[0]
    window.engine.pause(job_id)
    window.engine.remove(job_id)
    app.processEvents()
    assert window.tree.topLevelItem(0).childCount() == 1

    dialog = AddLinksDialog(settings, window)
    dialog.links.setPlainText(
        "https://files.test/a#Spiel.part01.rar\nhttps://files.test/b#Spiel.part02.rar"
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
