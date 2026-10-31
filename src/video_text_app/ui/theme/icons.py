"""Programmatic application and navigation icons, avoiding binary assets."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap

from video_text_app.ui.theme.tokens import ThemeTokens


def app_icon(tokens: ThemeTokens) -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(tokens.accent))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(QRectF(2, 2, 60, 60), 15, 15)
    painter.setPen(QColor(tokens.on_accent))
    font = QFont("Segoe UI", 22)
    font.setWeight(QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(QRectF(2, 2, 60, 60), Qt.AlignmentFlag.AlignCenter, "VT")
    painter.end()
    return QIcon(pixmap)


def nav_icon(kind: str, tokens: ThemeTokens, *, active: bool = False) -> QIcon:
    size = 40
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    color = QColor(tokens.accent if active else tokens.text_secondary)
    pen = QPen(
        color, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin
    )
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if kind == "new":
        painter.drawLine(QPointF(20, 11), QPointF(20, 29))
        painter.drawLine(QPointF(11, 20), QPointF(29, 20))
    elif kind == "tasks":
        for y, dot in ((13, 10), (20, 10), (27, 10)):
            painter.drawPoint(QPointF(dot, y))
            painter.drawLine(QPointF(16, y), QPointF(30, y))
    elif kind == "library":
        painter.drawRoundedRect(QRectF(10, 11, 20, 18), 3, 3)
        painter.drawLine(QPointF(20, 11), QPointF(20, 29))
        painter.drawLine(QPointF(10, 20), QPointF(30, 20))
    elif kind == "settings":
        painter.drawEllipse(QPointF(20, 20), 5.5, 5.5)
        for index in range(8):
            angle = 0.785398 * index
            from math import cos, sin

            painter.drawLine(
                QPointF(20 + cos(angle) * 8.4, 20 + sin(angle) * 8.4),
                QPointF(20 + cos(angle) * 11.8, 20 + sin(angle) * 11.8),
            )
    elif kind == "help":
        font = QFont("Segoe UI", 19)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.drawText(QRectF(8, 6, 24, 28), Qt.AlignmentFlag.AlignCenter, "?")
    painter.end()
    return QIcon(pixmap)
