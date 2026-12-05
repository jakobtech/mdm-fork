"""Dialog: unpack the downloaded archive parts into one folder."""

from __future__ import annotations

import os
import queue
import threading

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QPushButton, QVBoxLayout,
)

from .. import extract


class ExtractDialog(QDialog):
    def __init__(self, folder: str, parent=None):
        super().__init__(parent)
        self.folder = folder
        self.tool = extract.find_tool()
        self.archives = extract.find_volumes(folder)
        self._lines: queue.Queue[str] = queue.Queue()
        self._running = False

        self.setWindowTitle("Extract archive parts")
        self.setMinimumWidth(640)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        heading = QLabel("Extract archive parts")
        heading.setObjectName("h1")
        root.addWidget(heading)

        subtitle = QLabel(
            "Multi-part RAR sets are unpacked from the first volume – the "
            "extractor reads the other parts from the same folder by itself."
        )
        subtitle.setObjectName("muted")
        subtitle.setWordWrap(True)
        root.addWidget(subtitle)

        self.archive_combo = QComboBox()
        for archive in self.archives:
            self.archive_combo.addItem(
                f"{archive.name}  ·  {archive.parts} part(s)", archive.first)
        root.addWidget(self.archive_combo)

        target_row = QHBoxLayout()
        self.target_edit = QLineEdit(extract.target_for(folder))
        self.target_edit.setCursorPosition(0)
        browse = QPushButton("Change…")
        browse.clicked.connect(self._browse)
        target_row.addWidget(self.target_edit, 1)
        target_row.addWidget(browse)
        root.addLayout(target_row)

        self.tool_label = QLabel("")
        self.tool_label.setObjectName("muted")
        self.tool_label.setWordWrap(True)
        root.addWidget(self.tool_label)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(150)
        self.log.setVisible(False)
        root.addWidget(self.log)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        self.start_button = QPushButton("Extract")
        self.start_button.setObjectName("primary")
        self.start_button.setDefault(True)
        self.start_button.clicked.connect(self._start)
        buttons.addWidget(self.close_button)
        buttons.addWidget(self.start_button)
        root.addLayout(buttons)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._drain)

        self._describe()

    # -- State ---------------------------------------------------------------
    def _describe(self) -> None:
        if not self.archives:
            self.tool_label.setText(
                "No archive parts found in this folder. Download the parts first.")
            self.start_button.setEnabled(False)
            return
        if self.tool is None:
            self.tool_label.setText(f"No extractor found. {extract.tool_hint()}")
            self.start_button.setEnabled(False)
            self.tool_label.setStyleSheet("color: #ef4444;")
            return
        self.tool_label.setText(f"Using {self.tool.name} ({self.tool.path}).")
        self.start_button.setEnabled(True)

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose target folder", self.target_edit.text())
        if path:
            self.target_edit.setText(path)

    # -- Running -------------------------------------------------------------
    def _start(self) -> None:
        if self._running or self.tool is None:
            return
        first = str(self.archive_combo.currentData() or "")
        target = self.target_edit.text().strip()
        if not first or not target:
            return
        self._running = True
        self.start_button.setEnabled(False)
        self.log.setVisible(True)
        self.log.clear()
        self.tool_label.setText(f"Extracting into {target} …")
        self.tool_label.setStyleSheet("color: #f59e0b;")
        self._timer.start(150)
        threading.Thread(target=self._run, args=(first, target), daemon=True).start()

    def _run(self, first: str, target: str) -> None:
        try:
            code = extract.extract(first, target, self.tool, self._lines.put)
            message = "done" if code == 0 else f"failed (exit code {code})"
        except Exception as e:  # noqa: BLE001 - shown in the dialog
            message = f"failed: {e}"
        self._lines.put(f"__vireo_done__ {message}")

    def _drain(self) -> None:
        while True:
            try:
                line = self._lines.get_nowait()
            except queue.Empty:
                return
            if line.startswith("__vireo_done__ "):
                self._finish(line.split(" ", 1)[1])
                return
            self.log.appendPlainText(line)

    def _finish(self, message: str) -> None:
        self._timer.stop()
        self._running = False
        self.start_button.setEnabled(True)
        ok = message == "done"
        self.tool_label.setText(
            f"Finished – files are in {self.target_edit.text().strip()}." if ok
            else f"Extracting {message}.")
        self.tool_label.setStyleSheet("color: #22c55e;" if ok else "color: #ef4444;")

    def reject(self) -> None:
        self._timer.stop()
        super().reject()
