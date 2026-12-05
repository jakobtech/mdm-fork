"""The Vireo mark: two swept wings in a gradient tile, drawn with QPainter.

It reads as a bird coming down – and as the downward chevron of a download –
which is why the same path works as the window icon, in the header and in the
screenshots. No image file is needed at runtime, so it stays sharp at any size.
"""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QWidget

from .theme import Theme


def _wings(rect: QRectF) -> QPainterPath:
    """Two wings meeting at the bottom: the bird and the chevron in one path."""
    x, y, width, height = rect.x(), rect.y(), rect.width(), rect.height()

    def point(px: float, py: float) -> QPointF:
        return QPointF(x + width * px, y + height * py)

    path = QPainterPath()
    path.moveTo(point(0.50, 0.80))
    path.cubicTo(point(0.39, 0.71), point(0.26, 0.50), point(0.17, 0.16))
    path.cubicTo(point(0.33, 0.22), point(0.46, 0.47), point(0.50, 0.80))
    path.closeSubpath()
    path.moveTo(point(0.50, 0.80))
    path.cubicTo(point(0.61, 0.71), point(0.74, 0.50), point(0.83, 0.16))
    path.cubicTo(point(0.67, 0.22), point(0.54, 0.47), point(0.50, 0.80))
    path.closeSubpath()
    return path


def paint_mark(painter: QPainter, rect: QRectF, theme: Theme) -> None:
    """Paint the rounded tile and the mark inside ``rect``."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    radius = rect.width() * 0.29
    tile = QPainterPath()
    tile.addRoundedRect(rect, radius, radius)

    gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
    gradient.setColorAt(0.0, QColor(theme.tokens["primary_from"]))
    gradient.setColorAt(1.0, QColor(theme.tokens["primary_to"]))
    painter.fillPath(tile, gradient)

    # light along the top edge, the same sheen the glass panels have
    painter.save()
    painter.setClipPath(tile)
    sheen = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.bottom()))
    sheen.setColorAt(0.0, QColor(255, 255, 255, 62))
    sheen.setColorAt(0.6, QColor(255, 255, 255, 0))
    painter.fillRect(rect, sheen)
    painter.restore()

    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(255, 255, 255, 70), max(1.0, rect.width() * 0.012)))
    painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

    inset = rect.adjusted(rect.width() * 0.19, rect.height() * 0.16,
                          -rect.width() * 0.19, -rect.height() * 0.16)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(theme.tokens["on_primary"]))
    painter.drawPath(_wings(inset))
    painter.restore()


def logo_pixmap(theme: Theme, size: int, margin: float = 0.0) -> QPixmap:
    """A square logo image; ``margin`` is a fraction of the size, for padding."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    pad = size * margin
    painter = QPainter(pixmap)
    paint_mark(painter, QRectF(pad, pad, size - 2 * pad, size - 2 * pad), theme)
    painter.end()
    return pixmap


def save_logo(path: str, theme: Theme, size: int = 512, margin: float = 0.06) -> None:
    logo_pixmap(theme, size, margin).save(path)


def app_icon(theme: Theme) -> QIcon:
    """Window and taskbar icon, in every size the desktop might ask for."""
    icon = QIcon()
    for size in (16, 20, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(logo_pixmap(theme, size))
    return icon


class BrandMark(QWidget):
    """The logo in the header – repaints when the theme changes."""

    def __init__(self, theme: Theme, size: int = 36, parent=None):
        super().__init__(parent)
        self._theme = theme
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.update()

    def paintEvent(self, _event) -> None:
        with QPainter(self) as painter:
            paint_mark(painter, QRectF(self.rect()), self._theme)
