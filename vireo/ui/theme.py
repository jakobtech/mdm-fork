"""Look of the app: two acrylic themes plus the stylesheet builder.

Glass is drawn, not borrowed: a painted backdrop (see glass.py) shines through
translucent panels, so the look does not depend on a platform blur API. Every
colour a widget needs lives in one of the themes below – the stylesheet itself
is a template with @token@ placeholders.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field

# Qt no longer draws the QSpinBox arrows or the checkbox tick once the widget
# is styled via QSS. So a few tiny SVG shapes are written next to it at startup
# (no extra asset needed in the build).
_ICON_DIR = os.path.join(tempfile.gettempdir(), "vireo-ui")


@dataclass(frozen=True)
class Theme:
    """One complete look: stylesheet tokens, backdrop and semantic colours."""

    key: str
    label: str
    tokens: dict
    backdrop: tuple
    blooms: tuple
    status: dict
    # Per-status progress-bar colours; empty means the theme's gradient.
    progress: dict = field(default_factory=dict)


AURORA = Theme(
    key="aurora",
    label="Aurora – colour",
    tokens={
        "window": "#0a0e18",
        "text": "#e9edf7",
        "muted": "#93a0b8",
        "section": "#7e8da6",
        "selection_bg": "rgba(96, 140, 255, 150)",
        "selection_text": "#ffffff",
        "card_top": "rgba(255, 255, 255, 22)",
        "card_bottom": "rgba(255, 255, 255, 10)",
        "card_border": "rgba(255, 255, 255, 26)",
        "primary_from": "#4d7dff",
        "primary_to": "#9a6bff",
        "primary_hover_from": "#5f8bff",
        "primary_hover_to": "#a97bff",
        "primary_border": "rgba(255, 255, 255, 70)",
        "on_primary": "#ffffff",
        "button_bg": "rgba(255, 255, 255, 15)",
        "button_border": "rgba(255, 255, 255, 24)",
        "button_hover_bg": "rgba(255, 255, 255, 28)",
        "button_hover_border": "rgba(255, 255, 255, 44)",
        "button_press_bg": "rgba(255, 255, 255, 38)",
        "disabled_text": "#6a7488",
        "disabled_bg": "rgba(255, 255, 255, 7)",
        "field_bg": "rgba(9, 14, 24, 130)",
        "field_border": "rgba(255, 255, 255, 24)",
        "field_focus_border": "rgba(111, 155, 255, 190)",
        "field_focus_bg": "rgba(12, 19, 32, 170)",
        "popup_bg": "#131b2b",
        "popup_border": "rgba(255, 255, 255, 34)",
        "item_text": "#dbe2f0",
        "item_hover_bg": "rgba(255, 255, 255, 11)",
        "item_selected_bg": "rgba(96, 140, 255, 46)",
        "item_selected_text": "#ffffff",
        "header_text": "#7e8da6",
        "header_border": "rgba(255, 255, 255, 18)",
        "nav_text": "#b9c4d8",
        "nav_hover_bg": "rgba(255, 255, 255, 13)",
        "nav_selected_bg": "rgba(96, 140, 255, 62)",
        "nav_selected_text": "#ffffff",
        "progress_bg": "rgba(255, 255, 255, 18)",
        "progress_text": "#eef2fb",
        "chunk_from": "#4d7dff",
        "chunk_to": "#9a6bff",
        "statusbar_bg": "rgba(255, 255, 255, 9)",
        "statusbar_border": "rgba(255, 255, 255, 16)",
        "statusbar_text": "#93a0b8",
        "menu_bg": "#131b2b",
        "menu_border": "rgba(255, 255, 255, 34)",
        "menu_selected": "rgba(96, 140, 255, 150)",
        "tooltip_bg": "#18202f",
        "tooltip_border": "rgba(255, 255, 255, 34)",
        "scroll_handle": "rgba(255, 255, 255, 46)",
        "scroll_handle_hover": "rgba(255, 255, 255, 78)",
        "arrow_icon": "#aeb9cc",
        "check_icon": "#ffffff",
    },
    backdrop=((17, 26, 46), (11, 17, 30), (7, 9, 16)),
    blooms=(
        (0.12, -0.08, 0.95, 58, 124, 255, 108),
        (0.94, 0.18, 0.80, 132, 84, 255, 96),
        (0.04, 0.96, 0.72, 32, 192, 214, 64),
        (0.66, 0.86, 0.55, 255, 92, 160, 34),
    ),
    status={
        "queued": "#93a0b8",
        "retrying": "#ffb454",
        "resolving": "#ffb454",
        "downloading": "#7aa2ff",
        "paused": "#ffb454",
        "done": "#46dda0",
        "error": "#ff7b8f",
        "skipped": "#93a0b8",
    },
)

MONO = Theme(
    key="mono",
    label="Mono – black & white",
    tokens={
        "window": "#0a0a0c",
        "text": "#f3f3f5",
        "muted": "#a0a0a8",
        "section": "#8b8b94",
        "selection_bg": "rgba(255, 255, 255, 70)",
        "selection_text": "#ffffff",
        "card_top": "rgba(255, 255, 255, 20)",
        "card_bottom": "rgba(255, 255, 255, 7)",
        "card_border": "rgba(255, 255, 255, 30)",
        "primary_from": "#f6f6f8",
        "primary_to": "#d2d2d9",
        "primary_hover_from": "#ffffff",
        "primary_hover_to": "#e6e6ea",
        "primary_border": "rgba(255, 255, 255, 110)",
        "on_primary": "#0b0b0d",
        "button_bg": "rgba(255, 255, 255, 14)",
        "button_border": "rgba(255, 255, 255, 26)",
        "button_hover_bg": "rgba(255, 255, 255, 26)",
        "button_hover_border": "rgba(255, 255, 255, 46)",
        "button_press_bg": "rgba(255, 255, 255, 36)",
        "disabled_text": "#6a6a71",
        "disabled_bg": "rgba(255, 255, 255, 6)",
        "field_bg": "rgba(0, 0, 0, 150)",
        "field_border": "rgba(255, 255, 255, 28)",
        "field_focus_border": "rgba(255, 255, 255, 170)",
        "field_focus_bg": "rgba(0, 0, 0, 190)",
        "popup_bg": "#141417",
        "popup_border": "rgba(255, 255, 255, 40)",
        "item_text": "#e4e4e8",
        "item_hover_bg": "rgba(255, 255, 255, 10)",
        "item_selected_bg": "rgba(255, 255, 255, 36)",
        "item_selected_text": "#ffffff",
        "header_text": "#8b8b94",
        "header_border": "rgba(255, 255, 255, 18)",
        "nav_text": "#bdbdc4",
        "nav_hover_bg": "rgba(255, 255, 255, 12)",
        "nav_selected_bg": "rgba(255, 255, 255, 30)",
        "nav_selected_text": "#ffffff",
        "progress_bg": "rgba(255, 255, 255, 16)",
        "progress_text": "#ffffff",
        "chunk_from": "#a8a8b0",
        "chunk_to": "#6f6f78",
        "statusbar_bg": "rgba(255, 255, 255, 8)",
        "statusbar_border": "rgba(255, 255, 255, 16)",
        "statusbar_text": "#a0a0a8",
        "menu_bg": "#141417",
        "menu_border": "rgba(255, 255, 255, 40)",
        "menu_selected": "rgba(255, 255, 255, 40)",
        "tooltip_bg": "#1a1a1d",
        "tooltip_border": "rgba(255, 255, 255, 40)",
        "scroll_handle": "rgba(255, 255, 255, 45)",
        "scroll_handle_hover": "rgba(255, 255, 255, 75)",
        "arrow_icon": "#b6b6bd",
        "check_icon": "#0b0b0d",
    },
    backdrop=((24, 24, 28), (14, 14, 17), (8, 8, 10)),
    blooms=(
        (0.12, -0.08, 0.95, 255, 255, 255, 44),
        (0.94, 0.18, 0.80, 210, 210, 220, 30),
        (0.04, 0.96, 0.72, 170, 170, 185, 22),
        (0.66, 0.86, 0.55, 255, 255, 255, 14),
    ),
    # Black and white chrome, colour where it carries meaning: running, done,
    # waiting and failed stay readable at a glance.
    status={
        "queued": "#9a9aa2",
        "retrying": "#ffb454",
        "resolving": "#ffb454",
        "downloading": "#6aa8ff",
        "paused": "#ffb454",
        "done": "#46dda0",
        "error": "#ff6b81",
        "skipped": "#9a9aa2",
    },
    progress={
        "queued": "#8c8c96",
        "retrying": "#ffb454",
        "resolving": "#ffb454",
        "downloading": "#6aa8ff",
        "paused": "#ffb454",
        "done": "#46dda0",
        "skipped": "#46dda0",
        "error": "#ff6b81",
    },
)


THEMES = {theme.key: theme for theme in (AURORA, MONO)}


def themes() -> list[Theme]:
    return [AURORA, MONO]


def theme_for(key: str | None) -> Theme:
    return THEMES.get((key or "").strip().lower(), AURORA)


def _write_icon(name: str, svg: str) -> str:
    try:
        os.makedirs(_ICON_DIR, exist_ok=True)
        path = os.path.join(_ICON_DIR, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(svg)
        return path.replace("\\", "/")
    except OSError:
        return ""


def _icons(theme: Theme) -> dict:
    """The SVGs QSS cannot draw itself, coloured for one theme."""
    arrow = theme.tokens["arrow_icon"]
    return {
        "up": _write_icon(
            f"arrow-up-{theme.key}.svg",
            '<svg xmlns="http://www.w3.org/2000/svg" width="8" height="5" viewBox="0 0 8 5">'
            f'<path fill="{arrow}" d="M4 0 8 5H0z"/></svg>'),
        "down": _write_icon(
            f"arrow-down-{theme.key}.svg",
            '<svg xmlns="http://www.w3.org/2000/svg" width="8" height="5" viewBox="0 0 8 5">'
            f'<path fill="{arrow}" d="M0 0h8L4 5z"/></svg>'),
        "right": _write_icon(
            f"arrow-right-{theme.key}.svg",
            '<svg xmlns="http://www.w3.org/2000/svg" width="5" height="8" viewBox="0 0 5 8">'
            f'<path fill="{arrow}" d="M0 0l5 4-5 4z"/></svg>'),
        "check": _write_icon(
            f"check-{theme.key}.svg",
            '<svg xmlns="http://www.w3.org/2000/svg" width="11" height="9" viewBox="0 0 11 9">'
            f'<path fill="none" stroke="{theme.tokens["check_icon"]}" stroke-width="2" '
            'stroke-linecap="round" stroke-linejoin="round" d="M1.4 4.6 4.1 7.3 9.6 1.4"/></svg>'),
    }


_TEMPLATE = """
* {
    font-family: "Segoe UI Variable Text", "Segoe UI", "SF Pro Text", "Inter",
                 "Noto Sans", "DejaVu Sans", sans-serif;
    font-size: 13px;
    color: @text@;
}
QMainWindow, QDialog { background: @window@; }
QWidget {
    selection-background-color: @selection_bg@;
    selection-color: @selection_text@;
}

/* -- Typography --------------------------------------------------------- */
QLabel#appTitle { font-size: 16px; font-weight: 600; }
QLabel#appSubtitle { color: @muted@; font-size: 11px; }
QLabel#h1 { font-size: 20px; font-weight: 700; }
QLabel#h2 { font-size: 14px; font-weight: 600; }
QLabel#section { color: @section@; font-size: 10px; font-weight: 700; }
QLabel#muted { color: @muted@; }
QLabel#preview {
    background: @field_bg@;
    border: 1px solid @card_border@;
    border-radius: 12px;
    padding: 10px 13px;
    color: @nav_text@;
}

/* -- Glass surfaces ----------------------------------------------------- */
QFrame#card, QFrame#chip {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 @card_top@, stop:1 @card_bottom@);
    border: 1px solid @card_border@;
    border-radius: 16px;
}
QFrame#chip { border-radius: 13px; }
QFrame#chip QLabel { background: transparent; }
QFrame#chip QComboBox {
    background: @field_bg@;
    border: 1px solid @field_border@;
    border-radius: 9px;
    padding: 4px 8px;
}

/* -- Buttons ------------------------------------------------------------ */
QToolButton {
    background: @button_bg@;
    border: 1px solid @button_border@;
    border-radius: 10px;
    padding: 8px 14px;
    color: @text@;
}
QToolButton:hover {
    background: @button_hover_bg@;
    border-color: @button_hover_border@;
}
QToolButton:pressed { background: @button_press_bg@; }
QToolButton:disabled { color: @disabled_text@; background: @disabled_bg@; }
QToolButton#primary {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 @primary_from@, stop:1 @primary_to@);
    border: 1px solid @primary_border@;
    color: @on_primary@;
    font-weight: 600;
    padding: 8px 18px;
}
QToolButton#primary:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 @primary_hover_from@, stop:1 @primary_hover_to@);
}

QPushButton {
    background: @button_bg@;
    border: 1px solid @button_border@;
    border-radius: 10px;
    padding: 8px 16px;
}
QPushButton:hover { background: @button_hover_bg@; }
QPushButton:pressed { background: @button_press_bg@; }
QPushButton:disabled { color: @disabled_text@; background: @disabled_bg@; }
QPushButton#primary {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 @primary_from@, stop:1 @primary_to@);
    border: 1px solid @primary_border@;
    color: @on_primary@;
    font-weight: 600;
}
QPushButton#primary:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 @primary_hover_from@, stop:1 @primary_hover_to@);
}

/* -- Inputs ------------------------------------------------------------- */
QLineEdit, QPlainTextEdit, QSpinBox, QTimeEdit, QComboBox {
    background: @field_bg@;
    border: 1px solid @field_border@;
    border-radius: 10px;
    padding: 8px 10px;
    color: @text@;
}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QTimeEdit:focus, QComboBox:focus {
    border-color: @field_focus_border@;
    background: @field_focus_bg@;
}
QLineEdit:disabled, QSpinBox:disabled, QTimeEdit:disabled, QComboBox:disabled {
    color: @disabled_text@;
}
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background: @popup_bg@;
    border: 1px solid @popup_border@;
    border-radius: 10px;
    padding: 4px;
    outline: 0;
    selection-background-color: @selection_bg@;
}
QSpinBox::up-button, QTimeEdit::up-button {
    subcontrol-origin: border; subcontrol-position: top right; width: 20px;
    background: @button_bg@;
    border-left: 1px solid @button_border@;
    border-top-right-radius: 9px;
}
QSpinBox::down-button, QTimeEdit::down-button {
    subcontrol-origin: border; subcontrol-position: bottom right; width: 20px;
    background: @button_bg@;
    border-left: 1px solid @button_border@;
    border-bottom-right-radius: 9px;
}
QSpinBox::up-button:hover, QSpinBox::down-button:hover,
QTimeEdit::up-button:hover, QTimeEdit::down-button:hover {
    background: @button_hover_bg@;
}
QSpinBox::up-arrow, QTimeEdit::up-arrow { image: url("@ICON_UP@"); width: 8px; height: 5px; }
QSpinBox::down-arrow, QTimeEdit::down-arrow { image: url("@ICON_DOWN@"); width: 8px; height: 5px; }

QCheckBox { spacing: 10px; }
QCheckBox::indicator {
    width: 16px; height: 16px;
    border: 1px solid @button_hover_border@;
    border-radius: 5px;
    background: @button_bg@;
}
QCheckBox::indicator:hover { border-color: @field_focus_border@; }
QCheckBox::indicator:checked {
    border-color: @primary_border@;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 @primary_from@, stop:1 @primary_to@);
    image: url("@ICON_CHECK@");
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
    color: @item_text@;
}
QTreeWidget::item:hover { background: @item_hover_bg@; }
QTreeWidget::item:selected { background: @item_selected_bg@; color: @item_selected_text@; }
QTreeWidget::branch { background: transparent; }
QTreeWidget::branch:has-children:closed { image: url("@ICON_RIGHT@"); }
QTreeWidget::branch:has-children:open { image: url("@ICON_DOWN@"); }
QHeaderView { background: transparent; }
QHeaderView::section {
    background: transparent;
    color: @header_text@;
    border: none;
    border-bottom: 1px solid @header_border@;
    padding: 8px 6px;
    font-size: 10px;
    font-weight: 700;
}

QProgressBar {
    background: @progress_bg@;
    border: none;
    border-radius: 9px;
    text-align: center;
    color: @progress_text@;
    font-size: 10px;
    font-weight: 600;
    min-height: 18px;
    max-height: 18px;
}
QProgressBar::chunk {
    border-radius: 9px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 @chunk_from@, stop:1 @chunk_to@);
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
    color: @nav_text@;
}
QListWidget::item:hover { background: @nav_hover_bg@; }
QListWidget::item:selected {
    background: @nav_selected_bg@;
    color: @nav_selected_text@;
}

/* -- Status bar, menus, scroll bars ------------------------------------- */
QStatusBar {
    background: @statusbar_bg@;
    border-top: 1px solid @statusbar_border@;
    color: @statusbar_text@;
}
QStatusBar QLabel { color: @statusbar_text@; padding: 0 8px; background: transparent; }
QStatusBar::item { border: none; }
QSplitter::handle { background: transparent; }

QMenu {
    background: @menu_bg@;
    border: 1px solid @menu_border@;
    border-radius: 12px;
    padding: 6px;
}
QMenu::item { padding: 7px 22px; border-radius: 8px; }
QMenu::item:selected { background: @menu_selected@; }
QMenu::separator { height: 1px; background: @card_border@; margin: 5px 8px; }

QToolTip {
    background: @tooltip_bg@;
    color: @text@;
    border: 1px solid @tooltip_border@;
    padding: 6px 8px;
}

QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical {
    background: @scroll_handle@;
    border-radius: 4px;
    min-height: 30px;
}
QScrollBar::handle:vertical:hover { background: @scroll_handle_hover@; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal {
    background: @scroll_handle@;
    border-radius: 4px;
    min-width: 30px;
}
QScrollBar::handle:horizontal:hover { background: @scroll_handle_hover@; }
"""


def stylesheet(theme: Theme) -> str:
    """The full app stylesheet for one theme."""
    icons = _icons(theme)
    sheet = _TEMPLATE
    for key, value in theme.tokens.items():
        sheet = sheet.replace(f"@{key}@", value)
    return (sheet.replace("@ICON_UP@", icons["up"])
                 .replace("@ICON_DOWN@", icons["down"])
                 .replace("@ICON_RIGHT@", icons["right"])
                 .replace("@ICON_CHECK@", icons["check"]))


# Default look, kept as a module constant for callers that do not switch themes.
STYLESHEET = stylesheet(AURORA)
