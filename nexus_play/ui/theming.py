"""Troca de tema com o aplicativo aberto.

A folha de estilo global é refeita por ``apply_theme``; widgets pintados à mão
leem ``current_palette()`` a cada pintura. O que fica "gravado" num widget é
atualizado aqui:

* ícones criados com ``set_themed_icon`` (guardam nome, papel da cor e tamanho);
* widgets com o método ``apply_palette()`` (estilos próprios).
"""

from __future__ import annotations

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QWidget

from nexus_play.ui import icons
from nexus_play.ui.theme import Palette, apply_theme, current_palette

ICON_NAME = "nxIcon"
ICON_ROLE = "nxIconRole"
ICON_SIZE = "nxIconSize"


def role_color(role: str, palette: Palette | None = None) -> str:
    p = palette or current_palette()
    return getattr(p, role, p.text)


def set_themed_icon(widget: QWidget, name: str, role: str = "text", size: int = 16) -> None:
    """Ícone que acompanha o tema (``role`` = cor da paleta: text, accent, danger…)."""
    widget.setProperty(ICON_NAME, name)
    widget.setProperty(ICON_ROLE, role)
    widget.setProperty(ICON_SIZE, size)
    _paint_icon(widget)


def _paint_icon(widget: QWidget) -> None:
    name = widget.property(ICON_NAME)
    if not name:
        return
    color = role_color(widget.property(ICON_ROLE) or "text")
    size = int(widget.property(ICON_SIZE) or 16)
    if isinstance(widget, QAbstractButton):
        widget.setIcon(icons.icon(name, color, size))
        if widget.iconSize() != QSize(size, size) and size > 16:
            widget.setIconSize(QSize(size, size))
    elif isinstance(widget, QLabel):
        widget.setPixmap(icons.pixmap(name, color, size))


def change_theme(app: QApplication, palette: Palette) -> None:
    """Aplica a paleta a toda a interface aberta."""
    apply_theme(app, palette)
    for widget in app.allWidgets():
        try:
            _paint_icon(widget)
            refresh = getattr(widget, "apply_palette", None)
            if callable(refresh):
                refresh()
            widget.update()
        except RuntimeError:     # widget sendo destruído
            continue
