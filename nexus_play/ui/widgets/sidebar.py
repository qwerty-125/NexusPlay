"""Barra lateral de navegação com indicador animado e modo compacto."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import (
    Property, QEasingCurve, QPropertyAnimation, QRect, QRectF, QSize, Qt, Signal,
)
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QButtonGroup, QFrame, QLabel, QSizePolicy, QVBoxLayout, QWidget,
)

from nexus_play.ui import icons
from nexus_play.ui.brand import paint_mark
from nexus_play.ui.theme import current_palette, ui_font, with_alpha

EXPANDED_WIDTH = 236
COMPACT_WIDTH = 76


@dataclass(frozen=True)
class NavItem:
    page_id: str
    label: str
    icon: str
    shortcut: str = ""


class NavButton(QAbstractButton):
    def __init__(self, item: NavItem, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.item = item
        self.compact = False
        self._hover = 0.0
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(44)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(item.label)
        tip = item.label + (f"  ({item.shortcut})" if item.shortcut else "")
        self.setToolTip(tip)
        self._anim = QPropertyAnimation(self, b"hover", self)
        self._anim.setDuration(140)

    def _get_hover(self) -> float:
        return self._hover

    def _set_hover(self, value: float) -> None:
        self._hover = value
        self.update()

    hover = Property(float, _get_hover, _set_hover)

    def _animate_hover(self, target: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(target)
        self._anim.start()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._animate_hover(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._animate_hover(0.0)
        super().leaveEvent(event)

    def sizeHint(self) -> QSize:
        return QSize(200, 44)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(10, 2, -10, -2)
        path = QPainterPath()
        path.addRoundedRect(rect, 10, 10)

        if self.isChecked():
            grad = QLinearGradient(rect.topLeft(), rect.topRight())
            grad.setColorAt(0, with_alpha(p.accent, 0.20))
            grad.setColorAt(1, with_alpha(p.accent_2, 0.06))
            painter.fillPath(path, grad)
        elif self._hover > 0:
            painter.fillPath(path, with_alpha(p.surface_hover, self._hover))

        if self.isChecked():
            color = p.text
            icon_color = p.accent
        else:
            mix = self._hover
            base, hi = QColor(p.text_muted), QColor(p.text)
            color = QColor(
                round(base.red() + (hi.red() - base.red()) * mix),
                round(base.green() + (hi.green() - base.green()) * mix),
                round(base.blue() + (hi.blue() - base.blue()) * mix),
            ).name()
            icon_color = color

        icon_size = 20
        if self.compact:
            icon_x = int(rect.center().x() - icon_size / 2)
        else:
            icon_x = int(rect.left() + 14)
        icon_y = int(rect.center().y() - icon_size / 2)
        painter.drawPixmap(icon_x, icon_y, icons.pixmap(self.item.icon, icon_color, icon_size))

        if not self.compact:
            font = ui_font(10.5, QFont.Weight.DemiBold if self.isChecked() else QFont.Weight.Medium)
            painter.setFont(font)
            painter.setPen(QColor(color))
            text_rect = QRect(icon_x + icon_size + 14, int(rect.top()), int(rect.width()) - 60, int(rect.height()))
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.item.label)
        if self.hasFocus():   # foco pelo teclado (Tab)
            painter.setPen(QPen(QColor(p.accent), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(0.75, 0.75, -0.75, -0.75), 10, 10)
        painter.end()

    def focusInEvent(self, event) -> None:  # noqa: N802
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event) -> None:  # noqa: N802
        super().focusOutEvent(event)
        self.update()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            return
        super().keyPressEvent(event)


class _Indicator(QWidget):
    """Barra luminosa à esquerda do item ativo; desliza entre os itens."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.resize(4, 22)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        grad = QLinearGradient(0, 0, 0, self.height())
        grad.setColorAt(0, QColor(p.accent))
        grad.setColorAt(1, QColor(p.accent_2))
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 2, 2)
        painter.fillPath(path, grad)
        painter.end()


class _Logo(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.compact = False
        self.setFixedHeight(76)
        self.setAccessibleName("Nexus Play")

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        mark = 34
        x = (self.width() - mark) / 2 if self.compact else 22
        y = (self.height() - mark) / 2
        paint_mark(painter, QRectF(x, y, mark, mark))
        if not self.compact:
            font = ui_font(13.5, QFont.Weight.Bold, display=True)
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.6)
            painter.setFont(font)
            painter.setPen(QColor(p.text))
            text_x = int(x + mark + 12)
            metrics = painter.fontMetrics()
            baseline = int(self.height() / 2 + metrics.capHeight() / 2)
            painter.drawText(text_x, baseline, "NEXUS")
            play_x = text_x + metrics.horizontalAdvance("NEXUS") + 6
            grad = QLinearGradient(play_x, 0, play_x + metrics.horizontalAdvance("PLAY"), 0)
            grad.setColorAt(0, QColor(p.accent))
            grad.setColorAt(1, QColor(p.accent_2))
            painter.setPen(Qt.PenStyle.NoPen)
            path = QPainterPath()
            path.addText(play_x, baseline, font, "PLAY")
            painter.fillPath(path, grad)
        painter.end()


class Sidebar(QFrame):
    page_requested = Signal(str)

    def __init__(self, items: list[NavItem], footer_items: list[NavItem], version: str,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(EXPANDED_WIDTH)
        self._compact = False
        self._buttons: dict[str, NavButton] = {}
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 14)
        layout.setSpacing(2)
        self._logo = _Logo(self)
        layout.addWidget(self._logo)
        layout.addSpacing(8)

        self._section_label = QLabel("MENU", self)
        self._section_label.setProperty("role", "faint")
        self._section_label.setContentsMargins(26, 0, 0, 6)
        layout.addWidget(self._section_label)

        for item in items:
            layout.addWidget(self._make_button(item))
        layout.addStretch(1)
        for item in footer_items:
            layout.addWidget(self._make_button(item))

        self._version = QLabel(f"v{version}", self)
        self._version.setProperty("role", "faint")
        self._version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addSpacing(8)
        layout.addWidget(self._version)

        self._indicator = _Indicator(self)
        self._indicator.hide()
        self._indicator_anim = QPropertyAnimation(self._indicator, b"pos", self)
        self._indicator_anim.setDuration(260)
        self._indicator_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animations_enabled = True

    def _make_button(self, item: NavItem) -> NavButton:
        button = NavButton(item, self)
        button.clicked.connect(lambda _=False, pid=item.page_id: self.page_requested.emit(pid))
        self._group.addButton(button)
        self._buttons[item.page_id] = button
        return button

    def button(self, page_id: str) -> NavButton | None:
        return self._buttons.get(page_id)

    def set_current(self, page_id: str) -> None:
        button = self._buttons.get(page_id)
        if button is None:
            # Página sem item no menu (ex.: detalhes de jogo): nenhum destaque.
            self._group.setExclusive(False)
            for b in self._buttons.values():
                b.setChecked(False)
            self._group.setExclusive(True)
            self._indicator.hide()
            return
        button.setChecked(True)
        self._move_indicator(button, animate=self._indicator.isVisible())

    def _indicator_target(self, button: NavButton):
        from PySide6.QtCore import QPoint

        return QPoint(4, button.y() + (button.height() - self._indicator.height()) // 2)

    def _move_indicator(self, button: NavButton, animate: bool) -> None:
        target = self._indicator_target(button)
        self._indicator.show()
        self._indicator.raise_()
        if animate and self.animations_enabled:
            self._indicator_anim.stop()
            self._indicator_anim.setStartValue(self._indicator.pos())
            self._indicator_anim.setEndValue(target)
            self._indicator_anim.start()
        else:
            self._indicator.move(target)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._reposition_indicator()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._reposition_indicator()

    def _reposition_indicator(self) -> None:
        checked = self._group.checkedButton()
        if isinstance(checked, NavButton):
            self._indicator_anim.stop()
            self._indicator.move(self._indicator_target(checked))

    @property
    def compact(self) -> bool:
        return self._compact

    def set_compact(self, compact: bool) -> None:
        if compact == self._compact:
            return
        self._compact = compact
        self.setFixedWidth(COMPACT_WIDTH if compact else EXPANDED_WIDTH)
        self._logo.compact = compact
        self._section_label.setVisible(not compact)
        for button in self._buttons.values():
            button.compact = compact
            button.update()
        self._logo.update()
