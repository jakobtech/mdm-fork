"""Acrylic theme of the app: the global stylesheet.

Glass is drawn, not borrowed: a painted backdrop (see glass.py) shines through
translucent panels, so the look does not depend on a platform blur API.
"""

from __future__ import annotations

import os
import tempfile

# Qt no longer draws the QSpinBox arrows or the checkbox tick once the widget
# is styled via QSS. So a few tiny SVG shapes are written next to it at startup
# (no extra asset needed in the build).
_ICON_DIR = os.path.join(tempfile.gettempdir(), "vireo-ui")


def _write_icon(name: str, svg: str) -> str:
    try:
        os.makedirs(_ICON_DIR, exist_ok=True)
        path = os.path.join(_ICON_DIR, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(svg)
        return path.replace("\\", "/")
    except OSError:
        return ""


_ARROW_UP = _write_icon(
    "arrow-up.svg",
    '<svg xmlns="http://www.w3.org/2000/svg" width="8" height="5" viewBox="0 0 8 5">'
    '<path fill="#aeb9cc" d="M4 0 8 5H0z"/></svg>',
)
_ARROW_DOWN = _write_icon(
    "arrow-down.svg",
    '<svg xmlns="http://www.w3.org/2000/svg" width="8" height="5" viewBox="0 0 8 5">'
    '<path fill="#aeb9cc" d="M0 0h8L4 5z"/></svg>',
)
_ARROW_RIGHT = _write_icon(
    "arrow-right.svg",
    '<svg xmlns="http://www.w3.org/2000/svg" width="5" height="8" viewBox="0 0 5 8">'
    '<path fill="#aeb9cc" d="M0 0l5 4-5 4z"/></svg>',
)
_CHECK = _write_icon(
    "check.svg",
    '<svg xmlns="http://www.w3.org/2000/svg" width="11" height="9" viewBox="0 0 11 9">'
    '<path fill="none" stroke="#ffffff" stroke-width="2" stroke-linecap="round" '
    'stroke-linejoin="round" d="M1.4 4.6 4.1 7.3 9.6 1.4"/></svg>',
)

STYLESHEET = ("""
* {
    font-family: "Segoe UI Variable Text", "Segoe UI", "SF Pro Text", "Inter",
                 "Noto Sans", "DejaVu Sans", sans-serif;
    font-size: 13px;
    color: #e9edf7;
}
QMainWindow, QDialog { background: #0a0e18; }
QWidget {
    selection-background-color: rgba(96, 140, 255, 150);
    selection-color: #ffffff;
}

/* -- Typography --------------------------------------------------------- */
QLabel#brand {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #4d7dff, stop:1 #9a6bff);
    border: 1px solid rgba(255, 255, 255, 70);
    border-radius: 12px;
    color: #ffffff;
    font-size: 17px;
    font-weight: 700;
}
QLabel#appTitle { font-size: 16px; font-weight: 600; }
QLabel#appSubtitle { color: #90a0ba; font-size: 11px; }
QLabel#h1 { font-size: 20px; font-weight: 700; }
QLabel#h2 { font-size: 14px; font-weight: 600; }
QLabel#section { color: #7e8da6; font-size: 10px; font-weight: 700; }
QLabel#muted { color: #93a0b8; }
QLabel#preview {
    background: rgba(8, 12, 20, 130);
    border: 1px solid rgba(255, 255, 255, 26);
    border-radius: 12px;
    padding: 10px 13px;
    color: #b7c4d9;
}

/* -- Glass surfaces ----------------------------------------------------- */
QFrame#card, QFrame#chip {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(255, 255, 255, 22), stop:1 rgba(255, 255, 255, 10));
    border: 1px solid rgba(255, 255, 255, 26);
    border-radius: 16px;
}
QFrame#chip { border-radius: 13px; }
QFrame#chip QLabel { background: transparent; }
QFrame#chip QComboBox {
    background: rgba(9, 14, 24, 110);
    border: 1px solid rgba(255, 255, 255, 20);
    border-radius: 9px;
    padding: 4px 8px;
}

/* -- Buttons ------------------------------------------------------------ */
QToolButton {
    background: rgba(255, 255, 255, 15);
    border: 1px solid rgba(255, 255, 255, 24);
    border-radius: 10px;
    padding: 8px 14px;
    color: #e9edf7;
}
QToolButton:hover {
    background: rgba(255, 255, 255, 28);
    border-color: rgba(255, 255, 255, 44);
}
QToolButton:pressed { background: rgba(255, 255, 255, 38); }
QToolButton:disabled { color: #6a7488; background: rgba(255, 255, 255, 8); }
QToolButton#primary {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #4d7dff, stop:1 #9a6bff);
    border: 1px solid rgba(255, 255, 255, 70);
    color: #ffffff;
    font-weight: 600;
    padding: 8px 18px;
}
QToolButton#primary:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #5f8bff, stop:1 #a97bff);
}

QPushButton {
    background: rgba(255, 255, 255, 15);
    border: 1px solid rgba(255, 255, 255, 24);
    border-radius: 10px;
    padding: 8px 16px;
}
QPushButton:hover { background: rgba(255, 255, 255, 28); }
QPushButton:pressed { background: rgba(255, 255, 255, 38); }
QPushButton:disabled { color: #6a7488; background: rgba(255, 255, 255, 7); }
QPushButton#primary {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #4d7dff, stop:1 #9a6bff);
    border: 1px solid rgba(255, 255, 255, 70);
    color: #ffffff;
    font-weight: 600;
}
QPushButton#primary:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #5f8bff, stop:1 #a97bff);
}

/* -- Inputs ------------------------------------------------------------- */
QLineEdit, QPlainTextEdit, QSpinBox, QComboBox {
    background: rgba(9, 14, 24, 130);
    border: 1px solid rgba(255, 255, 255, 24);
    border-radius: 10px;
    padding: 8px 10px;
    color: #e9edf7;
}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QComboBox:focus {
    border-color: rgba(111, 155, 255, 190);
    background: rgba(12, 19, 32, 170);
}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled { color: #6a7488; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background: #131b2b;
    border: 1px solid rgba(255, 255, 255, 34);
    border-radius: 10px;
    padding: 4px;
    outline: 0;
    selection-background-color: rgba(96, 140, 255, 150);
}
QSpinBox::up-button {
    subcontrol-origin: border; subcontrol-position: top right; width: 20px;
    background: rgba(255, 255, 255, 12);
    border-left: 1px solid rgba(255, 255, 255, 22);
    border-top-right-radius: 9px;
}
QSpinBox::down-button {
    subcontrol-origin: border; subcontrol-position: bottom right; width: 20px;
    background: rgba(255, 255, 255, 12);
    border-left: 1px solid rgba(255, 255, 255, 22);
    border-bottom-right-radius: 9px;
}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {
    background: rgba(255, 255, 255, 28);
}
QSpinBox::up-arrow { image: url("@ARROW_UP@"); width: 8px; height: 5px; }
QSpinBox::down-arrow { image: url("@ARROW_DOWN@"); width: 8px; height: 5px; }

QCheckBox { spacing: 10px; }
QCheckBox::indicator {
    width: 16px; height: 16px;
    border: 1px solid rgba(255, 255, 255, 44);
    border-radius: 5px;
    background: rgba(255, 255, 255, 12);
}
QCheckBox::indicator:hover { border-color: rgba(111, 155, 255, 180); }
QCheckBox::indicator:checked {
    border-color: rgba(255, 255, 255, 90);
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #4d7dff, stop:1 #9a6bff);
    image: url("@CHECK@");
}

/* -- List of downloads -------------------------------------------------- */
QTreeWidget {
    background: transparent;
    border: none;
    outline: 0;
    selection-background-color: transparent;
}
QTreeWidget::item {
    padding: 7px 4px;
    border: none;
    color: #dbe2f0;
}
QTreeWidget::item:hover { background: rgba(255, 255, 255, 11); }
QTreeWidget::item:selected { background: rgba(96, 140, 255, 46); color: #ffffff; }
QTreeWidget::branch { background: transparent; }
QTreeWidget::branch:has-children:closed { image: url("@ARROW_RIGHT@"); }
QTreeWidget::branch:has-children:open { image: url("@ARROW_DOWN@"); }
QHeaderView { background: transparent; }
QHeaderView::section {
    background: transparent;
    color: #7e8da6;
    border: none;
    border-bottom: 1px solid rgba(255, 255, 255, 18);
    padding: 8px 6px;
    font-size: 10px;
    font-weight: 700;
}

QProgressBar {
    background: rgba(255, 255, 255, 18);
    border: none;
    border-radius: 9px;
    text-align: center;
    color: #eef2fb;
    font-size: 10px;
    font-weight: 600;
    min-height: 18px;
    max-height: 18px;
}
QProgressBar::chunk {
    border-radius: 9px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #4d7dff, stop:1 #9a6bff);
}

/* -- Sidebar ------------------------------------------------------------ */
QListWidget {
    background: transparent;
    border: none;
    outline: 0;
    padding: 2px;
}
QListWidget::item {
    padding: 9px 12px;
    border-radius: 9px;
    color: #b9c4d8;
}
QListWidget::item:hover { background: rgba(255, 255, 255, 13); }
QListWidget::item:selected {
    background: rgba(96, 140, 255, 62);
    color: #ffffff;
}

/* -- Status bar, menus, scroll bars ------------------------------------- */
QStatusBar {
    background: rgba(255, 255, 255, 9);
    border-top: 1px solid rgba(255, 255, 255, 16);
    color: #93a0b8;
}
QStatusBar QLabel { color: #93a0b8; padding: 0 8px; background: transparent; }
QStatusBar::item { border: none; }
QSplitter::handle { background: transparent; }

QMenu {
    background: #131b2b;
    border: 1px solid rgba(255, 255, 255, 34);
    border-radius: 12px;
    padding: 6px;
}
QMenu::item { padding: 7px 22px; border-radius: 8px; }
QMenu::item:selected { background: rgba(96, 140, 255, 150); }
QMenu::separator { height: 1px; background: rgba(255, 255, 255, 22); margin: 5px 8px; }

QToolTip {
    background: #18202f;
    color: #e9edf7;
    border: 1px solid rgba(255, 255, 255, 34);
    padding: 6px 8px;
}

QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical {
    background: rgba(255, 255, 255, 46);
    border-radius: 4px;
    min-height: 30px;
}
QScrollBar::handle:vertical:hover { background: rgba(255, 255, 255, 78); }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal {
    background: rgba(255, 255, 255, 46);
    border-radius: 4px;
    min-width: 30px;
}
QScrollBar::handle:horizontal:hover { background: rgba(255, 255, 255, 78); }
""").replace("@ARROW_UP@", _ARROW_UP).replace("@ARROW_DOWN@", _ARROW_DOWN) \
    .replace("@ARROW_RIGHT@", _ARROW_RIGHT).replace("@CHECK@", _CHECK)
