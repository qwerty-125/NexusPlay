"""Desenho do controle para o teste ao vivo dos botões, eixos e gatilhos."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from nexus_play.controllers.inputs import InputState, input_label
from nexus_play.ui.theme import current_palette, with_alpha

# Símbolos curtos desenhados dentro dos botões.
_FACE_SHORT = {
    "xbox": {"a": "A", "b": "B", "x": "X", "y": "Y"},
    "playstation": {"a": "✕", "b": "○", "x": "□", "y": "△"},
    "switch": {"a": "B", "b": "A", "x": "Y", "y": "X"},
    "generic": {"a": "↓", "b": "→", "x": "←", "y": "↑"},
}
_SMALL_SHORT = {
    "xbox": {"back": "View", "start": "Menu", "guide": "Xbox", "leftshoulder": "LB", "rightshoulder": "RB",
             "lefttrigger": "LT", "righttrigger": "RT"},
    "playstation": {"back": "Share", "start": "Options", "guide": "PS", "leftshoulder": "L1",
                    "rightshoulder": "R1", "lefttrigger": "L2", "righttrigger": "R2"},
    "switch": {"back": "−", "start": "+", "guide": "Home", "leftshoulder": "L", "rightshoulder": "R",
               "lefttrigger": "ZL", "righttrigger": "ZR"},
    "generic": {"back": "Select", "start": "Start", "guide": "Guia", "leftshoulder": "L1",
                "rightshoulder": "R1", "lefttrigger": "L2", "righttrigger": "R2"},
}
W, H = 520.0, 300.0   # sistema de coordenadas do desenho


class GamepadView(QWidget):
    """Mostra a leitura de um controle. Para controles sem layout padrão,
    desenha uma grade com os botões, eixos e direcionais brutos."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.controller_type = "generic"
        self.state: InputState | None = None
        self.mapped = True
        self.verified: set[str] = set()      # componentes já verificados (modo de teste)
        self.setMinimumSize(360, 210)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setAccessibleName("Teste do controle")

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(520, 300)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return int(max(210, min(340, width * H / W)))

    def set_device(self, controller_type: str, mapped: bool) -> None:
        self.controller_type, self.mapped = controller_type, mapped
        self.update()

    def set_verified(self, keys) -> None:
        """Componentes já verificados no modo de teste (desenhados em verde)."""
        self.verified = set(keys)
        for side in ("left", "right"):      # o anel do analógico fecha quando as 4 direções foram vistas
            if all(f"{side}{d}" in self.verified for d in ("x-", "x+", "y-", "y+")):
                self.verified.add(f"{side}ring")
        self.update()

    def set_state(self, state: InputState | None) -> None:
        self.state = state
        self.update()

    def pressed(self, name: str) -> bool:
        return self.state is not None and name in self.state.buttons

    def axis(self, name: str) -> float:
        return self.state.axes.get(name, 0.0) if self.state is not None else 0.0

    # ------------------------------------------------------------------ pintura
    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        scale = min(self.width() / W, self.height() / H)
        painter.translate((self.width() - W * scale) / 2, (self.height() - H * scale) / 2)
        painter.scale(scale, scale)
        if self.mapped:
            self._paint_pad(painter)
        else:
            self._paint_raw(painter)
        painter.end()

    def _fill(self, on: bool, name: str | None = None) -> QColor:
        p = current_palette()
        if on:
            return QColor(p.accent)
        return with_alpha(p.success, 0.30) if name in self.verified else QColor(p.surface_hover)

    def _pen(self, on: bool = False, name: str | None = None) -> QPen:
        p = current_palette()
        if on:
            return QPen(QColor(p.accent).lighter(130), 1.6)
        if name in self.verified:
            return QPen(QColor(p.success), 1.8)
        return QPen(QColor(p.border_strong), 1.6)

    def _text(self, painter: QPainter, rect: QRectF, text: str, on: bool, size: float = 9.0) -> None:
        p = current_palette()
        font = QFont(painter.font())
        font.setPointSizeF(size)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(p.accent_text if on else p.text_muted))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_pad(self, painter: QPainter) -> None:
        p = current_palette()
        kind = self.controller_type
        # Corpo
        body = QPainterPath()
        body.moveTo(150, 70)
        body.lineTo(370, 70)
        body.cubicTo(450, 70, 490, 120, 505, 210)
        body.cubicTo(515, 270, 470, 295, 440, 270)
        body.cubicTo(410, 245, 390, 215, 350, 215)
        body.lineTo(170, 215)
        body.cubicTo(130, 215, 110, 245, 80, 270)
        body.cubicTo(50, 295, 5, 270, 15, 210)
        body.cubicTo(30, 120, 70, 70, 150, 70)
        painter.setPen(QPen(QColor(p.border_strong), 2))
        painter.setBrush(QColor(p.surface))
        painter.drawPath(body)

        short = _SMALL_SHORT.get(kind, _SMALL_SHORT["generic"])
        # Gatilhos (barra que enche) e ombros
        for name, x in (("lefttrigger", 92), ("righttrigger", 348)):
            value = max(0.0, min(1.0, self.axis(name)))
            rect = QRectF(x, 8, 80, 22)
            painter.setPen(self._pen(value > 0.05, name))
            painter.setBrush(QColor(p.surface_hover))
            painter.drawRoundedRect(rect, 7, 7)
            if value > 0:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(with_alpha(p.accent, 0.85))
                painter.drawRoundedRect(QRectF(x, 8, 80 * value, 22), 7, 7)
            self._text(painter, rect, f"{short[name]} {int(value * 100)}%", value > 0.5, 8)
        for name, x in (("leftshoulder", 92), ("rightshoulder", 348)):
            on = self.pressed(name)
            rect = QRectF(x, 38, 80, 22)
            painter.setPen(self._pen(on, name))
            painter.setBrush(self._fill(on, name))
            painter.drawRoundedRect(rect, 8, 8)
            self._text(painter, rect, short[name], on, 8.5)

        # Direcional
        cx, cy = 130, 130
        for name, dx, dy in (("dpup", 0, -1), ("dpdown", 0, 1), ("dpleft", -1, 0), ("dpright", 1, 0)):
            on = self.pressed(name)
            rect = QRectF(cx + dx * 22 - 11, cy + dy * 22 - 11, 22, 22)
            painter.setPen(self._pen(on, name))
            painter.setBrush(self._fill(on, name))
            painter.drawRoundedRect(rect, 4, 4)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p.surface_hover))
        painter.drawRect(QRectF(cx - 10, cy - 10, 20, 20))

        # Botões frontais (posição física)
        fx, fy = 390, 130
        face = _FACE_SHORT.get(kind, _FACE_SHORT["generic"])
        for name, dx, dy in (("y", 0, -1), ("a", 0, 1), ("x", -1, 0), ("b", 1, 0)):
            on = self.pressed(name)
            rect = QRectF(fx + dx * 28 - 14, fy + dy * 28 - 14, 28, 28)
            painter.setPen(self._pen(on, name))
            painter.setBrush(self._fill(on, name))
            painter.drawEllipse(rect)
            self._text(painter, rect, face[name], on, 10)

        # Botões centrais
        for name, x in (("back", 215), ("guide", 260), ("start", 305)):
            on = self.pressed(name)
            radius = 15 if name == "guide" else 11
            rect = QRectF(x - radius, 105 - radius, radius * 2, radius * 2)
            painter.setPen(self._pen(on, name))
            painter.setBrush(self._fill(on, name))
            painter.drawEllipse(rect)
            caption = QRectF(x - 40, 122, 80, 16)
            self._text(painter, caption, short[name], False, 7.5)
            if on:
                painter.setPen(Qt.PenStyle.NoPen)

        # Analógicos
        for side, sx, sy in (("left", 190, 175), ("right", 330, 175)):
            x, y = self.axis(f"{side}x"), self.axis(f"{side}y")
            click = self.pressed(f"{side}stick")
            painter.setPen(self._pen(click, f"{side}ring"))
            painter.setBrush(QColor(p.surface_alt))
            painter.drawEllipse(QPointF(sx, sy), 30, 30)
            painter.setPen(QPen(with_alpha(p.border_strong, 0.8), 1, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(sx - 26, sy), QPointF(sx + 26, sy))
            painter.drawLine(QPointF(sx, sy - 26), QPointF(sx, sy + 26))
            moved = abs(x) > 0.05 or abs(y) > 0.05
            painter.setPen(self._pen(click or moved, f"{side}stick"))
            painter.setBrush(self._fill(click, f"{side}stick") if click else (
                with_alpha(p.accent, 0.55) if moved else self._fill(False, f"{side}stick")))
            painter.drawEllipse(QPointF(sx + x * 18, sy + y * 18), 13, 13)
            self._text(painter, QRectF(sx - 50, sy + 34, 100, 16), f"{x:+.2f}  {y:+.2f}", False, 7.5)

    def _paint_raw(self, painter: QPainter) -> None:
        p = current_palette()
        state = self.state or InputState()
        buttons = state.raw_buttons
        cols = 8
        size, gap = 40.0, 10.0
        for i, on in enumerate(buttons[:32]):
            r, c = divmod(i, cols)
            rect = QRectF(10 + c * (size + gap), 10 + r * (size + gap), size, size)
            painter.setPen(self._pen(on))
            painter.setBrush(self._fill(on))
            painter.drawRoundedRect(rect, 8, 8)
            self._text(painter, rect, str(i + 1), on, 9)
        top = 10 + ((min(len(buttons), 32) + cols - 1) // cols) * (size + gap) + 6
        for i, value in enumerate(state.raw_axes[:8]):
            y = top + i * 20
            if y > H - 16:
                break
            painter.setPen(QColor(p.text_muted))
            painter.drawText(QRectF(10, y, 70, 16), Qt.AlignmentFlag.AlignVCenter, f"Eixo {i + 1}")
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(p.surface_hover))
            painter.drawRoundedRect(QRectF(80, y + 3, 300, 10), 5, 5)
            painter.setBrush(QColor(p.accent))
            center = 230
            width = 150 * max(-1.0, min(1.0, value))
            painter.drawRoundedRect(QRectF(min(center, center + width), y + 3, abs(width), 10), 5, 5)
        for i, (hx, hy) in enumerate(state.raw_hats[:2]):
            x0, y0 = 420 + i * 50, top + 20
            painter.setPen(self._pen(bool(hx or hy)))
            painter.setBrush(QColor(p.surface_alt))
            painter.drawEllipse(QPointF(x0, y0), 18, 18)
            painter.setBrush(QColor(p.accent) if (hx or hy) else QColor(p.surface_hover))
            painter.drawEllipse(QPointF(x0 + hx * 10, y0 - hy * 10), 6, 6)


def describe_pressed(state: InputState | None, controller_type: str) -> str:
    """Texto com o que está acionado (para leitores de tela e o teste)."""
    if state is None:
        return ""
    names = [input_label(b, controller_type) for b in sorted(state.buttons)]
    for trig in ("lefttrigger", "righttrigger"):
        if state.axes.get(trig, 0.0) > 0.05:
            names.append(f"{input_label(trig, controller_type)} {int(state.axes[trig] * 100)}%")
    if not names and state.raw_buttons:
        names = [f"Botão {i + 1}" for i, on in enumerate(state.raw_buttons) if on]
    return ", ".join(names)
