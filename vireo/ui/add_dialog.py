"""Dialog: add one link or a whole batch, with an automatic subfolder."""

from __future__ import annotations

import os

from PyQt6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout,
)

from .. import batch, integrity
from .glass import Backdrop, GlassCard
from .theme import theme_for


class AddLinksDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self._manual = False
        self._urls: list[str] = []
        self._hashes: dict[str, tuple[str, str]] = {}
        self.setWindowTitle("Add links")
        self.setMinimumWidth(780)

        backdrop = Backdrop(theme_for(settings.theme), self)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(backdrop)

        root = QVBoxLayout(backdrop)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        heading = QLabel("Add links")
        heading.setObjectName("h1")
        sub = QLabel(
            "One link per line \u2013 a single link works just as well. Everything is "
            "downloaded into one subfolder, named automatically from the file names "
            "(e.g. \u201cMyGame\u201d)."
        )
        sub.setObjectName("muted")
        sub.setWordWrap(True)
        root.addWidget(heading)
        root.addWidget(sub)

        # -- Links ----------------------------------------------------------
        links_card = GlassCard()
        links_layout = QVBoxLayout(links_card)
        links_layout.setContentsMargins(16, 14, 16, 14)
        links_layout.setSpacing(10)

        links_title = QLabel("LINKS")
        links_title.setObjectName("section")
        links_layout.addWidget(links_title)

        self.links = QPlainTextEdit()
        self.links.setMinimumHeight(170)
        self.links.setPlaceholderText(
            "https://example.com/game/part1\n"
            "https://example.com/game/part2\n"
            "https://example.com/game/part3"
        )
        links_layout.addWidget(self.links, 1)

        self.info = QLabel("No links yet")
        self.info.setObjectName("muted")
        links_layout.addWidget(self.info)
        root.addWidget(links_card, 1)

        # -- Destination ----------------------------------------------------
        target = GlassCard()
        form = QVBoxLayout(target)
        form.setContentsMargins(16, 14, 16, 16)
        form.setSpacing(10)

        target_title = QLabel("DESTINATION")
        target_title.setObjectName("section")
        form.addWidget(target_title)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(9)
        grid.setColumnStretch(1, 1)

        grid.addWidget(QLabel("Target folder"), 0, 0)
        self.dir_edit = QLineEdit(settings.download_dir)
        self.dir_edit.setCursorPosition(0)
        browse = QPushButton("Change\u2026")
        browse.clicked.connect(self._browse)
        grid.addWidget(self.dir_edit, 0, 1)
        grid.addWidget(browse, 0, 2)

        grid.addWidget(QLabel("Folder name"), 1, 0)
        self.folder_edit = QLineEdit()
        auto_btn = QPushButton("Name from links")
        auto_btn.clicked.connect(self._auto_name)
        grid.addWidget(self.folder_edit, 1, 1)
        grid.addWidget(auto_btn, 1, 2)
        form.addLayout(grid)

        self.auto_check = QCheckBox("Create subfolder automatically")
        self.auto_check.setChecked(True)
        form.addWidget(self.auto_check)

        self.skip_check = QCheckBox("Skip existing files")
        self.skip_check.setChecked(settings.skip_existing)
        form.addWidget(self.skip_check)
        root.addWidget(target)

        self.preview = QLabel("")
        self.preview.setObjectName("preview")
        self.preview.setWordWrap(True)
        root.addWidget(self.preview)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.ok_btn = QPushButton("Add")
        self.ok_btn.setObjectName("primary")
        self.ok_btn.setDefault(True)
        self.ok_btn.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(self.ok_btn)
        root.addLayout(buttons)

        self.links.textChanged.connect(self._refresh)
        self.dir_edit.textChanged.connect(self._on_dir_changed)
        self.folder_edit.textChanged.connect(self._update_preview)
        self.folder_edit.textEdited.connect(self._mark_manual)
        self.auto_check.toggled.connect(self._refresh)

        self._refresh()

    # -- Behaviour ----------------------------------------------------------
    def _mark_manual(self) -> None:
        self._manual = True

    def _auto_name(self) -> None:
        self._manual = False
        self._suggest()

    def _on_dir_changed(self) -> None:
        if not self._manual:
            self._suggest()
        self._update_preview()

    def _suggest(self) -> None:
        """Suggest a folder name; folders already in use get " (2)" and so on."""
        if not self._urls or not self.auto_check.isChecked():
            return
        base_dir = self.dir_edit.text().strip() or "."
        name = batch.group_name_for(self._urls)
        self.folder_edit.setText(batch.unique_folder(base_dir, name))

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose target folder", self.dir_edit.text())
        if path:
            self.dir_edit.setText(path)

    def _refresh(self) -> None:
        text = self.links.toPlainText()
        self._urls = batch.parse_links(text)
        self._hashes = integrity.parse_hashes(text)
        info = batch.describe(self._urls)
        if self._hashes:
            info += f" \u00b7 {batch.plural_checksums(len(self._hashes))} to check"
        self.info.setText(info)
        self.folder_edit.setEnabled(self.auto_check.isChecked())
        if not self.auto_check.isChecked():
            self.folder_edit.setText("")
        elif not self._manual:
            if self._urls:
                self._suggest()
            else:
                self.folder_edit.setText("")
        self.ok_btn.setEnabled(bool(self._urls))
        self._update_preview()

    def _update_preview(self) -> None:
        base = self.dir_edit.text().strip()
        folder = self.folder_edit.text().strip() if self.auto_check.isChecked() else ""
        path = os.path.join(base, folder) if folder else base
        text = f"Target: {path}"
        if folder:
            text += "\nThe subfolder is created automatically when you add the links."
        self.preview.setText(text)

    # -- Result -------------------------------------------------------------
    def values(self) -> tuple[list[str], str, str, bool]:
        folder = self.folder_edit.text().strip() if self.auto_check.isChecked() else ""
        return self._urls, self.dir_edit.text().strip(), folder, self.skip_check.isChecked()

    def hashes(self) -> dict[str, tuple[str, str]]:
        """Expected checksums from the same box: filename -> (algorithm, digest)."""
        return dict(self._hashes)

    def accept(self) -> None:
        urls, base, folder, _ = self.values()
        if not urls:
            return
        if not base:
            QMessageBox.warning(self, "Target folder missing", "Please choose a target folder.")
            return
        try:
            os.makedirs(os.path.join(base, folder) if folder else base, exist_ok=True)
        except OSError as e:
            QMessageBox.critical(self, "Cannot create folder", str(e))
            return
        super().accept()
