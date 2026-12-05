"""Acrylic surfaces: the painted backdrop, glass cards and status pills.

The frosted look is drawn by Qt itself – a dark gradient with soft light
blooms sits behind translucent panels, so the app looks the same on Windows,
macOS and Linux without depending on a compositor or a platform API.
"""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPen, QRadialGradient
from PyQt6.QtWidgets import QFrame, QStyle, QStyledItemDelegate

from .theme import AURORA, Theme


class Backdrop(QFrame):
    """The wallpaper behind the glass: deep gradient plus soft colour blooms."""

    def __init__(self, theme: Theme = AURORA, parent=None):
        super().__init__(parent)
        self._theme = theme
        self.setObjectName("backdrop")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.update()

    def paintEvent(self, _event) -> None:
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            rect = QRectF(self.rect())

            top, middle, bottom = self._theme.backdrop
            base = QLinearGradient(rect.topLeft(), rect.bottomRight())
            base.setColorAt(0.0, QColor(*top))
            base.setColorAt(0.45, QColor(*middle))
            base.setColorAt(1.0, QColor(*bottom))
            painter.fillRect(rect, base)

            width, height = max(1.0, rect.width()), max(1.0, rect.height())
            reach = max(width, height)
            for x, y, radius, red, green, blue, alpha in self._theme.blooms:
                gradient = QRadialGradient(
                    QPointF(width * x, height * y), reach * radius)
                gradient.setColorAt(0.0, QColor(red, green, blue, alpha))
                gradient.setColorAt(0.55, QColor(red, green, blue, alpha // 3))
                gradient.setColorAt(1.0, QColor(red, green, blue, 0))
                painter.fillRect(rect, QBrush(gradient))

            # A faint sheen along the top edge, like light on glass.
            sheen = QLinearGradient(rect.topLeft(), QPointF(0.0, height * 0.4))
            sheen.setColorAt(0.0, QColor(255, 255, 255, 16))
            sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.fillRect(rect, sheen)


class GlassCard(QFrame):
    """A translucent panel – the visual building block of every surface."""

    def __init__(self, parent=None, object_name: str = "card"):
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)


class StatusPillDelegate(QStyledItemDelegate):
    """Draw the status column as a tinted pill instead of plain text."""

    RADIUS = 9.0

    def __init__(self, selection: str, parent=None):
        super().__init__(parent)
        self._selection = QColor(selection)

    def paint(self, painter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        cell = QRectF(option.rect)
        if option.state & QStyle.StateFlag.State_Selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._selection)
            painter.drawRoundedRect(cell.adjusted(2, 2, -2, -2), 8, 8)
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 12))
            painter.drawRoundedRect(cell.adjusted(2, 2, -2, -2), 8, 8)

        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        brush = index.data(Qt.ItemDataRole.ForegroundRole)
        colour = brush.color() if brush is not None and hasattr(brush, "color") \
            else QColor("#93a0b8")
        # A game row has no job id in its first column – keep it as plain text.
        job_id = index.sibling(index.row(), 0).data(Qt.ItemDataRole.UserRole)

        painter.setClipRect(cell)
        if not job_id:
            painter.setPen(QPen(colour))
            painter.drawText(cell.adjusted(10, 0, -8, 0),
                             int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                             option.fontMetrics.elidedText(
                                 text, Qt.TextElideMode.ElideRight,
                                 int(cell.width()) - 18))
            painter.restore()
            return

        pill_height = min(23.0, cell.height() - 6)
        width = min(cell.width() - 16,
                    max(52.0, option.fontMetrics.horizontalAdvance(text) + 24.0))
        pill = QRectF(cell.x() + 8, cell.center().y() - pill_height / 2, width, pill_height)

        fill = QColor(colour)
        fill.setAlpha(34)
        border = QColor(colour)
        border.setAlpha(96)
        painter.setBrush(fill)
        painter.setPen(QPen(border, 1.0))
        painter.drawRoundedRect(pill.adjusted(0.5, 0.5, -0.5, -0.5),
                                self.RADIUS, self.RADIUS)

        font = painter.font()
        font.setWeight(font.Weight.DemiBold)
        font.setPointSizeF(max(8.0, font.pointSizeF() - 0.5))
        painter.setFont(font)
        painter.setPen(QPen(colour))
        painter.drawText(pill.adjusted(9, 0, -9, 0),
                         int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                         option.fontMetrics.elidedText(
                             text, Qt.TextElideMode.ElideRight, int(pill.width()) - 18))
        painter.restore()
