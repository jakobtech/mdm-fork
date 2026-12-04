"""Einstellungen: Verbindungen, parallele Downloads, Solver."""

from __future__ import annotations

from PyQt6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QSpinBox, QVBoxLayout,
)


class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Einstellungen")
        self.setMinimumWidth(560)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        heading = QLabel("Einstellungen")
        heading.setObjectName("h1")
        root.addWidget(heading)

        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        grid.setVerticalSpacing(10)

        grid.addWidget(QLabel("Standard-Zielordner"), 0, 0)
        self.dir_edit = QLineEdit(settings.download_dir)
        self.dir_edit.setCursorPosition(0)
        browse = QPushButton("Ändern…")
        browse.clicked.connect(self._browse)
        grid.addWidget(self.dir_edit, 0, 1)
        grid.addWidget(browse, 0, 2)

        grid.addWidget(QLabel("Verbindungen pro Download"), 1, 0)
        self.connections = QSpinBox()
        self.connections.setRange(1, 16)
        self.connections.setValue(settings.connections)
        self.connections.setToolTip("1 = Einzelverbindung, mehr = segmentierter Download")
        grid.addWidget(self.connections, 1, 1)

        grid.addWidget(QLabel("Parallele Downloads"), 2, 0)
        self.max_parallel = QSpinBox()
        self.max_parallel.setRange(1, 8)
        self.max_parallel.setValue(settings.max_parallel)
        grid.addWidget(self.max_parallel, 2, 1)

        grid.addWidget(QLabel("Captcha-Zeitlimit"), 3, 0)
        self.timeout = QSpinBox()
        self.timeout.setRange(5, 120)
        self.timeout.setSuffix(" s")
        self.timeout.setValue(settings.solver_timeout)
        self.timeout.setToolTip("Wie lange der Solver auf ein Turnstile-Token wartet, bevor er das Fenster zeigt")
        grid.addWidget(self.timeout, 3, 1)
        root.addLayout(grid)

        self.show_window = QCheckBox("Solver-Browserfenster von Anfang an sichtbar")
        self.show_window.setChecked(settings.show_solver_window)
        root.addWidget(self.show_window)

        hint = QLabel(
            "Der Captcha-Löser braucht Chrome oder Chromium auf dem System. "
            "Normalerweise arbeitet der Browser unsichtbar und erscheint nur, "
            "wenn eine Prüfung einen Klick braucht."
        )
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        root.addWidget(hint)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Abbrechen")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Speichern")
        save.setObjectName("primary")
        save.setDefault(True)
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        root.addLayout(buttons)

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Zielordner wählen", self.dir_edit.text())
        if path:
            self.dir_edit.setText(path)

    def _save(self) -> None:
        self.settings.download_dir = self.dir_edit.text().strip() or self.settings.download_dir
        self.settings.connections = self.connections.value()
        self.settings.max_parallel = self.max_parallel.value()
        self.settings.solver_timeout = self.timeout.value()
        self.settings.show_solver_window = self.show_window.isChecked()
        self.settings.save()
        self.accept()
