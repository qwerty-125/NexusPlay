"""Página Biblioteca: grade/lista de jogos com busca, filtros e ordenação."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QProcess, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QFrame, QHBoxLayout, QLineEdit, QMenu, QStackedWidget, QWidget,
)

from nexus_play.core.library import LibraryError
from nexus_play.core.models import SORT_OPTIONS, VIEW_OPTIONS, GameQuery
from nexus_play.ui import icons
from nexus_play.ui.dialogs import confirm
from nexus_play.ui.dialogs.categories_dialog import CategoriesDialog
from nexus_play.ui.dialogs.game_dialog import GameDialog
from nexus_play.ui.pages.base import Page
from nexus_play.ui.theme import current_palette
from nexus_play.ui.widgets.common import EmptyState, button, label
from nexus_play.ui.widgets.cover_cache import CoverCache
from nexus_play.ui.widgets.game_views import GameGridView, GameTableModel, GameTableView

log = logging.getLogger("nexus.ui.library")

ALL = -1  # valor "Todas" nos filtros


def jogos(n: int) -> str:
    return "1 jogo" if n == 1 else f"{n} jogos"


class LibraryPage(Page):
    page_id = "library"
    title = "Biblioteca"
    subtitle = "Todos os seus jogos em um só lugar."
    scrollable = False

    def build(self) -> None:
        self.library = self.context.library
        settings = self.context.settings
        self.covers = CoverCache(self.context.assets, parent=self)
        self.model = GameTableModel(self.covers, self)

        self.add_btn = button("Adicionar jogo", variant="primary", icon="plus", tooltip="Adicionar jogo (Ctrl+N)")
        self.add_btn.clicked.connect(lambda: self.add_game())
        self.import_btn = button("Importar", icon="download",
                                 tooltip="Importar de pastas, arquivos e lojas (Ctrl+I) · Procurar novos (F5)")
        self.import_btn.clicked.connect(lambda: self.window_ref.open_import())
        self.header_layout.addWidget(self.import_btn, 0, Qt.AlignmentFlag.AlignBottom)
        self.header_layout.addSpacing(8)
        self.header_layout.addWidget(self.add_btn, 0, Qt.AlignmentFlag.AlignBottom)

        # ---- barra de ferramentas
        toolbar = QFrame()
        toolbar.setObjectName("Toolbar")
        tl = QHBoxLayout(toolbar)
        tl.setContentsMargins(10, 8, 10, 8)
        tl.setSpacing(8)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Buscar por nome, desenvolvedora ou gênero  (Ctrl+F)")
        self.search_edit.setClearButtonEnabled(True)
        self._search_action = self.search_edit.addAction(icons.icon("search", current_palette().text_muted, 16),
                                                         QLineEdit.ActionPosition.LeadingPosition)
        self.search_edit.setMinimumWidth(220)
        tl.addWidget(self.search_edit, 1)

        self.view_combo = self._combo(VIEW_OPTIONS, settings.get("library.filter_view"), "Exibir")
        self.sort_combo = self._combo(SORT_OPTIONS, settings.get("library.sort"), "Ordenar por")
        tl.addWidget(self.view_combo)
        tl.addWidget(self.sort_combo)

        self.grid_btn = self._segment("grid", "Grade (Ctrl+G)")
        self.list_btn = self._segment("list", "Lista (Ctrl+G)")
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_group.addButton(self.grid_btn)
        self.mode_group.addButton(self.list_btn)
        tl.addWidget(self.grid_btn)
        tl.addWidget(self.list_btn)

        self.categories_btn = button("Categorias", icon="tag", tooltip="Criar e organizar categorias")
        self.categories_btn.clicked.connect(self.manage_categories)
        tl.addWidget(self.categories_btn)
        self.body.addWidget(toolbar)

        # ---- filtros
        filters = QHBoxLayout()
        filters.setSpacing(8)
        filters.addWidget(label("Filtrar:", "muted"))
        self.platform_combo = QComboBox()
        self.category_combo = QComboBox()
        self.genre_combo = QComboBox()
        for combo, tip in ((self.platform_combo, "Plataforma"), (self.category_combo, "Categoria"),
                           (self.genre_combo, "Gênero")):
            combo.setToolTip(tip)
            combo.setMinimumWidth(160)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            filters.addWidget(combo)
        self.clear_btn = button("Limpar filtros", variant="ghost", icon="close")
        self.clear_btn.clicked.connect(self.clear_filters)
        filters.addWidget(self.clear_btn)
        filters.addStretch(1)
        self.count_label = label("", "count")
        filters.addWidget(self.count_label)
        self.body.addLayout(filters)

        # ---- conteúdo
        self.stack = QStackedWidget()
        self.grid = GameGridView(self.model, self.covers)
        self.table = GameTableView(self.model)
        self.empty_library = EmptyState(
            "library", "Sua biblioteca está vazia",
            "Importe os jogos das suas pastas e das lojas instaladas (Steam, Epic, GOG) ou adicione "
            "um por um. Você também pode arrastar arquivos e pastas para esta janela.",
        )
        first_import = button("Importar jogos", variant="primary", icon="download")
        first_import.clicked.connect(lambda: self.window_ref.open_import())
        self.empty_library.add_action(first_import)
        first = button("Adicionar manualmente", icon="plus")
        first.clicked.connect(lambda: self.add_game())
        self.empty_library.add_action(first)
        self.no_results = EmptyState("search", "Nenhum jogo encontrado",
                                     "Nenhum jogo corresponde à busca e aos filtros atuais.")
        clear = button("Limpar busca e filtros", icon="close")
        clear.clicked.connect(self.clear_filters)
        self.no_results.add_action(clear)
        for widget in (self.grid, self.table, self.empty_library, self.no_results):
            self.stack.addWidget(widget)
        self.body.addWidget(self.stack, 1)

        for view in (self.grid, self.table):
            view.activated_game.connect(self.window_ref.show_game)
            view.play_requested.connect(self.window_ref.play_game)
            view.context_requested.connect(self._show_context_menu)
            view.pin_requested.connect(self.window_ref.toggle_pin)
        sessions = self.context.sessions
        sessions.session_started.connect(self._sync_running)
        sessions.session_ended.connect(self._sync_running)

        # ---- sinais
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(160)
        self._search_timer.timeout.connect(self.reload)
        self.search_edit.textChanged.connect(lambda _: self._search_timer.start())
        for combo in (self.view_combo, self.sort_combo, self.platform_combo, self.category_combo, self.genre_combo):
            combo.currentIndexChanged.connect(lambda _=0: self._on_filters_changed())
        self.grid_btn.clicked.connect(lambda: self.set_view_mode("grid"))
        self.list_btn.clicked.connect(lambda: self.set_view_mode("list"))
        self.library.games_changed.connect(self._on_library_changed)
        self.library.categories_changed.connect(self._refresh_filter_options)

        self._add_shortcut("Ctrl+F", self.focus_search)
        self._add_shortcut("Ctrl+G", self.toggle_view_mode)
        self._add_shortcut(QKeySequence.StandardKey.Delete, self.remove_selected)
        self._add_shortcut("F2", self.edit_selected)

        self._view_mode = settings.get("library.view_mode")
        self._refresh_filter_options()
        self.reload()

    # ------------------------------------------------------------- helpers UI
    def _combo(self, options: dict[str, str], current: str, tip: str) -> QComboBox:
        combo = QComboBox()
        combo.setToolTip(tip)
        for key, text in options.items():
            combo.addItem(text, key)
        combo.setCurrentIndex(max(0, combo.findData(current)))
        return combo

    def _segment(self, icon_name: str, tip: str):
        btn = button("", icon=icon_name, tooltip=tip)
        btn.setProperty("segmented", True)
        btn.setCheckable(True)
        btn.setIconSize(QSize(18, 18))
        return btn

    def _add_shortcut(self, keys, callback) -> None:
        shortcut = QShortcut(QKeySequence(keys), self)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(callback)

    def _fill(self, combo: QComboBox, all_text: str, items: list[tuple[str, object]]) -> None:
        current = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(all_text, ALL)
        for text, data in items:
            combo.addItem(text, data)
        idx = combo.findData(current)
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.blockSignals(False)
        if combo.currentData() != current and current is not None:
            self._on_filters_changed()

    def _refresh_filter_options(self) -> None:
        platforms = [p for p in self.library.list_platforms() if p.game_count > 0]
        self._fill(self.platform_combo, "Todas as plataformas", [(p.name, p.id) for p in platforms])
        self._fill(self.category_combo, "Todas as categorias",
                   [(f"{c.name} ({c.game_count})", c.id) for c in self.library.list_categories()])
        self._fill(self.genre_combo, "Todos os gêneros", [(g, g) for g in self.library.list_genres()])

    # --------------------------------------------------------------- consulta
    def current_query(self) -> GameQuery:
        def val(combo: QComboBox):
            data = combo.currentData()
            return None if data in (None, ALL) else data

        return GameQuery(
            text=self.search_edit.text(),
            platform_id=val(self.platform_combo),
            category_id=val(self.category_combo),
            genre=val(self.genre_combo),
            view=self.view_combo.currentData() or "all",
            sort=self.sort_combo.currentData() or "title",
            pinned_first=True,
        )

    def filters_active(self) -> bool:
        q = self.current_query()
        return bool(q.text.strip() or q.platform_id or q.category_id or q.genre or q.view != "all")

    def _on_filters_changed(self) -> None:
        self.context.settings.set("library.sort", self.sort_combo.currentData() or "title")
        self.context.settings.set("library.filter_view", self.view_combo.currentData() or "all")
        self.reload()

    def _on_library_changed(self) -> None:
        self._refresh_filter_options()
        self.reload()

    def _sync_running(self, *_args) -> None:
        self.model.set_running(self.context.sessions.running_game_ids())

    def apply_preset(self, view: str = "all", sort: str = "title") -> None:
        """Mostra a biblioteca com uma exibição e ordenação (atalhos da página Início)."""
        self.clear_filters()
        for combo, value in ((self.view_combo, view), (self.sort_combo, sort)):
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(value)))
            combo.blockSignals(False)
        self._on_filters_changed()

    def reload(self) -> None:
        selected = self.selected_ids()
        games = self.library.query(self.current_query())
        self.model.set_games(games)
        self.model.set_running(self.context.sessions.running_game_ids())
        total = self.library.count_library()
        self.clear_btn.setEnabled(self.filters_active())
        if total == 0:
            self.stack.setCurrentWidget(self.empty_library)
        elif not games:
            self.stack.setCurrentWidget(self.no_results)
        else:
            self.stack.setCurrentWidget(self.grid if self._view_mode == "grid" else self.table)
            if selected:
                self.current_view().select_ids(selected)
        self.grid_btn.setChecked(self._view_mode == "grid")
        self.list_btn.setChecked(self._view_mode == "list")
        shown = len(games)
        self.count_label.setText(jogos(shown) if shown == total else f"{shown} de {total}")
        self.subtitle_label.setText(
            "Todos os seus jogos em um só lugar." if total == 0 else f"{jogos(total)} na sua biblioteca."
        )

    # ------------------------------------------------------------ visualização
    def current_view(self) -> GameGridView | GameTableView:
        return self.grid if self._view_mode == "grid" else self.table

    def set_view_mode(self, mode: str) -> None:
        if mode not in ("grid", "list"):
            return
        selected = self.selected_ids()
        self._view_mode = mode
        self.context.settings.set("library.view_mode", mode)
        self.reload()
        if selected:
            self.current_view().select_ids(selected)

    def toggle_view_mode(self) -> None:
        self.set_view_mode("list" if self._view_mode == "grid" else "grid")

    def focus_search(self) -> None:
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    def clear_filters(self) -> None:
        for combo in (self.platform_combo, self.category_combo, self.genre_combo, self.view_combo):
            combo.blockSignals(True)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)
        self.search_edit.blockSignals(True)
        self.search_edit.clear()
        self.search_edit.blockSignals(False)
        self._on_filters_changed()

    def selected_ids(self) -> list[int]:
        if not hasattr(self, "grid"):
            return []
        return self.current_view().selected_ids()

    def on_theme_changed(self) -> None:
        self._search_action.setIcon(icons.icon("search", current_palette().text_muted, 16))

    def on_shown(self) -> None:
        self.current_view().setFocus()

    # ------------------------------------------------------------------ ações
    def add_game(self, initial_target: str | None = None) -> None:
        dialog = GameDialog(self.library, None, self.window(), initial_target=initial_target)
        if dialog.exec() and dialog.saved_game:
            game = dialog.saved_game
            self._reveal(game.id)
            self.toast(f"“{game.title}” foi adicionado à biblioteca.", "success")

    def edit_game(self, game_id: int) -> None:
        game = self.library.get(game_id)
        if game is None:
            self.toast("Este jogo não existe mais na biblioteca.", "error")
            self.reload()
            return
        dialog = GameDialog(self.library, game, self.window())
        if dialog.exec() and dialog.saved_game:
            self._reveal(game_id)
            self.toast("Alterações salvas.", "success")

    def edit_selected(self) -> None:
        ids = self.selected_ids()
        if ids:
            self.edit_game(ids[0])

    def _reveal(self, game_id: int) -> None:
        """Seleciona o jogo; se os filtros o escondem, limpa-os."""
        self.reload()
        if self.model.row_of(game_id) < 0:
            self.clear_filters()
        view = self.current_view()
        view.select_ids([game_id])
        row = self.model.row_of(game_id)
        if row >= 0:
            view.scrollTo(self.model.index(row, 0))

    def remove_selected(self) -> None:
        ids = self.selected_ids()
        if not ids:
            return
        games = [self.model.game_at(self.model.row_of(i)) for i in ids]
        names = [g.title for g in games if g]
        if len(names) == 1:
            text = f"Remover “{names[0]}” da biblioteca?"
        else:
            text = f"Remover {len(names)} jogos da biblioteca?"
        informative = ("Os arquivos do jogo no seu computador não serão apagados. "
                       "O histórico e o tempo de jogo registrados no Nexus Play serão perdidos.")
        if not confirm.ask(self, text, informative, confirm_text="Remover", danger=True):
            return
        try:
            removed = self.library.remove_games(ids)
        except Exception as exc:  # noqa: BLE001
            log.exception("Falha ao remover jogos")
            self.toast(f"Não foi possível remover: {exc}", "error")
            return
        self.toast(f"{jogos(len(removed))} removido{'s' if len(removed) != 1 else ''} da biblioteca.", "success")

    def set_favorite(self, ids: list[int], value: bool) -> None:
        self.library.set_favorite(ids, value)

    def set_hidden(self, ids: list[int], value: bool) -> None:
        self.library.set_hidden(ids, value)
        if value:
            self.toast(
                f"{jogos(len(ids))} ocultado{'s' if len(ids) != 1 else ''}. Use “Exibir: Ocultos” para vê-los.",
                "info",
            )

    def open_location(self, game_id: int) -> None:
        game = self.library.get(game_id)
        if game is None:
            return
        if game.launch_type in ("executable", "file", "emulator"):
            path = Path(game.launch_target)
            args = ["/select,", str(path)]
        else:
            path = Path(game.install_dir or "")
            args = [str(path)]
        if (game.launch_type not in ("executable", "file", "emulator") and not game.install_dir) or not path.exists():
            self.toast("O arquivo ou a pasta do jogo não foi encontrado. Verifique o caminho.", "error")
            return
        if not QProcess.startDetached("explorer.exe", args):
            self.toast("Não foi possível abrir o Explorador de Arquivos.", "error")

    def check_path(self, game_id: int) -> None:
        try:
            status = self.library.refresh_install_status(game_id)
        except LibraryError as exc:
            self.toast(str(exc), "error")
            return
        if status == "installed":
            self.toast("Arquivo encontrado. O caminho está correto.", "success")
        elif status == "missing":
            self.toast("O arquivo não foi encontrado. Edite o jogo para corrigir o caminho.", "warning")
        else:
            self.toast("Este tipo de jogo não usa um arquivo local.", "info")

    def manage_categories(self) -> None:
        CategoriesDialog(self.library, self.window()).exec()

    # ---------------------------------------------------------- menu de contexto
    def build_context_menu(self, ids: list[int]) -> QMenu:
        p = current_palette()
        menu = QMenu(self)
        games = [g for g in (self.model.game_at(self.model.row_of(i)) for i in ids) if g]
        single = games[0] if len(games) == 1 else None

        if single:
            running = self.context.sessions.is_running(single.id)
            play = menu.addAction(icons.icon("play", p.success, 16), "Em execução" if running else "Jogar")
            play.setShortcut("Return")
            play.setEnabled(not running)
            font = play.font()
            font.setBold(True)
            play.setFont(font)
            play.triggered.connect(lambda: self.window_ref.play_game(single.id))
            details = menu.addAction(icons.icon("info", p.text, 16), "Ver detalhes")
            details.setShortcut("Space")
            details.triggered.connect(lambda: self.window_ref.show_game(single.id))
            menu.addSeparator()
            edit = menu.addAction(icons.icon("edit", p.text, 16), "Editar informações…")
            edit.setShortcut("F2")
            edit.triggered.connect(lambda: self.edit_game(single.id))
        all_fav = all(g.is_favorite for g in games)
        fav = menu.addAction(icons.icon("star", p.warning, 16),
                             "Remover dos favoritos" if all_fav else "Adicionar aos favoritos")
        fav.triggered.connect(lambda: self.set_favorite(ids, not all_fav))
        all_pinned = all(g.is_pinned for g in games)
        pin = menu.addAction(icons.icon("pin", current_palette().text, 16),
                             "Desafixar" if all_pinned else "Fixar no topo")
        pin.triggered.connect(lambda: self.library.set_pinned(ids, not all_pinned))
        all_hidden = all(g.is_hidden for g in games)
        hide = menu.addAction(icons.icon("eye" if all_hidden else "eye-off", p.text, 16),
                              "Mostrar na biblioteca" if all_hidden else "Ocultar")
        hide.triggered.connect(lambda: self.set_hidden(ids, not all_hidden))

        cat_menu = menu.addMenu(icons.icon("tag", p.text, 16), "Categorias")
        categories = self.library.list_categories()
        for cat in categories:
            member = all(cat.id in g.category_ids for g in games)
            action = QAction(icons.icon("tag", cat.color or p.accent, 14), cat.name, cat_menu)
            action.setCheckable(True)
            action.setChecked(member)
            action.triggered.connect(
                lambda checked, cid=cat.id: self.library.set_category_membership(ids, cid, checked)
            )
            cat_menu.addAction(action)
        if categories:
            cat_menu.addSeparator()
        manage = cat_menu.addAction("Gerenciar categorias…")
        manage.triggered.connect(self.manage_categories)

        if single and (single.launch_type in ("executable", "file", "emulator") or single.install_dir):
            menu.addSeparator()
            loc = menu.addAction(icons.icon("folder", p.text, 16), "Abrir local do arquivo")
            loc.triggered.connect(lambda: self.open_location(single.id))
            chk = menu.addAction(icons.icon("refresh", p.text, 16), "Verificar caminho")
            chk.triggered.connect(lambda: self.check_path(single.id))

        menu.addSeparator()
        remove = menu.addAction(icons.icon("trash", p.danger, 16),
                                "Remover da biblioteca…" if single else f"Remover {len(games)} jogos…")
        remove.setShortcut(QKeySequence.StandardKey.Delete)
        remove.triggered.connect(self.remove_selected)
        return menu

    def _show_context_menu(self, global_pos) -> None:
        ids = self.selected_ids()
        if ids:
            self.build_context_menu(ids).exec(global_pos)
