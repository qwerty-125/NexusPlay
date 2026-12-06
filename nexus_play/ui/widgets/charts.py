"""Gráficos simples desenhados com QPainter (sem bibliotecas extras).

* ``BarChart``: colunas de uma única série (cor de destaque), grade discreta,
  rótulos do eixo espaçados para não colidirem e dica ao passar o mouse.
* ``RankList``: lista ordenada com barras horizontais (ranking), clicável.

Os valores são segundos; o texto exibido vem de uma função de formatação.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from nexus_play.ui.theme import current_palette, ui_font, with_alpha

Formatter = Callable[[int], str]


@dataclass
class BarItem:
    label: str          # rótulo do eixo
    title: str          # texto completo da dica
    value: int


def _nice_step(maximum: float, ticks: int = 4) -> float:
    if maximum <= 0:
        return 1.0
    raw = maximum / ticks
    power = 10 ** math.floor(math.log10(raw))
    for factor in (1, 2, 2.5, 5, 10):
        if raw <= factor * power:
            return factor * power
    return 10 * power


def axis_unit(max_seconds: int) -> tuple[float, str]:
    """Unidade do eixo: horas a partir de 2 h no maior valor, senão minutos."""
    return (3600.0, "h") if max_seconds >= 2 * 3600 else (60.0, "min")


def _round_rect_top(rect: QRectF, radius: float) -> QPainterPath:
    """Retângulo com cantos superiores arredondados (base reta no eixo)."""
    r = min(radius, rect.width() / 2, rect.height())
    path = QPainterPath()
    path.moveTo(rect.left(), rect.bottom())
    path.lineTo(rect.left(), rect.top() + r)
    path.quadTo(rect.left(), rect.top(), rect.left() + r, rect.top())
    path.lineTo(rect.right() - r, rect.top())
    path.quadTo(rect.right(), rect.top(), rect.right(), rect.top() + r)
    path.lineTo(rect.right(), rect.bottom())
    path.closeSubpath()
    return path


class BarChart(QWidget):
    bar_clicked = Signal(int)

    def __init__(self, formatter: Formatter, parent: QWidget | None = None, height: int = 230) -> None:
        super().__init__(parent)
        self.formatter = formatter
        self.items: list[BarItem] = []
        self.hover = -1
        self.setMouseTracking(True)
        self.setMinimumHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._bars: list[QRectF] = []
        self._hit: list[QRectF] = []

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(600, self.minimumHeight())

    def set_items(self, items: list[BarItem], description: str = "") -> None:
        self.items = list(items)
        self.hover = -1
        self.setAccessibleDescription(description)
        self.update()

    # --------------------------------------------------------------- geometria
    def _layout(self) -> tuple[QRectF, float, float, str, list[float]]:
        maximum = max((i.value for i in self.items), default=0)
        unit_seconds, unit = axis_unit(maximum)
        top_value = maximum / unit_seconds
        step = _nice_step(top_value)
        ticks = [step * n for n in range(0, int(math.ceil(top_value / step)) + 1)] if maximum else [0, 1]
        if len(ticks) < 2:
            ticks.append(step)
        fm = QFontMetrics(ui_font(8.5))
        left = max(fm.horizontalAdvance(self._tick_text(t, unit)) for t in ticks) + 12
        plot = QRectF(left, 10, max(10.0, self.width() - left - 6), max(10.0, self.height() - 10 - 26))
        return plot, unit_seconds, ticks[-1] * unit_seconds, unit, ticks

    @staticmethod
    def _tick_text(value: float, unit: str) -> str:
        text = f"{value:.1f}".rstrip("0").rstrip(".").replace(".", ",")
        return f"{text} {unit}"

    # ------------------------------------------------------------------ pintura
    def paintEvent(self, _event) -> None:  # noqa: N802
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        plot, unit_seconds, top, unit, ticks = self._layout()
        font = ui_font(8.5)
        painter.setFont(font)
        fm = QFontMetrics(font)

        # Grade discreta e rótulos do eixo vertical.
        for tick in ticks:
            y = plot.bottom() - (tick * unit_seconds / top) * plot.height() if top else plot.bottom()
            pen = QPen(QColor(p.border_strong if tick == 0 else p.border), 1)
            painter.setPen(pen)
            painter.drawLine(int(plot.left()), int(y), int(plot.right()), int(y))
            painter.setPen(QColor(p.text_faint))
            text = self._tick_text(tick, unit)
            painter.drawText(QRectF(0, y - 8, plot.left() - 8, 16),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, text)

        count = len(self.items)
        self._bars, self._hit = [], []
        if not count:
            painter.end()
            return
        slot = plot.width() / count
        gap = 2.0 if slot < 10 else max(2.0, slot * 0.28)
        width = max(1.0, slot - gap)
        # Rótulos espaçados para não colidirem (a dica mostra todos).
        widest = max(fm.horizontalAdvance(i.label) for i in self.items) + 10
        every = max(1, math.ceil(widest / slot))
        for index, item in enumerate(self.items):
            x = plot.left() + index * slot + gap / 2
            height = (item.value / top) * plot.height() if top else 0
            if item.value > 0:
                height = max(height, 2.0)
            bar = QRectF(x, plot.bottom() - height, width, height)
            self._bars.append(bar)
            self._hit.append(QRectF(plot.left() + index * slot, plot.top(), slot, plot.height() + 24))
            if height > 0:
                color = QColor(p.accent)
                if self.hover not in (-1, index):
                    color = with_alpha(p.accent, 0.55)
                painter.fillPath(_round_rect_top(bar, 4 if width >= 8 else 1.5), color)
            if index % every == 0:
                painter.setPen(QColor(p.text_muted if index == self.hover else p.text_faint))
                painter.drawText(QRectF(plot.left() + index * slot - 30 + slot / 2, plot.bottom() + 6, 60, 16),
                                 Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, item.label)
        painter.end()

    # ------------------------------------------------------------- interação
    def _index_at(self, pos: QPoint) -> int:
        for index, rect in enumerate(self._hit):
            if rect.contains(pos.toPointF() if hasattr(pos, "toPointF") else pos):
                return index
        return -1

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        index = self._index_at(event.position().toPoint())
        if index != self.hover:
            self.hover = index
            self.update()
        if index >= 0:
            item = self.items[index]
            value = self.formatter(item.value) if item.value else "Nada jogado"
            QToolTip.showText(event.globalPosition().toPoint(), f"{item.title}\n{value}", self)
        else:
            QToolTip.hideText()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.hover = -1
        QToolTip.hideText()
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        index = self._index_at(event.position().toPoint())
        if index >= 0 and event.button() == Qt.MouseButton.LeftButton:
            self.bar_clicked.emit(index)


@dataclass
class RankItem:
    key: int | str
    label: str
    value: int
    detail: str = ""


class RankList(QWidget):
    """Ranking com barras horizontais proporcionais ao maior valor."""

    activated = Signal(object)    # chave do item clicado
    ROW = 40

    def __init__(self, formatter: Formatter, clickable: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.formatter = formatter
        self.clickable = clickable
        self.items: list[RankItem] = []
        self.hover = -1
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_items(self, items: list[RankItem]) -> None:
        self.items = list(items)
        self.setFixedHeight(max(1, len(self.items)) * self.ROW)
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(320, max(1, len(self.items)) * self.ROW)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        maximum = max((i.value for i in self.items), default=0) or 1
        name_font = ui_font(9.5, QFont.Weight.Medium)
        value_font = ui_font(9)
        for index, item in enumerate(self.items):
            top = index * self.ROW
            if self.clickable and index == self.hover:
                path = QPainterPath()
                path.addRoundedRect(QRectF(0, top + 1, self.width(), self.ROW - 2), 8, 8)
                painter.fillPath(path, QColor(p.surface_hover))
            value_text = self.formatter(item.value) + (f"  ·  {item.detail}" if item.detail else "")
            painter.setFont(value_font)
            value_width = QFontMetrics(value_font).horizontalAdvance(value_text) + 8
            painter.setPen(QColor(p.text_muted))
            painter.drawText(QRectF(self.width() - value_width - 6, top + 4, value_width, 18),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, value_text)
            painter.setFont(name_font)
            painter.setPen(QColor(p.text))
            name_rect = QRectF(8, top + 4, max(10.0, self.width() - value_width - 20), 18)
            name = QFontMetrics(name_font).elidedText(item.label, Qt.TextElideMode.ElideRight, int(name_rect.width()))
            painter.drawText(name_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
            track = QRectF(8, top + 27, self.width() - 16, 5)
            back = QPainterPath()
            back.addRoundedRect(track, 2.5, 2.5)
            painter.fillPath(back, QColor(p.surface_hover))
            fill = QRectF(track.left(), track.top(), max(4.0, track.width() * item.value / maximum), track.height())
            bar = QPainterPath()
            bar.addRoundedRect(fill, 2.5, 2.5)
            painter.fillPath(bar, QColor(p.accent))
        painter.end()

    def _index_at(self, y: float) -> int:
        index = int(y // self.ROW)
        return index if 0 <= index < len(self.items) else -1

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        index = self._index_at(event.position().y())
        if index != self.hover:
            self.hover = index
            self.update()
        if index >= 0:
            item = self.items[index]
            QToolTip.showText(event.globalPosition().toPoint(),
                              f"{item.label}\n{self.formatter(item.value)}"
                              + (f" · {item.detail}" if item.detail else ""), self)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.hover = -1
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        index = self._index_at(event.position().y())
        if self.clickable and index >= 0 and event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self.items[index].key)
