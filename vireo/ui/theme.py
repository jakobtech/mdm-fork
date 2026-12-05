"""Dark theme of the app."""

from __future__ import annotations

import os
import tempfile

# Qt no longer draws the QSpinBox arrows once the widget is styled via QSS.
# So two tiny SVG arrows are written next to it at startup (no extra asset
# needed in the build).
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
    '<path fill="#c6ccd8" d="M4 0 8 5H0z"/></svg>',
)
_ARROW_DOWN = _write_icon(
    "arrow-down.svg",
    '<svg xmlns="http://www.w3.org/2000/svg" width="8" height="5" viewBox="0 0 8 5">'
    '<path fill="#c6ccd8" d="M0 0h8L4 5z"/></svg>',
)
_ARROW_RIGHT = _write_icon(
    "arrow-right.svg",
    '<svg xmlns="http://www.w3.org/2000/svg" width="5" height="8" viewBox="0 0 5 8">'
    '<path fill="#c6ccd8" d="M0 0l5 4-5 4z"/></svg>',
)

STYLESHEET = ("""
* {
    font-family: "Segoe UI", "Inter", "Noto Sans", "DejaVu Sans", sans-serif;
    font-size: 13px;
}
QMainWindow, QDialog { background: #16171b; }
QWidget { color: #e6e8ee; }

QLabel#h1 { font-size: 19px; font-weight: 600; }
QLabel#muted { color: #9aa1ad; }
QLabel#preview {
    background: #1b1d23; border: 1px solid #2a2d35; border-radius: 6px;
    padding: 9px 11px; color: #b9c0cc;
}
QLabel#sideHeader { color: #6f7787; font-size: 11px; font-weight: 700; padding: 10px 8px 4px 8px; }

QWidget#toolbar { background: #1b1d23; border-bottom: 1px solid #2a2d35; }
QWidget#footer { background: #1b1d23; border-top: 1px solid #2a2d35; }
QWidget#toolbar QComboBox, QWidget#footer QPushButton { padding: 5px 9px; }

QToolButton {
    background: transparent; border: 1px solid transparent; border-radius: 6px;
    padding: 7px 12px; color: #dfe3ea;
}
QToolButton:hover { background: #262a33; }
QToolButton:pressed { background: #2f343f; }
QToolButton#primary { background: #2f6fed; border-color: #2f6fed; color: #ffffff; font-weight: 600; }
QToolButton#primary:hover { background: #3d7bf5; }

QTreeWidget {
    background: #16171b; border: none; outline: 0;
    selection-background-color: #22304a; selection-color: #ffffff;
}
QTreeWidget::item { border-bottom: 1px solid #202329; padding: 9px 4px; }
QTreeWidget::item:selected { background: #22304a; color: #ffffff; }
QTreeWidget::branch { background: transparent; }
QTreeWidget::branch:has-children:closed { image: url("@ARROW_RIGHT@"); }
QTreeWidget::branch:has-children:open { image: url("@ARROW_DOWN@"); }
QHeaderView::section {
    background: #1b1d23; color: #8f97a5; border: none;
    border-bottom: 1px solid #2a2d35; padding: 9px 6px;
    font-size: 11px; font-weight: 700;
}

QProgressBar {
    background: #242832; border: none; border-radius: 5px;
    text-align: center; color: #cfd6e3; font-size: 11px;
}
QProgressBar::chunk { background: #2f6fed; border-radius: 5px; }

QLineEdit, QPlainTextEdit, QSpinBox, QComboBox {
    background: #1b1d23; border: 1px solid #2a2d35; border-radius: 6px;
    padding: 7px 9px; selection-background-color: #2f6fed;
}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QComboBox:focus { border-color: #3d7bf5; }
QComboBox::drop-down { border: none; width: 20px; }
QComboBox QAbstractItemView {
    background: #1f2229; border: 1px solid #2f343f; color: #e6e8ee;
    selection-background-color: #2f6fed; outline: 0; padding: 4px;
}

QSpinBox::up-button {
    subcontrol-origin: border; subcontrol-position: top right; width: 18px;
    background: #20242c; border-left: 1px solid #2a2d35;
    border-top-right-radius: 5px;
}
QSpinBox::down-button {
    subcontrol-origin: border; subcontrol-position: bottom right; width: 18px;
    background: #20242c; border-left: 1px solid #2a2d35;
    border-bottom-right-radius: 5px;
}
QSpinBox::up-button:hover, QSpinBox::down-button:hover { background: #2b3140; }
QSpinBox::up-arrow { image: url("@ARROW_UP@"); width: 8px; height: 5px; }
QSpinBox::down-arrow { image: url("@ARROW_DOWN@"); width: 8px; height: 5px; }

QPushButton {
    background: #262a33; border: 1px solid #333845; border-radius: 6px; padding: 7px 14px;
}
QPushButton:hover { background: #2e333e; }
QPushButton:disabled { color: #6b7280; }
QPushButton#primary { background: #2f6fed; border-color: #2f6fed; color: #ffffff; font-weight: 600; }
QPushButton#primary:hover { background: #3d7bf5; }

QListWidget {
    background: #1b1d23; border: none; border-right: 1px solid #2a2d35;
    padding: 6px; outline: 0;
}
QListWidget#groups { background: #17181c; }
QListWidget::item { padding: 8px 10px; border-radius: 6px; color: #c6ccd8; }
QListWidget::item:selected { background: #26324a; color: #ffffff; }
QListWidget::item:hover { background: #22262e; }

QStatusBar { background: #1b1d23; border-top: 1px solid #2a2d35; color: #9aa1ad; }
QStatusBar QLabel { color: #9aa1ad; padding: 0 8px; }
QSplitter::handle { background: #202329; }

QMenu { background: #1f2229; border: 1px solid #2f343f; padding: 4px; }
QMenu::item { padding: 6px 20px; border-radius: 4px; }
QMenu::item:selected { background: #2f6fed; }

QCheckBox::indicator {
    width: 15px; height: 15px; border: 1px solid #3a4150; border-radius: 4px; background: #1b1d23;
}
QCheckBox::indicator:checked { background: #2f6fed; border-color: #2f6fed; }

QScrollBar:vertical { background: #16171b; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: #333845; border-radius: 5px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: #414859; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QScrollBar:horizontal { background: #16171b; height: 10px; }
QScrollBar::handle:horizontal { background: #333845; border-radius: 5px; min-width: 30px; }
""").replace("@ARROW_UP@", _ARROW_UP).replace("@ARROW_DOWN@", _ARROW_DOWN) \
    .replace("@ARROW_RIGHT@", _ARROW_RIGHT)
