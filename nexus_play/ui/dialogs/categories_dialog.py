"""Gerenciamento de categorias personalizadas."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QColorDialog, QDialog, QHBoxLayout, QInputDialog, QLineEdit, QListWidget, QListWidgetItem,
    QVBoxLayout, QWidget,
)

from nexus_play.core.library import LibraryService
from nexus_play.data.repositories.categories import CategoryError
from nexus_play.ui import icons
from nexus_play.ui.dialogs import confirm
from nexus_play.ui.widgets.common import button, label
from nexus_play.ui.screen_fit import fit_to_screen


def _jogos(n: int) -> str:
    return "1 jogo" if n == 1 else f"{n} jogos"


class CategoriesDialog(QDialog):
    def __init__(self, library: LibraryService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.library = library
        self.setWindowTitle("Categorias")
        fit_to_screen(self, 560, 520, 420, 360)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(12)
        root.addWidget(label("Categorias", "section-title"))
        root.addWidget(label(
            "Organize seus jogos do seu jeito. Excluir uma categoria não remove os jogos dela.",
            "muted", wrap=True,
        ))

        add_row = QHBoxLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Nome da nova categoria")
        self.name_edit.returnPressed.connect(self._add)
        self.add_btn = button("Adicionar", variant="primary", icon="plus")
        self.add_btn.clicked.connect(self._add)
        add_row.addWidget(self.name_edit, 1)
        add_row.addWidget(self.add_btn)
        root.addLayout(add_row)

        self.list = QListWidget()
        self.list.setObjectName("CategoryList")
        self.list.currentRowChanged.connect(lambda _: self._update_buttons())
        self.list.itemDoubleClicked.connect(lambda _: self._rename())
        root.addWidget(self.list, 1)

        actions = QHBoxLayout()
        self.rename_btn = button("Renomear", icon="edit")
        self.rename_btn.clicked.connect(self._rename)
        self.color_btn = button("Cor", icon="palette")
        self.color_btn.clicked.connect(self._color)
        self.up_btn = button("", icon="chevron-up", tooltip="Mover para cima")
        self.up_btn.clicked.connect(lambda: self._move(-1))
        self.down_btn = button("", icon="chevron-down", tooltip="Mover para baixo")
        self.down_btn.clicked.connect(lambda: self._move(1))
        self.delete_btn = button("Excluir", variant="danger", icon="trash")
        self.delete_btn.clicked.connect(self._delete)
        for b in (self.rename_btn, self.color_btn, self.up_btn, self.down_btn):
            actions.addWidget(b)
        actions.addStretch(1)
        actions.addWidget(self.delete_btn)
        root.addLayout(actions)

        self.error_label = label("", "muted", wrap=True)
        root.addWidget(self.error_label)
        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close = button("Fechar")
        close.clicked.connect(self.accept)
        close_row.addWidget(close)
        root.addLayout(close_row)
        self.reload()

    def reload(self, select_id: int | None = None) -> None:
        current = select_id if select_id is not None else self.current_id()
        self.list.clear()
        for cat in self.library.list_categories():
            item = QListWidgetItem(f"{cat.name}    ·    {_jogos(cat.game_count)}")
            item.setData(Qt.ItemDataRole.UserRole, cat.id)
            item.setData(Qt.ItemDataRole.UserRole + 1, cat.name)
            item.setData(Qt.ItemDataRole.UserRole + 2, cat.color)
            item.setIcon(icons.icon("tag", cat.color or "#5B7CFF", 16))
            self.list.addItem(item)
            if cat.id == current:
                self.list.setCurrentItem(item)
        self._update_buttons()

    def current_id(self) -> int | None:
        item = self.list.currentItem()
        return int(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _update_buttons(self) -> None:
        has = self.current_id() is not None
        row = self.list.currentRow()
        for b in (self.rename_btn, self.color_btn, self.delete_btn):
            b.setEnabled(has)
        self.up_btn.setEnabled(has and row > 0)
        self.down_btn.setEnabled(has and row < self.list.count() - 1)

    def _show_error(self, message: str) -> None:
        self.error_label.setText(message)

    def _add(self) -> None:
        try:
            cat = self.library.add_category(self.name_edit.text())
        except CategoryError as exc:
            self._show_error(str(exc))
            return
        self.name_edit.clear()
        self._show_error("")
        self.reload(cat.id)

    def _rename(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        cid = int(item.data(Qt.ItemDataRole.UserRole))
        old = item.data(Qt.ItemDataRole.UserRole + 1)
        name, ok = QInputDialog.getText(self, "Renomear categoria", "Novo nome:", text=old)
        if not ok:
            return
        try:
            self.library.update_category(cid, name, None)
        except CategoryError as exc:
            self._show_error(str(exc))
            return
        self._show_error("")
        self.reload(cid)

    def _color(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        cid = int(item.data(Qt.ItemDataRole.UserRole))
        initial = QColor(item.data(Qt.ItemDataRole.UserRole + 2) or "#5B7CFF")
        color = QColorDialog.getColor(initial, self, "Cor da categoria")
        if not color.isValid():
            return
        self.library.update_category(cid, item.data(Qt.ItemDataRole.UserRole + 1), color.name())
        self.reload(cid)

    def _move(self, offset: int) -> None:
        cid = self.current_id()
        if cid is not None:
            self.library.move_category(cid, offset)
            self.reload(cid)

    def _delete(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        cid = int(item.data(Qt.ItemDataRole.UserRole))
        name = item.data(Qt.ItemDataRole.UserRole + 1)
        if not confirm.ask(
            self, f"Excluir a categoria “{name}”?",
            "Os jogos dela continuam na biblioteca; apenas o agrupamento é removido.",
            confirm_text="Excluir categoria", danger=True,
        ):
            return
        self.library.delete_category(cid)
        self.reload()
