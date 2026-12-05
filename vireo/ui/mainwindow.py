"""Main window of the app."""

from __future__ import annotations

import os

from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtGui import QColor, QDesktopServices
from PyQt6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel,
    QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QProgressBar,
    QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QToolButton,
    QVBoxLayout, QWidget,
)

from .. import APP_NAME, extract, integrity, network
from ..batch import plural_links
from ..engine import DownloadManager, Job
from ..store import load_queue, save_queue
from .add_dialog import AddLinksDialog
from .extract_dialog import ExtractDialog
from .settings_dialog import SettingsDialog

STATUS_LABELS = {
    "queued": "Queued",
    "resolving": "Resolving",
    "downloading": "Downloading",
    "paused": "Paused",
    "done": "Done",
    "error": "Error",
    "skipped": "Skipped",
}

STATUS_COLORS = {
    "queued": "#9aa1ad",
    "resolving": "#f59e0b",
    "downloading": "#3d7bf5",
    "paused": "#f59e0b",
    "done": "#22c55e",
    "error": "#ef4444",
    "skipped": "#9aa1ad",
}

FILTERS = [
    ("all", "All downloads"),
    ("active", "Active"),
    ("queued", "Queued"),
    ("done", "Completed"),
    ("error", "Failed"),
]


def human_size(n: float) -> str:
    if not n or n <= 0:
        return "–"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return "–"


class MainWindow(QMainWindow):
    COLUMNS = ["File", "Group", "Size", "Progress", "Speed", "Status", "Host"]

    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.engine = DownloadManager(settings, self)
        self._rows: dict[str, int] = {}
        self._bars: dict[str, QProgressBar] = {}
        self._filter = ("all", None)
        self._closing = False

        self.setWindowTitle(f"{APP_NAME} – Batch downloader")
        self.resize(1180, 720)
        self.setMinimumSize(900, 520)

        self._build_ui()
        self._connect()
        self.engine.restore(load_queue())
        self._rebuild_table()
        self._rebuild_sidebar()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(700)
        self._adapter_ticks = 0
        self._fill_adapter_combo()
        self._refresh_adapter()
        self._tick()

    # -- Layout -------------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        toolbar = QWidget()
        toolbar.setObjectName("toolbar")
        bar_layout = QHBoxLayout(toolbar)
        bar_layout.setContentsMargins(12, 8, 12, 8)
        bar_layout.setSpacing(6)

        bar_layout.addWidget(self._tool_button("+  Add links", self._add_links, primary=True))
        bar_layout.addSpacing(6)
        bar_layout.addWidget(self._tool_button("Start", self._start))
        bar_layout.addWidget(self._tool_button("Pause", self._pause))
        bar_layout.addWidget(self._tool_button("Remove", self._remove))
        bar_layout.addWidget(self._tool_button("Open folder", self._open_folder))
        bar_layout.addStretch(1)
        adapter_caption = QLabel("Adapter")
        adapter_caption.setObjectName("muted")
        bar_layout.addWidget(adapter_caption)
        self.adapter_combo = QComboBox()
        self.adapter_combo.setMinimumWidth(210)
        self.adapter_combo.setToolTip(
            "Every connection is bound to this interface. Nothing is downloaded "
            "while no adapter is selected.")
        bar_layout.addWidget(self.adapter_combo)
        bar_layout.addSpacing(6)
        bar_layout.addWidget(self._tool_button("Settings", self._settings))
        layout.addWidget(toolbar)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(0, 0, 0, 0)
        side_layout.setSpacing(0)

        header = QLabel("DOWNLOADS")
        header.setObjectName("sideHeader")
        side_layout.addWidget(header)

        self.filters = QListWidget()
        self.filters.setFixedWidth(205)
        self.filters.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for key, label in FILTERS:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, (key, None))
            self.filters.addItem(item)
        self.filters.setCurrentRow(0)
        side_layout.addWidget(self.filters, 1)

        groups_header = QLabel("GROUPS / FOLDERS")
        groups_header.setObjectName("sideHeader")
        side_layout.addWidget(groups_header)

        self.groups = QListWidget()
        self.groups.setObjectName("groups")
        self.groups.setFixedHeight(210)
        self.groups.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side_layout.addWidget(self.groups)
        splitter.addWidget(side)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.verticalHeader().setDefaultSectionSize(44)

        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for index, width in ((1, 150), (2, 95), (3, 170), (4, 100), (5, 120), (6, 130)):
            header_view.setSectionResizeMode(index, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(index, width)
        splitter.addWidget(self.table)
        splitter.setSizes([205, 975])
        splitter.setChildrenCollapsible(False)
        layout.addWidget(splitter, 1)

        footer = QWidget()
        footer.setObjectName("footer")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(12, 7, 12, 7)
        footer_layout.setSpacing(8)
        self.done_label = QLabel("")
        self.done_label.setObjectName("muted")
        self.done_label.setWordWrap(True)
        self.retry_button = QPushButton("Retry failed")
        self.retry_button.setEnabled(False)
        self.retry_button.setToolTip("Download every file that ended in an error again")
        self.retry_button.clicked.connect(self._retry_failed)
        self.extract_button = QPushButton("Extract parts…")
        self.extract_button.setEnabled(False)
        self.extract_button.setToolTip(
            "Unpack the finished archive parts with WinRAR (Windows) or unrar/7z (Linux)")
        self.extract_button.clicked.connect(self._extract_parts)
        footer_layout.addWidget(self.done_label, 1)
        footer_layout.addWidget(self.retry_button)
        footer_layout.addWidget(self.extract_button)
        layout.addWidget(footer)
        self.setCentralWidget(central)

        self.speed_label = QLabel("0 B/s")
        self.speed_label.setMinimumWidth(110)
        self.speed_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.count_label = QLabel("0 downloads")
        self.log_label = QLabel("")
        self.solver_label = QLabel("")
        self.adapter_label = QLabel("")
        self.statusBar().addWidget(self.count_label)
        self.statusBar().addWidget(self.log_label, 1)
        self.statusBar().addWidget(self.solver_label)
        self.statusBar().addPermanentWidget(self.adapter_label)
        self.statusBar().addPermanentWidget(QLabel("Total:"))
        self.statusBar().addPermanentWidget(self.speed_label)

    def _tool_button(self, text: str, slot, primary: bool = False) -> QToolButton:
        button = QToolButton()
        button.setText(text)
        button.clicked.connect(slot)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        if primary:
            button.setObjectName("primary")
        return button

    def _connect(self) -> None:
        self.engine.job_added.connect(self._on_job_added)
        self.engine.job_updated.connect(self._on_job_updated)
        self.engine.job_removed.connect(self._on_job_removed)
        self.engine.solver_state.connect(self.solver_label.setText)
        self.engine.log.connect(self.log_label.setText)

        self.filters.currentRowChanged.connect(self._on_filter_changed)
        self.groups.currentRowChanged.connect(self._on_filter_changed)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.itemDoubleClicked.connect(lambda *_: self._open_folder())
        self.adapter_combo.currentIndexChanged.connect(self._on_adapter_changed)

    # -- Table --------------------------------------------------------------
    def _rebuild_table(self) -> None:
        self.table.setRowCount(0)
        self._rows.clear()
        self._bars.clear()
        for job_id in list(self.engine.order):
            job = self.engine.jobs.get(job_id)
            if job is not None:
                self._add_row(job)

    def _add_row(self, job: Job) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self._rows[job.id] = row

        name = QTableWidgetItem(job.filename)
        name.setToolTip(self._job_tooltip(job))
        self.table.setItem(row, 0, name)
        self.table.setItem(row, 1, QTableWidgetItem(job.group))
        self.table.setItem(row, 2, QTableWidgetItem("…"))

        bar = QProgressBar()
        bar.setRange(0, 1000)
        bar.setValue(0)
        bar.setFormat("0 %")
        bar.setTextVisible(True)
        self.table.setCellWidget(row, 3, bar)
        self._bars[job.id] = bar

        self.table.setItem(row, 4, QTableWidgetItem("–"))
        self.table.setItem(row, 5, QTableWidgetItem(""))
        self.table.setItem(row, 6, QTableWidgetItem(job.host))
        self._update_row(job)

    def _update_row(self, job: Job) -> None:
        row = self._rows.get(job.id)
        if row is None or row >= self.table.rowCount():
            self._rebuild_table()
            return
        self.table.item(row, 0).setText(job.filename)
        self.table.item(row, 0).setToolTip(self._job_tooltip(job))
        self.table.item(row, 1).setText(job.group)
        self.table.item(row, 2).setText(human_size(job.size))
        bar = self._bars.get(job.id)
        if bar is not None:
            bar.setValue(int(job.progress * 10))
            bar.setFormat(f"{job.progress:.0f} %")
        self.table.item(row, 4).setText(
            f"{human_size(job.speed)}/s" if job.speed > 1024 else "–")
        status = self.table.item(row, 5)
        status.setText(STATUS_LABELS.get(job.status, job.status))
        status.setForeground(QColor(STATUS_COLORS.get(job.status, "#9aa1ad")))
        status.setToolTip(job.detail or job.error or "")
        self.table.item(row, 6).setText(job.host)
        self._apply_row_filter(job, row)

    @staticmethod
    def _job_tooltip(job: Job) -> str:
        text = f"{job.url}\n→ {job.dest}"
        if job.hash:
            text += f"\n{integrity.label(job.hash_algo)}: {job.hash}"
        if job.expected and job.hash:
            text += "\n✓ matches the expected checksum" if job.hash.lower() == job.expected[1].lower() \
                else "\n✗ does not match the expected checksum"
        return text

    def _on_job_added(self, job_id: str) -> None:
        if self._closing:
            return
        job = self.engine.jobs.get(job_id)
        if job is not None:
            self._add_row(job)
            self._rebuild_sidebar()

    def _on_job_updated(self, job_id: str) -> None:
        if self._closing:
            return
        job = self.engine.jobs.get(job_id)
        if job is not None:
            self._update_row(job)
            if job.status in ("queued", "paused", "done"):
                self._update_group_counts()

    def _on_job_removed(self, job_id: str) -> None:
        if self._closing:
            return
        self._rebuild_table()
        self._rebuild_sidebar()

    # -- Filter / sidebar ---------------------------------------------------
    def _matches(self, job: Job) -> bool:
        kind, value = self._filter
        if kind == "active":
            return job.status in ("downloading", "resolving")
        if kind == "queued":
            return job.status == "queued"
        if kind == "done":
            return job.status in ("done", "skipped")
        if kind == "error":
            return job.status == "error"
        if kind == "group":
            return job.group == value
        return True

    def _apply_row_filter(self, job: Job, row: int) -> None:
        self.table.setRowHidden(row, not self._matches(job))

    def _apply_filter(self) -> None:
        for job_id, row in self._rows.items():
            job = self.engine.jobs.get(job_id)
            if job is not None and row < self.table.rowCount():
                self._apply_row_filter(job, row)

    def _on_filter_changed(self, _row: int) -> None:
        sender = self.sender()
        source = sender if sender in (self.filters, self.groups) else self.filters
        item = source.currentItem()
        if item is None:
            return
        kind, value = item.data(Qt.ItemDataRole.UserRole)
        self._filter = (kind, value)
        if source is self.groups:
            self.filters.blockSignals(True)
            self.filters.clearSelection()
            self.filters.blockSignals(False)
        else:
            self.groups.blockSignals(True)
            self.groups.clearSelection()
            self.groups.blockSignals(False)
        self._apply_filter()

    def _rebuild_sidebar(self) -> None:
        current = self._filter
        self.groups.blockSignals(True)
        self.groups.clear()
        groups: dict[str, int] = {}
        for job in self.engine.jobs.values():
            groups[job.group] = groups.get(job.group, 0) + 1
        selected_row = -1
        for index, (name, count) in enumerate(sorted(groups.items())):
            item = QListWidgetItem(f"{name}  ({count})")
            item.setData(Qt.ItemDataRole.UserRole, ("group", name))
            item.setToolTip(name)
            self.groups.addItem(item)
            if current == ("group", name):
                selected_row = index
        if selected_row >= 0:
            self.groups.setCurrentRow(selected_row)
        self.groups.blockSignals(False)
        if current[0] == "group" and current[1] not in groups:
            self._filter = ("all", None)
            self.filters.setCurrentRow(0)

    def _update_group_counts(self) -> None:
        counts: dict[str, int] = {}
        for job in self.engine.jobs.values():
            counts[job.group] = counts.get(job.group, 0) + 1
        for index in range(self.groups.count()):
            item = self.groups.item(index)
            _, name = item.data(Qt.ItemDataRole.UserRole)
            if name in counts:
                item.setText(f"{name}  ({counts[name]})")

    # -- Actions ------------------------------------------------------------
    def _add_links(self) -> None:
        dialog = AddLinksDialog(self.settings, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        urls, base_dir, folder, skip = dialog.values()
        self.settings.download_dir = base_dir
        self.settings.skip_existing = skip
        self.settings.save()
        hashes = dialog.hashes()
        self.engine.add_batch(urls, base_dir, folder, skip, hashes)
        self.filters.setCurrentRow(0)
        message = f"{plural_links(len(urls))} added"
        if hashes:
            message += f" · {len(hashes)} checksums"
        self.statusBar().showMessage(message, 5000)

    def _selected_ids(self) -> list[str]:
        rows = sorted({index.row() for index in self.table.selectedIndexes()})
        reverse = {row: job_id for job_id, row in self._rows.items()}
        return [reverse[row] for row in rows if row in reverse]

    def _start(self) -> None:
        ids = self._selected_ids()
        if ids:
            for job_id in ids:
                self.engine.resume(job_id)
        else:
            self.engine.start_all()

    def _pause(self) -> None:
        ids = self._selected_ids()
        if ids:
            for job_id in ids:
                self.engine.pause(job_id)
        else:
            self.engine.pause_all()

    def _remove(self) -> None:
        ids = self._selected_ids()
        if not ids:
            return
        box = QMessageBox(self)
        box.setWindowTitle("Remove")
        box.setText(f"Remove {len(ids)} download(s)?")
        box.setInformativeText("Partial files can optionally be deleted from disk.")
        keep = box.addButton("List only", QMessageBox.ButtonRole.AcceptRole)
        delete = box.addButton("Delete partial files", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is keep:
            for job_id in ids:
                self.engine.remove(job_id, delete_files=False)
        elif box.clickedButton() is delete:
            for job_id in ids:
                self.engine.remove(job_id, delete_files=True)

    def _open_folder(self) -> None:
        ids = self._selected_ids()
        folder = self.settings.download_dir
        if ids:
            job = self.engine.jobs.get(ids[0])
            if job is not None:
                folder = job.folder
        os.makedirs(folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _settings(self) -> None:
        SettingsDialog(self.settings, self).exec()
        self._fill_adapter_combo()
        self._refresh_adapter()

    def _fill_adapter_combo(self) -> None:
        """List every adapter found on the machine, current one selected."""
        current = (self.settings.adapter or "").strip()
        self.adapter_combo.blockSignals(True)
        self.adapter_combo.clear()
        self.adapter_combo.addItem("No adapter", "")
        for name, address in network.adapters():
            self.adapter_combo.addItem(f"{name} · {address}" if address else name, name)
        index = self.adapter_combo.findData(current)
        if index < 0 and current:
            self.adapter_combo.addItem(current, current)
            index = self.adapter_combo.count() - 1
        self.adapter_combo.setCurrentIndex(max(0, index))
        self.adapter_combo.blockSignals(False)

    def _on_adapter_changed(self, _index: int) -> None:
        adapter = str(self.adapter_combo.currentData() or "")
        if adapter == (self.settings.adapter or "").strip():
            return
        self.settings.adapter = adapter
        self.settings.save()
        try:
            network.configure(adapter)
        except network.AdapterError as e:
            self.statusBar().showMessage(str(e), 6000)
        else:
            if not adapter and self.settings.require_adapter:
                self.statusBar().showMessage(
                    "No adapter selected – downloads stay blocked.", 6000)
            elif adapter:
                self.statusBar().showMessage(f"Traffic is bound to {adapter}.", 4000)
        self._refresh_adapter()

    def _refresh_adapter(self) -> None:
        """Show which adapter the app is pinned to (and whether it is up)."""
        adapter = (self.settings.adapter or "").strip()
        if not adapter:
            if self.settings.require_adapter:
                self.adapter_label.setText("Adapter: none – downloads blocked")
                self.adapter_label.setStyleSheet("color: #ef4444;")
            else:
                self.adapter_label.setText("Adapter: default route")
                self.adapter_label.setStyleSheet("color: #9aa1ad;")
            return
        try:
            address = network.resolve(adapter)
        except network.AdapterError:
            self.adapter_label.setText(f"Adapter: {adapter} – unavailable")
            self.adapter_label.setStyleSheet("color: #ef4444;")
            return
        self.adapter_label.setText(f"Adapter: {adapter} · {address}")
        self.adapter_label.setStyleSheet("color: #22c55e;")

    def _context_menu(self, position) -> None:
        ids = self._selected_ids()
        if not ids:
            return
        menu = QMenu(self)
        menu.addAction("Resume", lambda: [self.engine.resume(i) for i in ids])
        menu.addAction("Pause", lambda: [self.engine.pause(i) for i in ids])
        menu.addSeparator()
        menu.addAction("Open in folder", self._open_folder)
        menu.addAction("Copy link", self._copy_link)
        hashed = [self.engine.jobs[i] for i in ids if i in self.engine.jobs and self.engine.jobs[i].hash]
        if hashed:
            menu.addAction(f"Copy {integrity.label(hashed[0].hash_algo)}", self._copy_hash)
        menu.addSeparator()
        menu.addAction("Remove from list", lambda: [self.engine.remove(i) for i in ids])
        menu.exec(self.table.viewport().mapToGlobal(position))

    def _copy_link(self) -> None:
        from PyQt6.QtWidgets import QApplication

        ids = self._selected_ids()
        if not ids:
            return
        job = self.engine.jobs.get(ids[0])
        if job is not None:
            QApplication.clipboard().setText(job.resolved_url or job.url)
            self.statusBar().showMessage("Link copied", 3000)

    def _copy_hash(self) -> None:
        from PyQt6.QtWidgets import QApplication

        for job_id in self._selected_ids():
            job = self.engine.jobs.get(job_id)
            if job is not None and job.hash:
                QApplication.clipboard().setText(job.hash)
                self.statusBar().showMessage(f"{integrity.label(job.hash_algo)} copied", 3000)
                return

    # -- Status bar ---------------------------------------------------------
    def _done_folders(self) -> dict[str, str]:
        """Group -> folder for every group whose files are all finished."""
        groups: dict[str, list[Job]] = {}
        for job in self.engine.jobs.values():
            groups.setdefault(job.group, []).append(job)
        return {name: jobs[0].folder for name, jobs in groups.items()
                if all(j.status in ("done", "skipped") for j in jobs)}

    def _retry_failed(self) -> None:
        count = len(self.engine.retry_failed())
        if count:
            self.statusBar().showMessage(
                f"Retrying {plural_links(count)} …", 5000)

    def _extract_parts(self) -> None:
        done = self._done_folders()
        if not done:
            self.statusBar().showMessage(
                "Nothing to extract yet – all parts have to be downloaded first.", 5000)
            return
        folder = None
        for job_id in self._selected_ids():
            job = self.engine.jobs.get(job_id)
            if job is not None and job.group in done:
                folder = job.folder
                break
        ExtractDialog(folder or list(done.values())[-1], self).exec()

    def _tick(self) -> None:
        self._adapter_ticks += 1
        if self._adapter_ticks % 7 == 0:
            self._refresh_adapter()
        jobs = list(self.engine.jobs.values())
        active = [j for j in jobs if j.status in ("downloading", "resolving")]
        finished = [j for j in jobs if j.status in ("done", "skipped")]
        failed = [j for j in jobs if j.status == "error"]
        self.speed_label.setText(f"{human_size(self.engine.total_speed())}/s")
        self.count_label.setText(
            f"{len(jobs)} downloads · {len(active)} active · {len(finished)} done")
        self.retry_button.setEnabled(bool(failed))
        self.retry_button.setText(
            f"Retry failed ({len(failed)})" if failed else "Retry failed")

        done = self._done_folders()
        self.extract_button.setEnabled(bool(done))
        if done:
            name = sorted(done)[-1]
            tool = extract.find_tool()
            if tool is None:
                text = (f"All parts of “{name}” are downloaded. "
                        f"{extract.tool_hint()}")
            else:
                text = (f"All parts of “{name}” are downloaded – "
                        f"extract them with {tool.name}.")
            self.done_label.setText(text)
        else:
            self.done_label.setText("")

    # -- Shutdown -----------------------------------------------------------
    def closeEvent(self, event) -> None:
        self._closing = True
        try:
            self.engine.solver_state.disconnect()
            self.engine.log.disconnect()
        except TypeError:
            pass
        try:
            save_queue(self.engine.snapshot())
            self.settings.save()
        finally:
            self.engine.shutdown()
        event.accept()
