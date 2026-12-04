"""Settings: connections, parallel downloads, solver and network adapter."""

from __future__ import annotations

from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QSpinBox, QVBoxLayout,
)

from .. import network


class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Settings")
        self.setMinimumWidth(600)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        heading = QLabel("Settings")
        heading.setObjectName("h1")
        root.addWidget(heading)

        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        grid.setVerticalSpacing(10)

        grid.addWidget(QLabel("Default target folder"), 0, 0)
        self.dir_edit = QLineEdit(settings.download_dir)
        self.dir_edit.setCursorPosition(0)
        browse = QPushButton("Change…")
        browse.clicked.connect(self._browse)
        grid.addWidget(self.dir_edit, 0, 1)
        grid.addWidget(browse, 0, 2)

        grid.addWidget(QLabel("Connections per download"), 1, 0)
        self.connections = QSpinBox()
        self.connections.setRange(1, 16)
        self.connections.setValue(settings.connections)
        self.connections.setToolTip("1 = single connection, more = segmented download")
        grid.addWidget(self.connections, 1, 1)

        grid.addWidget(QLabel("Parallel downloads"), 2, 0)
        self.max_parallel = QSpinBox()
        self.max_parallel.setRange(1, 8)
        self.max_parallel.setValue(settings.max_parallel)
        grid.addWidget(self.max_parallel, 2, 1)

        grid.addWidget(QLabel("Captcha timeout"), 3, 0)
        self.timeout = QSpinBox()
        self.timeout.setRange(5, 120)
        self.timeout.setSuffix(" s")
        self.timeout.setValue(settings.solver_timeout)
        self.timeout.setToolTip(
            "How long the solver waits for a Turnstile token before showing the window")
        grid.addWidget(self.timeout, 3, 1)

        grid.addWidget(QLabel("Network adapter"), 4, 0)
        self.adapter = QComboBox()
        self.adapter.setEditable(True)
        self.adapter.setToolTip(
            "Every connection leaves through this interface – downloads, probes and "
            "the solver browser. If it disappears, all transfers stop instead of "
            "falling back to the default route.")
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(lambda: self._fill_adapters(self._adapter_value()))
        grid.addWidget(self.adapter, 4, 1)
        grid.addWidget(refresh, 4, 2)

        self.adapter_state = QLabel("")
        self.adapter_state.setWordWrap(True)
        grid.addWidget(self.adapter_state, 5, 1, 1, 2)
        root.addLayout(grid)

        self.show_window = QCheckBox("Show solver browser window from the start")
        self.show_window.setChecked(settings.show_solver_window)
        root.addWidget(self.show_window)

        hint = QLabel(
            "The captcha solver needs Chrome or Chromium on the system. "
            "Normally the browser works invisibly and only appears when a "
            "challenge needs a click."
        )
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        root.addWidget(hint)

        adapter_hint = QLabel(
            "Pick your VPN adapter to pin the app to it. While an adapter is "
            "selected the app refuses to send anything as soon as that adapter is "
            "gone, so a dropped tunnel cannot leak your real IP address. Leave it "
            "on the default route to use whatever Windows or Linux routes normally."
        )
        adapter_hint.setObjectName("muted")
        adapter_hint.setWordWrap(True)
        root.addWidget(adapter_hint)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save")
        save.setObjectName("primary")
        save.setDefault(True)
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        root.addLayout(buttons)

        self.adapter.currentTextChanged.connect(self._update_adapter_state)
        self._fill_adapters(settings.adapter)

    # -- Adapter ------------------------------------------------------------
    def _fill_adapters(self, selected: str) -> None:
        self.adapter.blockSignals(True)
        self.adapter.clear()
        self.adapter.addItem("Default route (unbound)", "")
        for name, address in network.adapters():
            self.adapter.addItem(f"{name} · {address}" if address else name, name)
        index = self.adapter.findData(selected)
        if index < 0 and selected:
            self.adapter.addItem(selected, selected)
            index = self.adapter.count() - 1
        self.adapter.setCurrentIndex(max(0, index))
        self.adapter.blockSignals(False)
        self._update_adapter_state()

    def _adapter_value(self) -> str:
        text = self.adapter.currentText().strip()
        data = self.adapter.currentData()
        if data is not None and text == self.adapter.itemText(self.adapter.currentIndex()):
            return str(data)
        return text

    def _update_adapter_state(self) -> None:
        value = self._adapter_value()
        if not value:
            self.adapter_state.setText("Traffic uses the default route.")
            self.adapter_state.setStyleSheet("color: #9aa1ad;")
            return
        try:
            address = network.resolve(value)
        except network.AdapterError as e:
            self.adapter_state.setText(str(e))
            self.adapter_state.setStyleSheet("color: #ef4444;")
            return
        self.adapter_state.setText(
            f"Usable – local address {address}. Everything is bound to it.")
        self.adapter_state.setStyleSheet("color: #22c55e;")

    # -- Actions ------------------------------------------------------------
    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose target folder", self.dir_edit.text())
        if path:
            self.dir_edit.setText(path)

    def _save(self) -> None:
        self.settings.download_dir = self.dir_edit.text().strip() or self.settings.download_dir
        self.settings.connections = self.connections.value()
        self.settings.max_parallel = self.max_parallel.value()
        self.settings.solver_timeout = self.timeout.value()
        self.settings.show_solver_window = self.show_window.isChecked()
        self.settings.adapter = self._adapter_value()
        self.settings.save()
        try:
            network.configure(self.settings.adapter)
        except network.AdapterError as e:
            QMessageBox.warning(
                self, "Adapter not available",
                f"{e}\n\nDownloads stay blocked until the adapter is back.")
        self.accept()
