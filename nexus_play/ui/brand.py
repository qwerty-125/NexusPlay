"""Marca do Nexus Play: hexágono com gradiente azul→roxo e um "play"
formado por dois traços que se cruzam no centro (o "nexo").

Desenhada com QPainter para ficar nítida em qualquer tamanho e gerar o
ícone do aplicativo sem depender de arquivos de imagem.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
)

from nexus_play.ui.theme import current_palette


def _hexagon(rect: QRectF, corner: float) -> QPainterPath:
    cx, cy = rect.center().x(), rect.center().y()
    r = min(rect.width(), rect.height()) / 2
    points = [
        QPointF(cx + r * math.cos(math.radians(60 * i - 90)), cy + r * math.sin(math.radians(60 * i - 90)))
        for i in range(6)
    ]
    path = QPainterPath()
    for i, point in enumerate(points):
        prev_pt = points[i - 1]
        next_pt = points[(i + 1) % 6]
        a = _toward(point, prev_pt, corner)
        b = _toward(point, next_pt, corner)
        if i == 0:
            path.moveTo(a)
        else:
            path.lineTo(a)
        path.quadTo(point, b)
    path.closeSubpath()
    return path


def _toward(src: QPointF, dst: QPointF, distance: float) -> QPointF:
    dx, dy = dst.x() - src.x(), dst.y() - src.y()
    length = math.hypot(dx, dy) or 1.0
    return QPointF(src.x() + dx / length * distance, src.y() + dy / length * distance)


def paint_mark(painter: QPainter, rect: QRectF) -> None:
    p = current_palette()
    size = min(rect.width(), rect.height())
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
    gradient.setColorAt(0.0, QColor(p.accent))
    gradient.setColorAt(1.0, QColor(p.accent_2))
    hexagon = _hexagon(rect, size * 0.12)
    painter.fillPath(hexagon, QBrush(gradient))

    # Brilho superior sutil
    shine = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.center().y()))
    shine.setColorAt(0.0, QColor(255, 255, 255, 60))
    shine.setColorAt(1.0, QColor(255, 255, 255, 0))
    painter.fillPath(hexagon, QBrush(shine))

    # Triângulo "play" vazado + traço central (o nexo)
    cx, cy = rect.center().x(), rect.center().y()
    s = size * 0.2
    tri = QPainterPath()
    tri.moveTo(cx - s * 0.75, cy - s * 1.05)
    tri.lineTo(cx + s * 1.15, cy)
    tri.lineTo(cx - s * 0.75, cy + s * 1.05)
    tri.closeSubpath()
    pen = QPen(QColor("#FFFFFF"), max(1.4, size * 0.085))
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(tri)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#FFFFFF"))
    dot = size * 0.07
    painter.drawEllipse(QPointF(cx - s * 0.05, cy), dot, dot)
    painter.restore()


def mark_pixmap(size: int, ratio: float = 1.0) -> QPixmap:
    pm = QPixmap(round(size * ratio), round(size * ratio))
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    pad = pm.width() * 0.04
    paint_mark(painter, QRectF(pad, pad, pm.width() - 2 * pad, pm.height() - 2 * pad))
    painter.end()
    pm.setDevicePixelRatio(ratio)
    return pm


def app_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(mark_pixmap(size))
    return icon
