"""Dialog: viele Links auf einmal hinzufügen, mit automatischem Unterordner."""

from __future__ import annotations

import os

from PyQt6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout,
)

from .. import batch


class AddLinksDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self._manual = False
        self._urls: list[str] = []
        self.setWindowTitle("Links hinzufügen")
        self.setMinimumWidth(760)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        heading = QLabel("Mehrere Links auf einmal")
        heading.setObjectName("h1")
        sub = QLabel(
            "Ein Link pro Zeile. Alle Links landen gemeinsam in einem Unterordner, "
            "der automatisch aus den Dateinamen erzeugt wird (z. B. „MeinSpiel“)."
        )
        sub.setObjectName("muted")
        sub.setWordWrap(True)
        root.addWidget(heading)
        root.addWidget(sub)

        self.links = QPlainTextEdit()
        self.links.setMinimumHeight(200)
        self.links.setPlaceholderText(
            "https://fuckingfast.co/abc123#MeinSpiel.part01.rar\n"
            "https://fuckingfast.co/def456#MeinSpiel.part02.rar\n"
            "https://fuckingfast.co/ghi789#MeinSpiel.part03.rar"
        )
        root.addWidget(self.links, 1)

        self.info = QLabel("Noch keine Links")
        self.info.setObjectName("muted")
        root.addWidget(self.info)

        form = QGridLayout()
        form.setColumnStretch(1, 1)
        form.setVerticalSpacing(8)

        form.addWidget(QLabel("Zielordner"), 0, 0)
        self.dir_edit = QLineEdit(settings.download_dir)
        self.dir_edit.setCursorPosition(0)
        browse = QPushButton("Ändern…")
        browse.clicked.connect(self._browse)
        form.addWidget(self.dir_edit, 0, 1)
        form.addWidget(browse, 0, 2)

        self.auto_check = QCheckBox("Unterordner automatisch anlegen")
        self.auto_check.setChecked(True)
        form.addWidget(self.auto_check, 1, 0, 1, 3)

        form.addWidget(QLabel("Ordnername"), 2, 0)
        self.folder_edit = QLineEdit()
        auto_btn = QPushButton("Name aus Links")
        auto_btn.clicked.connect(self._auto_name)
        form.addWidget(self.folder_edit, 2, 1)
        form.addWidget(auto_btn, 2, 2)

        self.skip_check = QCheckBox("Vorhandene Dateien überspringen")
        self.skip_check.setChecked(settings.skip_existing)
        form.addWidget(self.skip_check, 3, 0, 1, 3)
        root.addLayout(form)

        self.preview = QLabel("")
        self.preview.setObjectName("preview")
        self.preview.setWordWrap(True)
        root.addWidget(self.preview)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Abbrechen")
        cancel.clicked.connect(self.reject)
        self.ok_btn = QPushButton("Hinzufügen")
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

    # -- Verhalten ----------------------------------------------------------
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
        """Ordnernamen vorschlagen; belegte Ordner bekommen " (2)" usw."""
        if not self._urls or not self.auto_check.isChecked():
            return
        base_dir = self.dir_edit.text().strip() or "."
        name = batch.group_name_for(self._urls)
        self.folder_edit.setText(batch.unique_folder(base_dir, name))

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Zielordner wählen", self.dir_edit.text())
        if path:
            self.dir_edit.setText(path)

    def _refresh(self) -> None:
        self._urls = batch.parse_links(self.links.toPlainText())
        self.info.setText(batch.describe(self._urls))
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
        text = f"Ziel: {path}"
        if folder:
            text += "\nDer Unterordner wird beim Hinzufügen automatisch erstellt."
        self.preview.setText(text)

    # -- Ergebnis -----------------------------------------------------------
    def values(self) -> tuple[list[str], str, str, bool]:
        folder = self.folder_edit.text().strip() if self.auto_check.isChecked() else ""
        return self._urls, self.dir_edit.text().strip(), folder, self.skip_check.isChecked()

    def accept(self) -> None:
        urls, base, folder, _ = self.values()
        if not urls:
            return
        if not base:
            QMessageBox.warning(self, "Zielordner fehlt", "Bitte einen Zielordner wählen.")
            return
        try:
            os.makedirs(os.path.join(base, folder) if folder else base, exist_ok=True)
        except OSError as e:
            QMessageBox.critical(self, "Ordner nicht anlegbar", str(e))
            return
        super().accept()
