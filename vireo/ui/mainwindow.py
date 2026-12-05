"""Main window of the app."""

from __future__ import annotations

import os

from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtGui import QColor, QDesktopServices, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QHBoxLayout, QHeaderView,
    QLabel, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
    QProgressBar, QPushButton, QSplitter, QSystemTrayIcon, QToolButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .. import APP_NAME, integrity, network, power
from ..batch import plural_links
from ..engine import DownloadManager, Job
from ..store import load_queue, save_queue
from .add_dialog import AddLinksDialog
from .glass import Backdrop, GlassCard, StatusPillDelegate
from .logo import BrandMark, app_icon
from .settings_dialog import SettingsDialog
from .sparkline import SpeedSpark
from .theme import stylesheet, theme_for

STATUS_LABELS = {
    "queued": "Queued",
    "retrying": "Retrying",
    "resolving": "Resolving",
    "downloading": "Downloading",
    "paused": "Paused",
    "done": "Done",
    "error": "Error",
    "skipped": "Skipped",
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
        self.theme = theme_for(settings.theme)
        self.engine = DownloadManager(settings, self)
        self._items: dict[str, QTreeWidgetItem] = {}
        self._groups: dict[str, QTreeWidgetItem] = {}
        self._bars: dict[str, QProgressBar] = {}
        self._group_bars: dict[str, QProgressBar] = {}
        self._expanded: set[str] = set()
        self._filter = ("all", None)
        self._closing = False
        self._shutdown_pending = False
        self._quitting = False
        self._tray: QSystemTrayIcon | None = None
        self._notified_errors: set[str] = set()
        self._shortcuts: list[QShortcut] = []

        self.setWindowTitle(f"{APP_NAME} – Batch downloader")
        self.setWindowIcon(app_icon(self.theme))
        self.resize(1200, 760)
        self.setMinimumSize(1000, 560)

        self._build_ui()
        self._connect()
        self._bind_shortcuts()
        self.engine.restore(load_queue())
        self._rebuild_table()
        self._rebuild_sidebar()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(700)
        self._adapter_ticks = 0
        self._fill_adapter_combo()
        self._refresh_adapter()
        self._build_tray()
        self._tick()

    # -- Layout -------------------------------------------------------------
    def _build_ui(self) -> None:
        self.backdrop = Backdrop(self.theme)
        root = QVBoxLayout(self.backdrop)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())
        root.addWidget(self._build_body(), 1)
        self.setCentralWidget(self.backdrop)

        self.speed_label = QLabel("0 B/s")
        self.speed_label.setMinimumWidth(110)
        self.speed_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.count_label = QLabel("0 downloads")
        self.log_label = QLabel("")
        self.solver_label = QLabel("")
        self.adapter_label = QLabel("")
        self.schedule_label = QLabel("")
        status = self.statusBar()
        status.setSizeGripEnabled(False)
        status.addWidget(self.count_label)
        status.addWidget(self.log_label, 1)
        status.addWidget(self.solver_label)
        status.addPermanentWidget(self.schedule_label)
        status.addPermanentWidget(self.adapter_label)
        status.addPermanentWidget(QLabel("Total:"))
        status.addPermanentWidget(self.speed_label)

    def _build_header(self) -> QWidget:
        """App mark, the adapter chip and settings in one floating glass bar."""
        area = QWidget()
        outer = QVBoxLayout(area)
        outer.setContentsMargins(16, 16, 16, 0)
        outer.setSpacing(0)

        bar = GlassCard()
        row = QHBoxLayout(bar)
        row.setContentsMargins(14, 10, 14, 10)
        row.setSpacing(12)

        self.brand = BrandMark(self.theme, 36)
        row.addWidget(self.brand)

        titles = QVBoxLayout()
        titles.setSpacing(0)
        title = QLabel(APP_NAME)
        title.setObjectName("appTitle")
        subtitle = QLabel("Batch downloader with an adapter lock")
        subtitle.setObjectName("appSubtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        row.addLayout(titles)
        row.addStretch(1)

        chip = GlassCard(object_name="chip")
        chip_row = QHBoxLayout(chip)
        chip_row.setContentsMargins(12, 4, 6, 4)
        chip_row.setSpacing(8)
        caption = QLabel("ADAPTER")
        caption.setObjectName("section")
        chip_row.addWidget(caption)
        self.adapter_combo = QComboBox()
        self.adapter_combo.setMinimumWidth(215)
        self.adapter_combo.setToolTip(
            "Every connection is bound to this interface. Nothing is downloaded "
            "while no adapter is selected.")
        chip_row.addWidget(self.adapter_combo)
        row.addWidget(chip)

        row.addWidget(self._tool_button("Settings", self._settings))
        outer.addWidget(bar)
        return area

    def _build_body(self) -> QWidget:
        area = QWidget()
        outer = QHBoxLayout(area)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(12)
        splitter.setChildrenCollapsible(False)

        # -- Sidebar --------------------------------------------------------
        side = GlassCard()
        side.setMinimumWidth(210)
        side.setMaximumWidth(340)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(10, 14, 10, 12)
        side_layout.setSpacing(4)

        header = QLabel("LIBRARY")
        header.setObjectName("section")
        header.setContentsMargins(8, 0, 0, 0)
        side_layout.addWidget(header)

        self.filters = QListWidget()
        self.filters.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for key, label in FILTERS:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, (key, None))
            self.filters.addItem(item)
        self.filters.setCurrentRow(0)
        side_layout.addWidget(self.filters, 1)

        groups_header = QLabel("GROUPS")
        groups_header.setObjectName("section")
        groups_header.setContentsMargins(8, 10, 0, 0)
        side_layout.addWidget(groups_header)

        self.groups = QListWidget()
        self.groups.setObjectName("groups")
        self.groups.setFixedHeight(190)
        self.groups.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side_layout.addWidget(self.groups)
        splitter.addWidget(side)

        # -- Downloads ------------------------------------------------------
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(12)

        actions = GlassCard()
        action_row = QHBoxLayout(actions)
        action_row.setContentsMargins(12, 10, 12, 10)
        action_row.setSpacing(8)
        action_row.addWidget(
            self._tool_button("+  Add links", self._add_links, primary=True))
        action_row.addSpacing(4)
        action_row.addWidget(self._tool_button("Start", self._start))
        action_row.addWidget(self._tool_button("Pause", self._pause))
        action_row.addWidget(self._tool_button("Remove", self._remove))
        action_row.addWidget(self._tool_button("Open folder", self._open_folder))
        action_row.addStretch(1)
        self.spark = SpeedSpark(self.theme)
        action_row.addWidget(self.spark)
        right_layout.addWidget(actions)

        content = GlassCard()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(10, 12, 10, 10)
        content_layout.setSpacing(8)

        head = QHBoxLayout()
        head.setContentsMargins(6, 0, 4, 0)
        head.setSpacing(10)
        list_title = QLabel("Downloads")
        list_title.setObjectName("h2")
        head.addWidget(list_title)
        self.list_count = QLabel("0 files")
        self.list_count.setObjectName("muted")
        head.addWidget(self.list_count)
        head.addStretch(1)
        self.retry_button = QPushButton("Retry failed")
        self.retry_button.setEnabled(False)
        self.retry_button.setToolTip("Download every file that ended in an error again")
        self.retry_button.clicked.connect(self._retry_failed)
        head.addWidget(self.retry_button)
        content_layout.addLayout(head)

        # One row per game; its parts sit inside and only show when it is opened.
        self.tree = QTreeWidget()
        self.tree.setColumnCount(len(self.COLUMNS))
        self.tree.setHeaderLabels(self.COLUMNS)
        self.tree.setRootIsDecorated(True)
        self.tree.setIndentation(14)
        self.tree.setAnimated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.setItemDelegateForColumn(5, StatusPillDelegate(self._selection_tint(), self.tree))

        header_view = self.tree.header()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for index, width in ((1, 72), (2, 70), (3, 144), (4, 82), (5, 156), (6, 92)):
            header_view.setSectionResizeMode(index, QHeaderView.ResizeMode.Fixed)
            self.tree.setColumnWidth(index, width)
        content_layout.addWidget(self.tree, 1)
        right_layout.addWidget(content, 1)

        splitter.addWidget(right)
        splitter.setSizes([230, 940])
        outer.addWidget(splitter)
        return area

    def _tool_button(self, text: str, slot, primary: bool = False) -> QToolButton:
        button = QToolButton()
        button.setText(text)
        button.clicked.connect(slot)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        if primary:
            button.setObjectName("primary")
        return button

    def _bind_shortcuts(self) -> None:
        """Keyboard control: Space pauses/resumes, Delete removes, Ctrl+O opens."""
        def bind(key: str, slot, widget=None) -> None:
            shortcut = QShortcut(QKeySequence(key), widget or self)
            shortcut.setContext(
                Qt.ShortcutContext.WidgetWithChildrenShortcut if widget is not None
                else Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(slot)
            self._shortcuts.append(shortcut)

        bind("Space", self._toggle_selected, self.tree)
        bind("Delete", self._remove, self.tree)
        bind("Esc", self.tree.clearSelection)
        bind("Ctrl+O", self._open_folder)
        bind("Ctrl+R", self._retry_failed)
        self.tree.setToolTip(
            "Shift/Ctrl selects several files · Space pauses or resumes · "
            "Delete removes · Ctrl+O opens the folder")

    def _toggle_selected(self) -> None:
        """Space: pause what is running, resume what is not (or the whole list)."""
        ids = self._selected_ids()
        if not ids:
            running = [job for job in self.engine.jobs.values()
                       if job.status in ("downloading", "resolving", "queued", "retrying")]
            if running:
                self.engine.pause_all()
            else:
                self.engine.start_all()
            return
        running = any(self.engine.jobs[i].status in
                      ("downloading", "resolving", "queued", "retrying") for i in ids)
        for job_id in ids:
            if running:
                self.engine.pause(job_id)
            else:
                self.engine.resume(job_id)

    def _connect(self) -> None:
        self.engine.job_added.connect(self._on_job_added)
        self.engine.job_updated.connect(self._on_job_updated)
        self.engine.jobs_removed.connect(self._on_jobs_removed)
        self.engine.all_finished.connect(self._on_all_finished)
        self.engine.solver_state.connect(self.solver_label.setText)
        self.engine.log.connect(self.log_label.setText)

        self.filters.currentRowChanged.connect(self._on_filter_changed)
        self.groups.currentRowChanged.connect(self._on_filter_changed)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.tree.itemExpanded.connect(self._on_group_expanded)
        self.tree.itemCollapsed.connect(self._on_group_collapsed)
        self.adapter_combo.currentIndexChanged.connect(self._on_adapter_changed)

    # -- Tree ---------------------------------------------------------------
    def _rebuild_table(self) -> None:
        self.tree.blockSignals(True)
        self.tree.clear()
        self._items.clear()
        self._groups.clear()
        self._bars.clear()
        self._group_bars.clear()
        for job_id in list(self.engine.order):
            job = self.engine.jobs.get(job_id)
            if job is not None:
                self._add_row(job)
        for name, item in self._groups.items():
            item.setExpanded(name in self._expanded)
        self.tree.blockSignals(False)
        for name in self._groups:
            self._update_group(name)
        self._apply_filter()

    def _group_item(self, name: str) -> QTreeWidgetItem:
        """The row of a game – created the first time one of its parts arrives."""
        item = self._groups.get(name)
        if item is not None:
            return item
        item = QTreeWidgetItem([name])
        font = item.font(0)
        font.setBold(True)
        item.setFont(0, font)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        self.tree.addTopLevelItem(item)
        bar = QProgressBar()
        bar.setRange(0, 1000)
        bar.setValue(0)
        bar.setFormat("0 %")
        bar.setTextVisible(True)
        bar.setFixedHeight(18)
        self.tree.setItemWidget(item, 3, bar)
        self._group_bars[name] = bar
        self._groups[name] = item
        item.setExpanded(name in self._expanded)
        return item

    def _add_row(self, job: Job) -> None:
        parent = self._group_item(job.group)
        item = QTreeWidgetItem(["", "", "", "", "", "", ""])
        item.setData(0, Qt.ItemDataRole.UserRole, job.id)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        parent.addChild(item)
        self._items[job.id] = item

        bar = QProgressBar()
        bar.setRange(0, 1000)
        bar.setValue(0)
        bar.setFormat("0 %")
        bar.setTextVisible(True)
        bar.setFixedHeight(18)
        self.tree.setItemWidget(item, 3, bar)
        self._bars[job.id] = bar
        self._fill_job_item(job, item)

    def _fill_job_item(self, job: Job, item: QTreeWidgetItem) -> None:
        item.setText(0, job.filename)
        item.setToolTip(0, self._job_tooltip(job))
        item.setText(1, job.group)
        item.setText(2, human_size(job.size))
        bar = self._bars.get(job.id)
        if bar is not None:
            bar.setValue(int(job.progress * 10))
            bar.setFormat(f"{job.progress:.0f} %")
            self._paint_progress(bar, job.status)
        item.setText(4, f"{human_size(job.speed)}/s" if job.speed > 1024 else "–")
        item.setText(5, STATUS_LABELS.get(job.status, job.status))
        item.setForeground(
            5, QColor(self.theme.status.get(job.status, self.theme.tokens["muted"])))
        item.setToolTip(5, job.detail or job.error or "")
        item.setText(6, job.host)

    def _paint_progress(self, bar: QProgressBar, status: str) -> None:
        """Colour the bar by state when the theme asks for it (Mono does)."""
        colour = self.theme.progress.get(status, "")
        if bar.property("statusColour") == colour:
            return
        bar.setProperty("statusColour", colour)
        bar.setStyleSheet(
            f"QProgressBar::chunk {{ background: {colour}; border-radius: 9px; }}"
            if colour else "")

    def _update_row(self, job: Job) -> None:
        item = self._items.get(job.id)
        if item is None:
            self._rebuild_table()
            return
        self._fill_job_item(job, item)
        self._apply_row_filter(job, item)
        self._update_group(job.group)

    def _update_group(self, name: str) -> None:
        """Summary row of a game: parts, total size, overall progress and state."""
        item = self._groups.get(name)
        if item is None:
            return
        jobs = [self.engine.jobs[job_id] for job_id in self.engine.order
                if job_id in self._items and self.engine.jobs[job_id].group == name]
        if not jobs:
            return
        total = sum(job.size for job in jobs)
        if total:
            percent = min(100.0, sum(min(job.downloaded, job.size or 0) for job in jobs)
                          * 100.0 / total)
        else:
            percent = sum(job.progress for job in jobs) / len(jobs)
        bar = self._group_bars.get(name)
        if bar is not None:
            bar.setValue(int(percent * 10))
            bar.setFormat(f"{percent:.0f} %")
        item.setText(1, "1 part" if len(jobs) == 1 else f"{len(jobs)} parts")
        item.setText(2, human_size(total) if total else "–")
        speed = sum(job.speed for job in jobs)
        item.setText(4, f"{human_size(speed)}/s" if speed > 1024 else "–")
        text, color = self._group_summary(jobs)
        item.setText(5, text)
        item.setForeground(5, QColor(color))
        item.setText(6, self._group_hosts(jobs))
        item.setToolTip(0, jobs[0].folder)

    def _group_summary(self, jobs: list[Job]) -> tuple[str, str]:
        groups = (
            ("active", ("downloading", "resolving")),
            ("retrying", ("retrying",)),
            ("queued", ("queued",)),
            ("failed", ("error",)),
            ("paused", ("paused",)),
            ("done", ("done", "skipped")),
        )
        counts: dict[str, int] = {}
        labels: list[str] = []
        for label, statuses in groups:
            count = sum(1 for job in jobs if job.status in statuses)
            counts[label] = count
            if count:
                labels.append(f"{count} {label}")
        if counts["active"]:
            color = self.theme.status["downloading"]
        elif counts["failed"]:
            color = self.theme.status["error"]
        elif counts["done"] == len(jobs):
            color = self.theme.status["done"]
        elif counts["retrying"]:
            color = self.theme.status["retrying"]
        else:
            color = self.theme.tokens["muted"]
        return " · ".join(labels[:2]) or "–", color

    @staticmethod
    def _group_hosts(jobs: list[Job]) -> str:
        hosts = {job.host for job in jobs if job.host}
        if not hosts:
            return ""
        return next(iter(hosts)) if len(hosts) == 1 else f"{len(hosts)} hosts"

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
            self._update_group(job.group)
            self._apply_filter()
            self._rebuild_sidebar()

    def _on_job_updated(self, job_id: str) -> None:
        if self._closing:
            return
        job = self.engine.jobs.get(job_id)
        if job is not None:
            self._update_row(job)
            if job.status in ("queued", "paused", "done", "retrying"):
                self._update_group_counts()

    def _on_jobs_removed(self, _job_ids) -> None:
        if self._closing:
            return
        self._rebuild_table()
        self._rebuild_sidebar()

    def _on_group_expanded(self, item: QTreeWidgetItem) -> None:
        if not item.data(0, Qt.ItemDataRole.UserRole):
            self._expanded.add(item.text(0))

    def _on_group_collapsed(self, item: QTreeWidgetItem) -> None:
        if not item.data(0, Qt.ItemDataRole.UserRole):
            self._expanded.discard(item.text(0))

    def _on_item_double_clicked(self, item: QTreeWidgetItem, _column: int = 0) -> None:
        # A game row opens/closes itself; double-clicking a part opens its folder.
        if item.data(0, Qt.ItemDataRole.UserRole):
            self._open_folder()

    # -- Filter / sidebar ---------------------------------------------------
    def _matches(self, job: Job) -> bool:
        kind, value = self._filter
        if kind == "active":
            return job.status in ("downloading", "resolving")
        if kind == "queued":
            return job.status in ("queued", "retrying")
        if kind == "done":
            return job.status in ("done", "skipped")
        if kind == "error":
            return job.status == "error"
        if kind == "group":
            return job.group == value
        return True

    def _apply_row_filter(self, job: Job, item: QTreeWidgetItem) -> None:
        item.setHidden(not self._matches(job))

    def _apply_filter(self) -> None:
        for job_id, item in self._items.items():
            job = self.engine.jobs.get(job_id)
            if job is not None:
                self._apply_row_filter(job, item)
        for item in self._groups.values():
            visible = any(not item.child(index).isHidden()
                          for index in range(item.childCount()))
            item.setHidden(not visible)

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
        """Job ids of the selection – picking a game picks all of its parts."""
        ids: list[str] = []
        for item in self.tree.selectedItems():
            job_id = item.data(0, Qt.ItemDataRole.UserRole)
            if job_id:
                if job_id in self.engine.jobs:
                    ids.append(job_id)
                continue
            for index in range(item.childCount()):
                child_id = item.child(index).data(0, Qt.ItemDataRole.UserRole)
                if child_id in self.engine.jobs:
                    ids.append(child_id)
        return list(dict.fromkeys(ids))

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
            self.engine.remove_many(ids, delete_files=False)
        elif box.clickedButton() is delete:
            self.engine.remove_many(ids, delete_files=True)

    def _open_folder(self) -> None:
        ids = self._selected_ids()
        folder = self.settings.download_dir
        if ids:
            job = self.engine.jobs.get(ids[0])
            if job is not None:
                folder = job.folder
        os.makedirs(folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _selection_tint(self) -> QColor:
        """Row highlight behind the status pill, in the theme's accent colour."""
        tint = QColor(self.theme.tokens["chunk_from"])
        tint.setAlpha(56)
        return tint

    def _apply_theme(self) -> None:
        """Switch window, backdrop, logo, pills and status colours over."""
        self.theme = theme_for(self.settings.theme)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(stylesheet(self.theme))
        self.backdrop.set_theme(self.theme)
        self.brand.set_theme(self.theme)
        self.setWindowIcon(app_icon(self.theme))
        self.tree.setItemDelegateForColumn(
            5, StatusPillDelegate(self._selection_tint(), self.tree))
        self._rebuild_table()
        self._refresh_adapter()
        self.spark.set_theme(self.theme)
        if self._tray is not None:
            self._tray.setIcon(app_icon(self.theme))

    def _settings(self) -> None:
        previous = (self.settings.adapter or "").strip()
        theme_before = self.settings.theme
        SettingsDialog(self.settings, self).exec()
        adapter = (self.settings.adapter or "").strip()
        if (self.settings.theme or "") != (theme_before or ""):
            self._apply_theme()
        # Pause first, bind second: between the two no job may dial out again.
        self._pause_for_binding(previous, adapter)
        self._fill_adapter_combo()
        self._refresh_adapter()
        if adapter != previous:
            try:
                network.configure(adapter)
            except network.AdapterError as e:
                self.statusBar().showMessage(str(e), 6000)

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
        previous = (self.settings.adapter or "").strip()
        adapter = str(self.adapter_combo.currentData() or "").strip()
        if adapter == previous:
            return
        # Pause first, bind second: between the two no job may dial out again.
        self._pause_for_binding(previous, adapter)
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

    def _pause_for_binding(self, previous: str, adapter: str) -> None:
        """Stop running jobs before the adapter they were bound to changes.

        Sockets that are already open keep their binding, but every new
        connection would use the new adapter – or, with none selected, the
        default route. Pausing first means no job can dial out over a route the
        user did not pick; pressing Start re-binds and continues.
        """
        if (adapter or "").strip() == (previous or "").strip():
            return
        running = [job for job in self.engine.jobs.values()
                   if job.status in ("downloading", "resolving", "queued", "retrying")]
        if not running:
            return
        self.engine.pause_all()
        self.statusBar().showMessage(
            "Network adapter changed – downloads paused. Press Start to continue.", 8000)

    def _refresh_adapter(self) -> None:
        """Show which adapter the app is pinned to (and whether it is up)."""
        adapter = (self.settings.adapter or "").strip()
        if not adapter:
            if self.settings.require_adapter:
                self.adapter_label.setText("Adapter: none – downloads blocked")
                self.adapter_label.setStyleSheet(f"color: {self.theme.status['error']};")
            else:
                self.adapter_label.setText("Adapter: default route")
                self.adapter_label.setStyleSheet(f"color: {self.theme.tokens['muted']};")
            return
        try:
            address = network.resolve(adapter)
        except network.AdapterError:
            self.adapter_label.setText(f"Adapter: {adapter} – unavailable")
            self.adapter_label.setStyleSheet(f"color: {self.theme.status['error']};")
            return
        self.adapter_label.setText(f"Adapter: {adapter} · {address}")
        self.adapter_label.setStyleSheet(f"color: {self.theme.status['done']};")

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
        menu.addAction("Remove from list", lambda: self.engine.remove_many(ids))
        menu.exec(self.tree.viewport().mapToGlobal(position))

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
    def _retry_failed(self) -> None:
        count = len(self.engine.retry_failed())
        if count:
            self.statusBar().showMessage(
                f"Retrying {plural_links(count)} …", 5000)

    def _tick(self) -> None:
        self._adapter_ticks += 1
        if self._adapter_ticks % 7 == 0:
            self._refresh_adapter()
        self._schedule_tick()
        jobs = list(self.engine.jobs.values())
        active = [j for j in jobs if j.status in ("downloading", "resolving")]
        finished = [j for j in jobs if j.status in ("done", "skipped")]
        failed = [j for j in jobs if j.status == "error"]
        speed = self.engine.total_speed()
        self.speed_label.setText(f"{human_size(speed)}/s")
        self.spark.push(speed)
        self.count_label.setText(
            f"{len(jobs)} downloads · {len(active)} active · {len(finished)} done")
        self.list_count.setText("1 file" if len(jobs) == 1 else f"{len(jobs)} files")
        self.retry_button.setEnabled(bool(failed))
        self.retry_button.setText(
            f"Retry failed ({len(failed)})" if failed else "Retry failed")
        self._update_tray(jobs, speed)
        self._notify_errors(failed)

    def _schedule_tick(self) -> None:
        """Pause outside the download window and show what the window is doing."""
        self.engine.check_schedule()
        text = self.engine.window_text()
        self.schedule_label.setText(text)
        if text:
            status = "downloading" if self.engine.window_is_open() else "paused"
            self.schedule_label.setStyleSheet(
                f"color: {self.theme.status[status]};")
        else:
            self.schedule_label.setStyleSheet("")

    # -- Tray and notifications ---------------------------------------------
    def _build_tray(self) -> None:
        """A tray icon with the queue controls; skipped on systems without one."""
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(app_icon(self.theme), self)
        tray.setToolTip(APP_NAME)
        menu = QMenu()
        menu.addAction("Show Vireo", self._show_window)
        menu.addAction("Add links…", self._tray_add)
        menu.addSeparator()
        menu.addAction("Pause all", self.engine.pause_all)
        menu.addAction("Resume all", self.engine.start_all)
        menu.addSeparator()
        menu.addAction("Quit", self._quit)
        tray.setContextMenu(menu)
        tray.activated.connect(self._tray_activated)
        tray.show()
        self._tray = tray

    def _show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _tray_add(self) -> None:
        self._show_window()
        self._add_links()

    def _tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self._show_window()

    def _quit(self) -> None:
        self._quitting = True
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _notify(self, title: str, message: str,
                icon=QSystemTrayIcon.MessageIcon.Information) -> None:
        """One OS notification, when the system has a tray and the user wants them."""
        if self._tray is None or not self.settings.notifications:
            return
        self._tray.showMessage(title, message, icon, 6000)

    def _notify_errors(self, failed: list[Job]) -> None:
        """Tell about each new failure once, not on every window tick."""
        fresh = [job for job in failed if job.id not in self._notified_errors]
        self._notified_errors.intersection_update({job.id for job in failed})
        if not fresh or self._tray is None or not self.settings.notifications:
            return
        self._notified_errors.update(job.id for job in fresh)
        title = ("1 download failed" if len(fresh) == 1
                 else f"{len(fresh)} downloads failed")
        message = fresh[0].error or "Open Vireo for details"
        self._notify(title, message[:220], QSystemTrayIcon.MessageIcon.Warning)

    def _update_tray(self, jobs: list[Job], speed: float) -> None:
        if self._tray is None:
            return
        total = sum(job.size for job in jobs)
        moved = sum(min(job.downloaded, job.size) for job in jobs if job.size)
        percent = int(moved * 100 / total) if total else 0
        self._tray.setToolTip(
            f"{APP_NAME} – {percent} % · {human_size(speed)}/s")

    # -- Shutdown -----------------------------------------------------------
    # -- Shutdown -----------------------------------------------------------
    def _on_all_finished(self) -> None:
        """Every file is done – power the machine off if the user asked for it."""
        if self._closing or self._shutdown_pending:
            return
        done = [job for job in self.engine.jobs.values()
                if job.status in ("done", "skipped")]
        size = human_size(sum(job.size for job in done))
        self._notify("All downloads finished",
                     f"{len(done)} files · {size}" if done else "The list is empty")
        if not self.settings.shutdown_when_done or not self.engine.jobs:
            return
        self._shutdown_pending = True
        try:
            self._ask_shutdown()
        finally:
            self._shutdown_pending = False

    def _ask_shutdown(self) -> None:
        """Countdown with a cancel button, then hand over to the system."""
        box = QMessageBox(self)
        box.setWindowTitle("All downloads finished")
        box.setIcon(QMessageBox.Icon.Information)
        keep = box.addButton("Keep the PC on", QMessageBox.ButtonRole.RejectRole)
        box.addButton("Shut down now", QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(keep)
        box.setEscapeButton(keep)
        remaining = {"seconds": power.DELAY_SECONDS}

        def text() -> str:
            return ("Every download in the list is finished.\n\n"
                    f"The computer shuts down in {remaining['seconds']} s.")

        def tick() -> None:
            remaining["seconds"] -= 1
            if remaining["seconds"] <= 0:
                timer.stop()
                box.done(int(QMessageBox.DialogCode.Accepted))
                return
            box.setText(text())

        timer = QTimer(box)
        timer.timeout.connect(tick)
        timer.start(1000)
        box.setText(text())
        box.exec()
        timer.stop()
        if box.clickedButton() is keep:
            self.statusBar().showMessage("Shutdown cancelled.", 5000)
            return
        try:  # leave a consistent queue behind if the power stays on
            save_queue(self.engine.snapshot())
            self.settings.save()
        except OSError:
            pass
        try:
            used = power.shutdown()
        except RuntimeError as error:
            QMessageBox.warning(self, "Could not shut down", str(error))
            return
        self.statusBar().showMessage(f"Shutting the computer down ({used}) …", 8000)

    def closeEvent(self, event) -> None:
        if (self._tray is not None and self.settings.close_to_tray
                and not self._quitting):
            self.hide()
            self._notify(APP_NAME, "Vireo keeps downloading in the background.")
            event.ignore()
            return
        self._quitting = True
        self._closing = True
        if self._tray is not None:
            self._tray.hide()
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
