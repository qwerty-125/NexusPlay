"""QStackedWidget com transição suave (fade + leve deslize vertical)."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QParallelAnimationGroup, QPoint, QPropertyAnimation
from PySide6.QtWidgets import QGraphicsOpacityEffect, QStackedWidget, QWidget


class AnimatedStack(QStackedWidget):
    DURATION_MS = 220
    OFFSET_PX = 14

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.animations_enabled = True
        self._group: QParallelAnimationGroup | None = None

    def show_widget(self, widget: QWidget) -> None:
        if widget is self.currentWidget():
            return
        self._finish_running()
        self.setCurrentWidget(widget)
        if not self.animations_enabled or not self.isVisible():
            return

        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(0.0)
        widget.setGraphicsEffect(effect)

        fade = QPropertyAnimation(effect, b"opacity", self)
        fade.setDuration(self.DURATION_MS)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setEasingCurve(QEasingCurve.Type.OutCubic)

        end = widget.pos()
        slide = QPropertyAnimation(widget, b"pos", self)
        slide.setDuration(self.DURATION_MS)
        slide.setStartValue(end + QPoint(0, self.OFFSET_PX))
        slide.setEndValue(end)
        slide.setEasingCurve(QEasingCurve.Type.OutCubic)

        group = QParallelAnimationGroup(self)
        group.addAnimation(fade)
        group.addAnimation(slide)
        # Remove o efeito ao final: efeitos gráficos custam desempenho.
        group.finished.connect(lambda w=widget: self._cleanup(w))
        self._group = group
        group.start()

    def _cleanup(self, widget: QWidget) -> None:
        widget.setGraphicsEffect(None)
        widget.move(0, 0)
        self._group = None

    def _finish_running(self) -> None:
        if self._group is not None:
            group, self._group = self._group, None
            group.stop()
            current = self.currentWidget()
            if current is not None:
                current.setGraphicsEffect(None)
                current.move(0, 0)
