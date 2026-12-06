"""Janelas que cabem na tela, inclusive em notebooks e telas pequenas.

O tamanho preferido e o mínimo de uma janela são limitados à área útil da
tela onde ela vai aparecer (sem a barra de tarefas), e a janela fica
centralizada nessa área. Os botões de ação ficam sempre visíveis: o conteúdo
que não couber rola dentro da janela (ver ``scroll_body``).
"""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QFrame, QScrollArea, QWidget

# Fração da área útil que a janela pode ocupar (deixa a borda e a sombra à vista).
SCREEN_FRACTION = 0.94


def available_geometry(widget: QWidget | None = None) -> QRect:
    """Área útil da tela da janela-mãe (ou da tela sob o cursor)."""
    screen = None
    anchor = widget.parentWidget() if widget is not None else None
    if anchor is not None and anchor.window().isVisible():
        screen = anchor.window().screen()
    if screen is None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
    return screen.availableGeometry() if screen is not None else QRect(0, 0, 1280, 720)


def fit_to_screen(window: QWidget, width: int, height: int, min_width: int, min_height: int) -> None:
    """Aplica o tamanho preferido e o mínimo sem passar da área útil da tela."""
    area = available_geometry(window)
    max_w = max(320, int(area.width() * SCREEN_FRACTION))
    max_h = max(240, int(area.height() * SCREEN_FRACTION))
    window.setMinimumSize(min(min_width, max_w), min(min_height, max_h))
    window.resize(min(width, max_w), min(height, max_h))
    window.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
    geometry = window.frameGeometry()
    geometry.moveCenter(area.center())
    window.move(max(area.left(), geometry.left()), max(area.top(), geometry.top()))


def scroll_body(content: QWidget) -> QScrollArea:
    """Envolve o conteúdo numa área com rolagem vertical, sem moldura."""
    scroll = QScrollArea()
    scroll.setObjectName("FitScroll")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    scroll.setStyleSheet("QScrollArea#FitScroll, QScrollArea#FitScroll > QWidget > QWidget "
                         "{ background: transparent; }")
    scroll.setWidget(content)
    return scroll
