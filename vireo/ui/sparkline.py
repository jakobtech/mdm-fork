"""A small live chart of the total download speed.

The footer already prints the current rate; this draws the last minute next to
the action buttons, so a stalled host or a faded connection is visible at a
glance instead of only as a number that happens to be low.
"""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget

from .theme import AURORA, Theme


class SpeedSpark(QWidget):
    """Filled speed graph over the last samples, coloured by the theme."""

    SAMPLES = 90  # one per window tick ≈ 60 s

    def __init__(self, theme: Theme = AURORA, parent=None):
        super().__init__(parent)
        self._theme = theme
        self._samples: list[float] = []
        self.setFixedSize(176, 38)
        self.setToolTip("Total speed over the last minute")

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.update()

    def push(self, speed: float) -> None:
        try:
            value = max(0.0, float(speed))
        except (TypeError, ValueError):
            value = 0.0
        self._samples.append(value)
        if len(self._samples) > self.SAMPLES:
            del self._samples[:len(self._samples) - self.SAMPLES]
        self.update()

    def paintEvent(self, _event) -> None:
        accent = QColor(self._theme.status["downloading"])
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            painter.setPen(QPen(QColor(255, 255, 255, 30), 1.0))
            painter.setBrush(QColor(255, 255, 255, 12))
            painter.drawRoundedRect(frame, 10, 10)

            inner = frame.adjusted(9, 8, -9, -8)
            painter.setPen(QPen(QColor(255, 255, 255, 30), 1.0))
            painter.drawLine(QPointF(inner.left(), inner.bottom()),
                             QPointF(inner.right(), inner.bottom()))
            if not self._samples:
                return

            samples = self._samples[-self.SAMPLES:]
            peak = max(samples) or 1.0
            step = inner.width() / max(1, self.SAMPLES - 1)
            offset = inner.right() - step * (len(samples) - 1)
            points = [
                QPointF(offset + index * step,
                        inner.bottom() - (value / peak) * inner.height())
                for index, value in enumerate(samples)
            ]

            area = QPainterPath(QPointF(points[0].x(), inner.bottom()))
            for point in points:
                area.lineTo(point)
            area.lineTo(points[-1].x(), inner.bottom())
            area.closeSubpath()

            fill = QLinearGradient(QPointF(0, inner.top()), QPointF(0, inner.bottom()))
            top = QColor(accent)
            top.setAlpha(110)
            bottom = QColor(accent)
            bottom.setAlpha(6)
            fill.setColorAt(0.0, top)
            fill.setColorAt(1.0, bottom)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawPath(area)

            line = QPainterPath(points[0])
            for point in points[1:]:
                line.lineTo(point)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(accent, 1.7))
            painter.drawPath(line)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent)
            painter.drawEllipse(points[-1], 2.4, 2.4)
