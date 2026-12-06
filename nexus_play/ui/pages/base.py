"""Estrutura comum das páginas: cabeçalho + área rolável."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from nexus_play.ui.widgets.common import label

if TYPE_CHECKING:
    from nexus_play.core.context import AppContext
    from nexus_play.ui.main_window import MainWindow


class Page(QWidget):
    page_id = ""
    title = ""
    subtitle = ""
    scrollable = True

    def __init__(self, context: "AppContext", window: "MainWindow") -> None:
        super().__init__()
        self.context = context
        self.window_ref = window
        self.setObjectName(f"page-{self.page_id}")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header = QWidget(self)
        self.header_layout = QHBoxLayout(header)
        self.header_layout.setContentsMargins(40, 34, 40, 18)
        titles = QVBoxLayout()
        titles.setSpacing(4)
        self.title_label = label(self.title, "page-title", header)
        titles.addWidget(self.title_label)
        if self.subtitle:
            self.subtitle_label = label(self.subtitle, "page-subtitle", header, wrap=True)
            titles.addWidget(self.subtitle_label)
        self.header_layout.addLayout(titles, 1)
        outer.addWidget(header)

        content = QWidget()
        self.body = QVBoxLayout(content)
        self.body.setContentsMargins(40, 6, 40, 32)
        self.body.setSpacing(18)
        if self.scrollable:
            scroll = QScrollArea(self)
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setWidget(content)
            outer.addWidget(scroll, 1)
        else:
            outer.addWidget(content, 1)
        self.build()

    def build(self) -> None:
        """Monta o conteúdo da página (sobrescrito pelas subclasses)."""

    def on_shown(self) -> None:
        """Chamado sempre que a página passa a ser exibida."""

    def on_leave(self) -> None:
        """Chamado pela janela principal quando outra página vai ser exibida no lugar desta."""

    def on_theme_changed(self) -> None:
        """Chamado depois de uma troca de tema (cores definidas pela própria página)."""

    def toast(self, message: str, kind: str = "info") -> None:
        self.window_ref.toasts.show(message, kind)
