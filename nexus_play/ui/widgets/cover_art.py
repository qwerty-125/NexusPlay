"""Capa gerada para jogos sem imagem: gradiente próprio de cada jogo
(derivado do nome) com o ícone do executável ou as iniciais."""

from __future__ import annotations

import hashlib

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

from nexus_play.ui.theme import ui_font


def _hue(seed: str) -> int:
    digest = int(hashlib.md5(seed.encode("utf-8")).hexdigest()[:6], 16)
    return 205 + digest % 90  # faixa azul → roxo → magenta


def initials(title: str) -> str:
    words = [w for w in title.replace("-", " ").split() if w[:1].isalnum()]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


def paint_placeholder(painter: QPainter, rect: QRectF, title: str, icon: QPixmap | None = None,
                      compact: bool = False) -> None:
    painter.save()
    hue = _hue(title or "?")
    top = QColor.fromHsl(hue, 120, 70)
    bottom = QColor.fromHsl((hue + 35) % 360, 110, 28)
    grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
    grad.setColorAt(0, top)
    grad.setColorAt(1, bottom)
    painter.fillRect(rect, grad)

    # Linhas diagonais sutis para textura
    painter.setClipRect(rect)
    pen = QPen(QColor(255, 255, 255, 14), 1)
    painter.setPen(pen)
    step = max(10.0, rect.width() / 10)
    x = rect.left() - rect.height()
    while x < rect.right():
        painter.drawLine(QPointF(x, rect.bottom()), QPointF(x + rect.height(), rect.top()))
        x += step

    center = rect.center()
    if icon is not None and not icon.isNull():
        size = min(rect.width(), rect.height()) * (0.5 if compact else 0.36)
        target = QRectF(center.x() - size / 2, center.y() - size / 2 - (0 if compact else rect.height() * 0.06),
                        size, size)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(target, icon, QRectF(icon.rect()))
    else:
        font = ui_font(max(7.0, min(rect.width(), rect.height()) * (0.22 if compact else 0.17)),
                       QFont.Weight.Bold, display=True)
        painter.setFont(font)
        painter.setPen(QColor(255, 255, 255, 225))
        text_rect = QRectF(rect)
        if not compact:
            text_rect.translate(0, -rect.height() * 0.06)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, initials(title))

    if not compact:
        # Nome do jogo no rodapé da capa gerada
        font = ui_font(max(7.0, rect.width() * 0.055), QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(255, 255, 255, 200))
        band = QRectF(rect.left() + 10, rect.bottom() - rect.height() * 0.24, rect.width() - 20, rect.height() * 0.2)
        metrics = painter.fontMetrics()
        text = metrics.elidedText(title, Qt.TextElideMode.ElideRight, int(band.width()) * 2)
        painter.drawText(band, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, text)
    painter.restore()


def rounded_clip(rect: QRectF, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path
