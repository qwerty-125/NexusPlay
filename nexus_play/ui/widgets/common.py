"""Componentes visuais reutilizáveis: cartões, linhas de configuração e
estados vazios."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QRadialGradient
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from nexus_play.ui import icons
from nexus_play.ui.theme import current_palette, with_alpha
from nexus_play.ui.theming import set_themed_icon


def label(text: str, role: str | None = None, parent: QWidget | None = None, wrap: bool = False) -> QLabel:
    lbl = QLabel(text, parent)
    if role:
        lbl.setProperty("role", role)
    lbl.setWordWrap(wrap)
    return lbl


def button(text: str, *, variant: str | None = None, icon: str | None = None,
           parent: QWidget | None = None, tooltip: str = "") -> QPushButton:
    btn = QPushButton(text, parent)
    if variant:
        btn.setProperty("variant", variant)
    if icon:
        role = "accent_text" if variant == "primary" else ("danger" if variant == "danger" else "text")
        set_themed_icon(btn, icon, role, 16)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    if tooltip:
        btn.setToolTip(tooltip)
    return btn


class MouseOnlyButton(QPushButton):
    """Botão que só é acionado por um clique real do mouse (botão esquerdo).

    Não recebe foco, ignora o teclado e não reage a ``click()``/``animateClick()``: quem
    o usa conecta ``mouse_clicked`` (e não ``clicked``). Serve para a saída do modo de
    teste de controles, que o próprio controle jamais pode acionar."""

    mouse_clicked = Signal()

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAutoDefault(False)
        self.setDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._armed = False

    def keyPressEvent(self, event) -> None:  # noqa: N802
        event.ignore()

    def keyReleaseEvent(self, event) -> None:  # noqa: N802
        event.ignore()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._armed = True
            self.setDown(True)
            event.accept()
        else:
            event.ignore()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        was_armed, self._armed = self._armed, False
        self.setDown(False)
        if (was_armed and event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.position().toPoint())):
            self.mouse_clicked.emit()
        event.accept()


class Card(QFrame):
    def __init__(self, parent: QWidget | None = None, padding: int = 20) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(padding, padding, padding, padding)
        self.body.setSpacing(14)


class SettingsSection(Card):
    def __init__(self, title: str, icon_name: str, description: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent, padding=22)
        header = QHBoxLayout()
        header.setSpacing(12)
        badge = QLabel(self)
        self.badge = badge
        set_themed_icon(badge, icon_name, "accent", 20)
        badge.setFixedSize(36, 36)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.apply_palette()
        header.addWidget(badge)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(label(title, "section-title", self))
        if description:
            titles.addWidget(label(description, "muted", self, wrap=True))
        header.addLayout(titles, 1)
        self.body.addLayout(header)

    def apply_palette(self) -> None:
        p = current_palette()
        self.badge.setStyleSheet(
            f"background: {with_alpha(p.accent, 0.12).name(QColor.NameFormat.HexArgb)}; border-radius: 10px;")

    def add_row(self, title: str, description: str = "",
                trailing: QWidget | list[QWidget] | None = None) -> "SettingRow":
        divider = QFrame(self)
        divider.setProperty("divider", True)
        self.body.addWidget(divider)
        row = SettingRow(title, description, trailing, self)
        self.body.addWidget(row)
        return row


class SettingRow(QWidget):
    def __init__(self, title: str, description: str = "",
                 trailing: QWidget | list[QWidget] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        texts = QVBoxLayout()
        texts.setSpacing(3)
        self.title_label = label(title, None, self)
        texts.addWidget(self.title_label)
        self.description_label = label(description, "muted", self, wrap=True)
        self.description_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.description_label.setVisible(bool(description))
        texts.addWidget(self.description_label)
        layout.addLayout(texts, 1)
        widgets = trailing if isinstance(trailing, list) else ([trailing] if trailing else [])
        for widget in widgets:
            layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_description(self, text: str) -> None:
        self.description_label.setText(text)
        self.description_label.setVisible(bool(text))


class _GlowIcon(QWidget):
    def __init__(self, icon_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.icon_name = icon_name
        self.setFixedSize(112, 112)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QRectF(self.rect()).center()
        glow = QRadialGradient(center, 56)
        glow.setColorAt(0.0, with_alpha(p.accent_2, 0.28))
        glow.setColorAt(0.55, with_alpha(p.accent, 0.10))
        glow.setColorAt(1.0, with_alpha(p.accent, 0.0))
        painter.setBrush(glow)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(self.rect())
        painter.setBrush(QColor(p.surface))
        painter.setPen(with_alpha(p.border_strong, 1))
        painter.drawEllipse(center, 32, 32)
        pm = icons.pixmap(self.icon_name, p.accent, 28)
        painter.drawPixmap(int(center.x() - 14), int(center.y() - 14), pm)
        painter.end()


class EmptyState(QWidget):
    """Mensagem centralizada para páginas sem conteúdo."""

    def __init__(self, icon_name: str, title: str, text: str, badge: str = "",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 40, 24, 40)
        layout.setSpacing(10)
        layout.addStretch(1)
        layout.addWidget(_GlowIcon(icon_name, self), 0, Qt.AlignmentFlag.AlignHCenter)
        if badge:
            b = label(badge, "badge", self)
            layout.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
        t = label(title, "empty-title", self)
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(t)
        body = label(text, "muted", self, wrap=True)
        body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.setMaximumWidth(500)
        # Sem flag de alinhamento: com ela o layout ignora a altura calculada
        # pela quebra de linha e o texto fica cortado.
        centered = QHBoxLayout()
        centered.addStretch(1)
        centered.addWidget(body, 10)
        centered.addStretch(1)
        layout.addLayout(centered)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(10)
        self.actions.addStretch(1)
        self.actions.addStretch(1)
        layout.addSpacing(6)
        layout.addLayout(self.actions)
        layout.addStretch(2)

    def add_action(self, btn: QPushButton) -> None:
        self.actions.insertWidget(self.actions.count() - 1, btn)


class StatCard(Card):
    """Cartão com ícone, rótulo e um valor de destaque."""

    def __init__(self, icon_name: str, caption: str, value: str = "—", parent: QWidget | None = None) -> None:
        super().__init__(parent, padding=16)
        self.body.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(8)
        ic = QLabel(self)
        set_themed_icon(ic, icon_name, "accent", 16)
        top.addWidget(ic)
        self.caption_label = label(caption, "muted", self)
        top.addWidget(self.caption_label, 1)
        self.body.addLayout(top)
        self.value_label = label(value, "stat-value", self)
        self.body.addWidget(self.value_label)
        self.detail_label = label("", "faint", self, wrap=True)
        self.detail_label.hide()
        self.body.addWidget(self.detail_label)
        self.body.addStretch(1)   # valores alinhados no topo em todos os cartões

    def set_value(self, value: str, detail: str = "") -> None:
        self.value_label.setText(value)
        self.detail_label.setText(detail)
        self.detail_label.setVisible(bool(detail))


def clear_layout(layout) -> None:
    """Remove e apaga todos os itens de um layout."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()          # some na hora; a exclusão acontece no laço de eventos
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())
