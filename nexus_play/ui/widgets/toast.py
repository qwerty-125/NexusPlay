"""Notificações discretas (toasts) no canto inferior direito da janela."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import QPainter, QPainterPath
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect, QHBoxLayout, QLabel, QPushButton, QWidget,
)
from shiboken6 import isValid

from nexus_play.ui import icons
from nexus_play.ui.theme import current_palette, with_alpha

_KINDS = {
    "info": ("info", "accent"),
    "success": ("check", "success"),
    "warning": ("alert", "warning"),
    "error": ("alert", "danger"),
}


class Toast(QWidget):
    WIDTH = 360

    def __init__(self, parent: QWidget, message: str, kind: str = "info", timeout_ms: int = 4000) -> None:
        super().__init__(parent)
        if kind not in _KINDS:
            kind = "info"
        self.kind = kind
        self.message = message
        p = current_palette()
        icon_name, color_attr = _KINDS[kind]
        self._color = getattr(p, color_attr)

        self.setFixedWidth(self.WIDTH)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 8, 12)
        layout.setSpacing(12)
        icon_label = QLabel(self)
        icon_label.setPixmap(icons.pixmap(icon_name, self._color, 20))
        icon_label.setFixedSize(20, 20)
        layout.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignTop)
        text = QLabel(message, self)
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(text, 1)
        close = QPushButton(self)
        close.setProperty("variant", "ghost")
        close.setIcon(icons.icon("close", p.text_muted, 14))
        close.setFixedSize(26, 26)
        close.setStyleSheet("padding: 0;")
        close.setToolTip("Fechar")
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.clicked.connect(self.dismiss)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        self.adjustSize()

        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(0.0)
        self.setGraphicsEffect(self._effect)
        self._fade = QPropertyAnimation(self._effect, b"opacity", self)
        self._fade.setDuration(180)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._closing = False
        if timeout_ms > 0:
            QTimer.singleShot(timeout_ms, self.dismiss)

    def appear(self) -> None:
        self.show()
        self.raise_()
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()

    def dismiss(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._fade.stop()
        self._fade.setStartValue(self._effect.opacity())
        self._fade.setEndValue(0.0)
        self._fade.finished.connect(self.deleteLater)
        self._fade.start()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 12, 12)
        painter.fillPath(path, with_alpha(p.surface_hover, 0.98))
        painter.setPen(with_alpha(self._color, 0.45))
        painter.drawPath(path)
        bar = QPainterPath()
        bar.addRoundedRect(QRectF(0, 10, 3, rect.height() - 20), 1.5, 1.5)
        painter.fillPath(bar, with_alpha(self._color, 1.0))
        painter.end()


class ToastManager(QObject):
    MARGIN = 20
    SPACING = 10
    MAX_VISIBLE = 4

    def __init__(self, host: QWidget) -> None:
        super().__init__(host)
        self._host = host
        self._toasts: list[Toast] = []
        host.installEventFilter(self)

    def show(self, message: str, kind: str = "info", timeout_ms: int = 4000) -> Toast:
        toast = Toast(self._host, message, kind, timeout_ms)
        toast.destroyed.connect(lambda *_: self._forget(toast))
        self._toasts.append(toast)
        while len(self._toasts) > self.MAX_VISIBLE:
            self._toasts[0].dismiss()
            self._toasts.pop(0)
        self._layout()
        toast.appear()
        return toast

    def active(self) -> list[Toast]:
        return [t for t in self._toasts if isValid(t)]

    def _forget(self, toast: Toast) -> None:
        if toast in self._toasts:
            self._toasts.remove(toast)
        self._layout()

    def _layout(self) -> None:
        # Durante o encerramento a janela pode ser destruída antes dos toasts.
        if not isValid(self._host):
            return
        self._toasts = [t for t in self._toasts if isValid(t)]
        y = self._host.height() - self.MARGIN
        for toast in reversed(self._toasts):
            h = toast.sizeHint().height()
            toast.resize(Toast.WIDTH, h)
            y -= h
            toast.move(self._host.width() - Toast.WIDTH - self.MARGIN, y)
            y -= self.SPACING

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self._host and event.type() == QEvent.Type.Resize:
            self._layout()
        return False
