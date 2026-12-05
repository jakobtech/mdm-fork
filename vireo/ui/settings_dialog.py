"""Settings: connections, parallel downloads, solver and network adapter."""

from __future__ import annotations

from PyQt6.QtCore import QTime
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox,
    QTimeEdit, QVBoxLayout,
)

from .. import network, power
from .glass import Backdrop, GlassCard
from .theme import Theme, stylesheet, theme_for, themes


def _time_from(value: str, fallback: QTime) -> QTime:
    parsed = QTime.fromString(str(value or ""), "HH:mm")
    return parsed if parsed.isValid() else fallback


class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Settings")
        self.setMinimumWidth(780)

        backdrop = Backdrop(theme_for(settings.theme), self)
        self._backdrop = backdrop
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(backdrop)

        root = QVBoxLayout(backdrop)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(10)
        heading = QLabel("Settings")
        heading.setObjectName("h1")
        head.addWidget(heading)
        head.addStretch(1)
        theme_label = QLabel("Theme")
        theme_label.setObjectName("muted")
        head.addWidget(theme_label)
        self.theme = QComboBox()
        self.theme.setMinimumWidth(190)
        self.theme.setToolTip(
            "Aurora keeps the blue and violet glass; Mono strips the app down to "
            "black and white. Both use the same translucent panels. Takes effect "
            "when you save.")
        for option in themes():
            self.theme.addItem(option.label, option.key)
        self.theme.setCurrentIndex(
            max(0, self.theme.findData(theme_for(settings.theme).key)))
        head.addWidget(self.theme)
        root.addLayout(head)

        sub = QLabel(
            "How downloads run, which interface carries them, and what happens "
            "when the list is finished.")
        sub.setObjectName("muted")
        sub.setWordWrap(True)
        root.addWidget(sub)

        # -- Downloads ------------------------------------------------------
        downloads = GlassCard()
        downloads_layout = QVBoxLayout(downloads)
        downloads_layout.setContentsMargins(15, 12, 15, 13)
        downloads_layout.setSpacing(9)

        downloads_title = QLabel("DOWNLOADS")
        downloads_title.setObjectName("section")
        downloads_layout.addWidget(downloads_title)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(7)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)

        grid.addWidget(QLabel("Default target folder"), 0, 0)
        self.dir_edit = QLineEdit(settings.download_dir)
        self.dir_edit.setCursorPosition(0)
        browse = QPushButton("Change…")
        browse.clicked.connect(self._browse)
        grid.addWidget(self.dir_edit, 0, 1, 1, 2)
        grid.addWidget(browse, 0, 3)

        grid.addWidget(QLabel("Connections per download"), 1, 0)
        self.connections = QSpinBox()
        self.connections.setRange(1, 16)
        self.connections.setValue(settings.connections)
        self.connections.setToolTip("1 = single connection, more = segmented download")
        grid.addWidget(self.connections, 1, 1)

        grid.addWidget(QLabel("Parallel downloads"), 1, 2)
        self.max_parallel = QSpinBox()
        self.max_parallel.setRange(1, 8)
        self.max_parallel.setValue(settings.max_parallel)
        grid.addWidget(self.max_parallel, 1, 3)

        grid.addWidget(QLabel("Captcha timeout"), 2, 0)
        self.timeout = QSpinBox()
        self.timeout.setRange(5, 120)
        self.timeout.setSuffix(" s")
        self.timeout.setValue(settings.solver_timeout)
        self.timeout.setToolTip(
            "How long the solver waits for a Turnstile token before showing the window")
        grid.addWidget(self.timeout, 2, 1)

        grid.addWidget(QLabel("Speed limit"), 3, 0)
        self.speed_limit = QSpinBox()
        self.speed_limit.setRange(0, 1000000)
        self.speed_limit.setSingleStep(256)
        self.speed_limit.setSuffix(" KB/s")
        self.speed_limit.setSpecialValueText("Unlimited")
        self.speed_limit.setValue(max(0, int(settings.speed_limit)))
        self.speed_limit.setToolTip(
            "One budget for the whole app, in kilobytes per second. 0 means no "
            "limit. A change applies to downloads that are already running.")
        grid.addWidget(self.speed_limit, 3, 1)
        self.adaptive_check = QCheckBox("Adaptive connections")
        self.adaptive_check.setChecked(settings.adaptive_connections)
        self.adaptive_check.setToolTip(
            "Start with a few connections and add more only while the speed "
            "keeps rising; a host that throttles made ranges gets fewer.")
        grid.addWidget(self.adaptive_check, 3, 2, 1, 2)
        downloads_layout.addLayout(grid)
        root.addWidget(downloads)

        # -- Schedule -------------------------------------------------------
        schedule = GlassCard()
        schedule_layout = QVBoxLayout(schedule)
        schedule_layout.setContentsMargins(15, 12, 15, 13)
        schedule_layout.setSpacing(8)

        schedule_title = QLabel("SCHEDULE")
        schedule_title.setObjectName("section")
        schedule_layout.addWidget(schedule_title)

        self.schedule_check = QCheckBox("Download only between")
        self.schedule_check.setChecked(settings.schedule_enabled)
        self.schedule_check.setToolTip(
            "Outside this window every running download pauses and nothing new "
            "starts; work picks itself up again when the window opens. A window "
            "that crosses midnight (e.g. 23:00–07:00) works too.")
        self.schedule_from = QTimeEdit()
        self.schedule_from.setDisplayFormat("HH:mm")
        self.schedule_from.setTime(_time_from(settings.schedule_from, QTime(1, 0)))
        self.schedule_to = QTimeEdit()
        self.schedule_to.setDisplayFormat("HH:mm")
        self.schedule_to.setTime(_time_from(settings.schedule_to, QTime(7, 0)))
        schedule_layout.addWidget(self.schedule_check)
        schedule_row = QHBoxLayout()
        schedule_row.setSpacing(8)
        schedule_row.addWidget(self.schedule_from)
        and_label = QLabel("and")
        and_label.setObjectName("muted")
        schedule_row.addWidget(and_label)
        schedule_row.addWidget(self.schedule_to)
        schedule_row.addStretch(1)
        schedule_layout.addLayout(schedule_row)

        schedule_hint = QLabel(
            "Outside the window everything pauses and picks up again later.")
        schedule_hint.setObjectName("muted")
        schedule_hint.setWordWrap(True)
        schedule_layout.addWidget(schedule_hint)

        # -- Network --------------------------------------------------------
        net = GlassCard()
        net_layout = QVBoxLayout(net)
        net_layout.setContentsMargins(15, 12, 15, 13)
        net_layout.setSpacing(8)

        net_title = QLabel("NETWORK ADAPTER")
        net_title.setObjectName("section")
        net_layout.addWidget(net_title)

        net_grid = QGridLayout()
        net_grid.setHorizontalSpacing(12)
        net_grid.setVerticalSpacing(8)
        net_grid.setColumnStretch(1, 1)
        net_grid.addWidget(QLabel("Network adapter"), 0, 0)
        self.adapter = QComboBox()
        self.adapter.setEditable(True)
        self.adapter.setToolTip(
            "Every connection leaves through this interface – downloads, probes and "
            "the solver browser. If it disappears, all transfers stop instead of "
            "falling back to the default route.")
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(lambda: self._fill_adapters(self._adapter_value()))
        net_grid.addWidget(self.adapter, 0, 1)
        net_grid.addWidget(refresh, 0, 2)
        net_layout.addLayout(net_grid)

        self.adapter_state = QLabel("")
        self.adapter_state.setWordWrap(True)
        net_layout.addWidget(self.adapter_state)

        self.require_check = QCheckBox(
            "Never download without a selected adapter (recommended)")
        self.require_check.setChecked(settings.require_adapter)
        self.require_check.setToolTip(
            "While this is on, no byte is transferred until an adapter is picked – "
            "there is no silent fallback to the default route. Pick your VPN "
            "adapter to pin the app to it: a dropped tunnel stops every transfer "
            "instead of leaking your real IP address.")
        net_layout.addWidget(self.require_check)
        root.addWidget(net)

        # -- Behaviour ------------------------------------------------------
        behaviour = GlassCard()
        behaviour_layout = QVBoxLayout(behaviour)
        behaviour_layout.setContentsMargins(15, 12, 15, 13)
        behaviour_layout.setSpacing(7)

        behaviour_title = QLabel("BEHAVIOUR")
        behaviour_title.setObjectName("section")
        behaviour_layout.addWidget(behaviour_title)

        self.retry_check = QCheckBox(
            "Retry on error – keep trying until the download works")
        self.retry_check.setChecked(settings.retry_on_error)
        self.retry_check.setToolTip(
            "A failed file is queued again on its own instead of waiting for the "
            "“Retry failed” button. The pause between attempts starts at 5 s and "
            "grows to 60 s; the file is tried again until it downloads.")
        behaviour_layout.addWidget(self.retry_check)

        self.shutdown_check = QCheckBox(
            "Shut down the PC when everything is finished")
        self.shutdown_check.setChecked(settings.shutdown_when_done)
        self.shutdown_check.setToolTip(
            "Once the last file in the list is done, a window counts down from "
            f"{power.DELAY_SECONDS} s and then powers the machine off – the countdown "
            "can still be cancelled. Everything has to be finished: a paused, "
            "retrying or failed file keeps the computer on. Works on Windows "
            "(shutdown /s) and Linux (systemctl poweroff).")
        behaviour_layout.addWidget(self.shutdown_check)

        self.notify_check = QCheckBox("Show notifications when a download finishes or fails")
        self.notify_check.setChecked(settings.notifications)
        self.notify_check.setToolTip(
            "Uses the system tray: a toast when a batch is finished and one when "
            "files fail, so a download left running does not need watching.")
        behaviour_layout.addWidget(self.notify_check)

        self.tray_check = QCheckBox("Keep running in the tray when the window is closed")
        self.tray_check.setChecked(settings.close_to_tray)
        self.tray_check.setToolTip(
            "Closing the window hides it instead of ending the app; downloads keep "
            "going. Quit from the tray menu to really close Vireo.")
        behaviour_layout.addWidget(self.tray_check)

        self.show_window = QCheckBox("Show solver browser window from the start")
        self.show_window.setChecked(settings.show_solver_window)
        self.show_window.setToolTip(
            "The solver needs Chrome or Chromium on the system. Normally the "
            "browser works invisibly and only appears when a challenge needs a click.")
        behaviour_layout.addWidget(self.show_window)

        hint = QLabel("The solver needs Chrome or Chromium on the system.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        behaviour_layout.addWidget(hint)

        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        bottom.addWidget(schedule, 4)
        bottom.addWidget(behaviour, 5)
        root.addLayout(bottom)

        # -- Buttons --------------------------------------------------------
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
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
        self.require_check.toggled.connect(self._require_changed)
        self.theme.currentIndexChanged.connect(self._preview_theme)
        self.schedule_check.toggled.connect(self._schedule_changed)
        self._schedule_changed()
        self._fill_adapters(settings.adapter)

    def _schedule_changed(self) -> None:
        enabled = self.schedule_check.isChecked()
        self.schedule_from.setEnabled(enabled)
        self.schedule_to.setEnabled(enabled)

    # -- Theme --------------------------------------------------------------
    def _current_theme(self) -> Theme:
        return theme_for(str(self.theme.currentData() or self.settings.theme))

    def _apply(self, theme: Theme) -> None:
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(stylesheet(theme))
        self._backdrop.set_theme(theme)

    def _preview_theme(self) -> None:
        """Show the picked theme right away, while the dialog is still open."""
        self._apply(self._current_theme())
        self._update_adapter_state()

    def reject(self) -> None:
        """Cancel keeps the look the window had before."""
        self._apply(theme_for(self.settings.theme))
        super().reject()

    # -- Adapter ------------------------------------------------------------
    def _fill_adapters(self, selected: str) -> None:
        self.adapter.blockSignals(True)
        self.adapter.clear()
        self.adapter.addItem("No adapter – downloads blocked"
                             if self.require_check.isChecked()
                             else "Default route (unbound)", "")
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

    def _require_changed(self) -> None:
        self.adapter.setItemText(
            0, "No adapter – downloads blocked" if self.require_check.isChecked()
            else "Default route (unbound)")
        self._update_adapter_state()

    def _update_adapter_state(self) -> None:
        value = self._adapter_value()
        theme = self._current_theme()
        if not value:
            if self.require_check.isChecked():
                self.adapter_state.setText(
                    "No adapter selected – nothing is downloaded until you pick one.")
                self.adapter_state.setStyleSheet(f"color: {theme.status['error']};")
            else:
                self.adapter_state.setText("Traffic uses the default route.")
                self.adapter_state.setStyleSheet(f"color: {theme.tokens['muted']};")
            return
        try:
            address = network.resolve(value)
        except network.AdapterError as e:
            self.adapter_state.setText(str(e))
            self.adapter_state.setStyleSheet(f"color: {theme.status['error']};")
            return
        self.adapter_state.setText(
            f"Usable – local address {address}. Everything is bound to it.")
        self.adapter_state.setStyleSheet(f"color: {theme.status['done']};")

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
        self.settings.speed_limit = self.speed_limit.value()
        self.settings.adaptive_connections = self.adaptive_check.isChecked()
        self.settings.schedule_enabled = self.schedule_check.isChecked()
        self.settings.schedule_from = self.schedule_from.time().toString("HH:mm")
        self.settings.schedule_to = self.schedule_to.time().toString("HH:mm")
        self.settings.notifications = self.notify_check.isChecked()
        self.settings.close_to_tray = self.tray_check.isChecked()
        self.settings.show_solver_window = self.show_window.isChecked()
        self.settings.adapter = self._adapter_value()
        self.settings.require_adapter = self.require_check.isChecked()
        self.settings.retry_on_error = self.retry_check.isChecked()
        self.settings.shutdown_when_done = self.shutdown_check.isChecked()
        self.settings.theme = str(self.theme.currentData() or "aurora")
        self.settings.save()
        # Only check the adapter here; the window switches the binding itself,
        # and it pauses the running jobs first so none of them dials out again
        # between the pause and the new binding.
        value = (self.settings.adapter or "").strip()
        if value:
            try:
                network.resolve(value)
            except network.AdapterError as e:
                QMessageBox.warning(
                    self, "Adapter not available",
                    f"{e}\n\nDownloads stay blocked until the adapter is back.")
        self.accept()
