"""Adicionar jogos do Flashpoint à biblioteca: biblioteca principal (catálogo)
e curations (aba “Curar” do Flashpoint Launcher).

Tudo é lido sem alterar o Flashpoint. Os jogos adicionados continuam sendo
abertos pelo Flashpoint Launcher.
"""

from __future__ import annotations

import itertools
import logging
from dataclasses import dataclass

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLineEdit, QProgressDialog,
    QTabBar, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from nexus_play.core.flashpoint import FlashpointAddReport
from nexus_play.integrations.flashpoint import LIBRARY_LABELS, LIBRARY_SINGULAR, FlashpointError, FPGame
from nexus_play.integrations.flashpoint_curations import Curation
from nexus_play.ui.dialogs import confirm
from nexus_play.ui.theme import current_palette
from nexus_play.ui.widgets.common import button, label
from nexus_play.ui.widgets.tasks import BackgroundTask
from nexus_play.ui.screen_fit import fit_to_screen

log = logging.getLogger("nexus.ui.flashpoint")

RESULT_LIMIT = 300
COL_CHECK, COL_TITLE, COL_PLATFORM, COL_DEVELOPER, COL_YEAR, COL_LIBRARY, COL_STATUS = range(7)

SCOPE_MAIN, SCOPE_CURATIONS = 0, 1
SOURCE_SEARCH = "search"
SOURCE_RECENT = "recent"


def jogos(n: int) -> str:
    return "1 jogo" if n == 1 else f"{n} jogos"


def item_key(item: FPGame | Curation) -> str:
    return f"cur:{item.folder}" if isinstance(item, Curation) else item.id


@dataclass
class _Row:
    status: str
    color: str
    tooltip: str
    in_library: bool


class FlashpointDialog(QDialog):
    def __init__(self, context, parent=None, *, scope: int = SCOPE_MAIN) -> None:
        super().__init__(parent)
        self.context = context
        self.service = context.flashpoint
        self.results: list[FPGame | Curation] = []
        # Itens marcados (continuam marcados ao trocar a busca ou a aba).
        self._selected: dict[str, FPGame | Curation] = {}
        self.in_library: dict[str, int] = {}
        self.curations_in_library: dict[str, int] = {}
        self.report: FlashpointAddReport | None = None
        self.playlists = []
        self.all_curations: list[Curation] | None = None
        self._task: BackgroundTask | None = None
        self._seq = itertools.count(1)
        self._current_seq = 0
        self._filling = False

        self.setWindowTitle("Adicionar jogos do Flashpoint")
        self.setModal(True)
        fit_to_screen(self, 1060, 720, 640, 420)
        self._build()

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(300)
        self._debounce.timeout.connect(self.run_search)

        self._filling = True
        self.scope_tabs.setCurrentIndex(scope)
        self._filling = False
        self._apply_scope()
        self._load_filters()

    @property
    def scope(self) -> int:
        return self.scope_tabs.currentIndex()

    # ------------------------------------------------------------------ tela
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 22)
        root.setSpacing(12)
        root.addWidget(label("Adicionar jogos do Flashpoint", "page-title"))
        self.subtitle = label("", "page-subtitle", wrap=True)
        root.addWidget(self.subtitle)

        self.scope_tabs = QTabBar()
        self.scope_tabs.setDrawBase(False)
        self.scope_tabs.setExpanding(False)
        self.scope_tabs.addTab("Biblioteca principal")
        self.scope_tabs.addTab("Curations (aba Curar)")
        self.scope_tabs.setTabToolTip(SCOPE_MAIN, "Jogos publicados no catálogo do Flashpoint.")
        self.scope_tabs.setTabToolTip(
            SCOPE_CURATIONS, "Curations instaladas, importadas ou criadas na aba Curar do Flashpoint "
                             "(pasta Curations\\Working), mesmo as que não foram publicadas.")
        self.scope_tabs.currentChanged.connect(lambda _i: self._on_scope_changed())
        root.addWidget(self.scope_tabs)

        filters = QHBoxLayout()
        filters.setSpacing(8)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Buscar por nome, desenvolvedora ou série…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(lambda _t: self.schedule_search())
        filters.addWidget(self.search_edit, 3)
        self.source_combo = QComboBox()
        self.source_combo.setToolTip("Buscar em todo o catálogo, numa playlist do Flashpoint ou nos jogados recentemente.")
        self.source_combo.addItem("Todo o catálogo", SOURCE_SEARCH)
        self.source_combo.addItem("Jogados recentemente no Flashpoint", SOURCE_RECENT)
        self.source_combo.currentIndexChanged.connect(lambda _i: self.run_search())
        filters.addWidget(self.source_combo, 2)
        self.library_combo = QComboBox()
        self.library_combo.addItem("Jogos e animações", None)
        for key, text in LIBRARY_LABELS.items():
            self.library_combo.addItem(text, key)
        self.library_combo.currentIndexChanged.connect(lambda _i: self.run_search())
        filters.addWidget(self.library_combo, 1)
        self.platform_combo = QComboBox()
        self.platform_combo.addItem("Todas as plataformas", None)
        self.platform_combo.currentIndexChanged.connect(lambda _i: self.run_search())
        filters.addWidget(self.platform_combo, 1)
        root.addLayout(filters)

        self.table = QTableWidget(0, 7)
        self.table.setObjectName("GameTable")
        self.table.setHorizontalHeaderLabels(["", "Título", "Plataforma", "Desenvolvedora", "Ano", "Tipo", "Situação"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(COL_CHECK, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(COL_CHECK, 40)
        header.setSectionResizeMode(COL_TITLE, QHeaderView.ResizeMode.Stretch)
        for col, width in ((COL_PLATFORM, 110), (COL_DEVELOPER, 170), (COL_YEAR, 60), (COL_LIBRARY, 90),
                           (COL_STATUS, 170)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self.table.setColumnWidth(col, width)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.cellDoubleClicked.connect(lambda row, _c: self._toggle_row(row))
        root.addWidget(self.table, 1)

        self.status_label = label("", "faint", wrap=True)
        root.addWidget(self.status_label)

        footer = QHBoxLayout()
        self.show_btn = button("Mostrar no Flashpoint", icon="external",
                               tooltip="Abre o Flashpoint Launcher já com o jogo selecionado.")
        self.show_btn.clicked.connect(self.show_in_flashpoint)
        footer.addWidget(self.show_btn)
        self.count_label = label("", "muted")
        footer.addSpacing(8)
        footer.addWidget(self.count_label)
        footer.addStretch(1)
        close = button("Fechar")
        close.clicked.connect(self.reject)
        footer.addWidget(close)
        self.add_btn = button("Adicionar", variant="primary", icon="plus")
        self.add_btn.clicked.connect(self.add_selected)
        footer.addWidget(self.add_btn)
        root.addLayout(footer)
        self._update_buttons()

    def _apply_scope(self) -> None:
        main = self.scope == SCOPE_MAIN
        self.source_combo.setVisible(main)
        self.show_btn.setText("Mostrar no Flashpoint" if main else "Abrir pasta da curation")
        self.show_btn.setToolTip("Abre o Flashpoint Launcher já com o jogo selecionado." if main else
                                 "Mostra a pasta da curation no Explorador (sem alterar nada).")

    def _on_scope_changed(self) -> None:
        if self._filling:
            return
        self._apply_scope()
        self.run_search()

    # ---------------------------------------------------------------- filtros
    def _load_filters(self) -> None:
        install = self.service.install()
        if install is None:
            self.subtitle.setText(self.service.last_error or "O Flashpoint não foi encontrado neste computador.")
            self.search_edit.setEnabled(False)
            self.scope_tabs.setEnabled(False)
            return
        self.subtitle.setText(
            f"{install.version} · {install.root}. Os jogos são abertos pelo Flashpoint Launcher; "
            "a primeira vez pode exigir download pelo próprio Flashpoint.")
        service = self.service

        def work(cancel, progress):
            catalog = service.catalog()
            return catalog.platforms(), catalog.playlists(), service.library_ids(), service.curation_ids()

        task = BackgroundTask(work, self)
        task.finished.connect(self._on_filters_loaded)
        self._filters_task = task.start()

    def _on_filters_loaded(self, result) -> None:
        if isinstance(result, BaseException):
            self.subtitle.setText(str(result))
            if self.scope == SCOPE_MAIN:
                self.search_edit.setEnabled(False)
            self.in_library, self.curations_in_library = {}, self.service.curation_ids()
            self.run_search()
            return
        platforms, playlists, in_library, curations_in_library = result
        self.in_library = in_library
        self.curations_in_library = curations_in_library
        self.playlists = playlists
        self._filling = True
        for name, count in platforms[:40]:
            self.platform_combo.addItem(f"{name} ({count:,})".replace(",", "."), name)
        for pl in playlists:
            self.source_combo.addItem(f"Playlist: {pl.title} ({len(pl.game_ids)})", pl.id)
        self._filling = False
        self.run_search()

    # ----------------------------------------------------------------- busca
    def schedule_search(self) -> None:
        self._debounce.start()

    def run_search(self) -> None:
        if self._filling or self.service.install() is None:
            return
        self._debounce.stop()
        scope = self.scope
        source = self.source_combo.currentData()
        text = self.search_edit.text().strip()
        library = self.library_combo.currentData()
        platform = self.platform_combo.currentData()
        playlist = next((p for p in self.playlists if p.id == source), None)
        service = self.service
        seq = next(self._seq)
        self._current_seq = seq
        cached_curations = self.all_curations

        def matches(g) -> bool:
            if library and g.library != library:
                return False
            if platform:
                platforms = g.platforms if isinstance(g, Curation) else [g.platform]
                if platform not in platforms:
                    return False
            if text:
                hay = f"{g.title} {g.developer} {g.series}".casefold()
                return all(w.casefold() in hay for w in text.split())
            return True

        def work(cancel, progress):
            if scope == SCOPE_CURATIONS:
                curations = cached_curations if cached_curations is not None else service.curations()
                return seq, scope, [c for c in curations if matches(c)], curations
            catalog = service.catalog()
            if playlist is not None:
                items = [g for g in catalog.get_many(playlist.game_ids, include_extreme=None) if matches(g)]
            elif source == SOURCE_RECENT:
                items = [g for g in catalog.recently_played(RESULT_LIMIT) if matches(g)]
            else:
                items = catalog.search(text, library=library, platform=platform, limit=RESULT_LIMIT + 1)
            return seq, scope, items, None

        self.status_label.setText("Buscando…")
        task = BackgroundTask(work, self)
        task.finished.connect(self._on_search_finished)
        self._task = task.start()

    def _on_search_finished(self, result) -> None:
        if isinstance(result, BaseException):
            self.status_label.setText(f"Não foi possível buscar: {result}")
            return
        seq, scope, items, curations = result
        if seq != self._current_seq:
            return  # resultado de uma busca antiga
        self._task = None
        if curations is not None:
            self.all_curations = curations
        truncated = scope == SCOPE_MAIN and len(items) > RESULT_LIMIT
        self.results = items[:RESULT_LIMIT] if scope == SCOPE_MAIN else items
        self._fill_table()
        if not self.results:
            if scope == SCOPE_CURATIONS and not self.all_curations:
                self.status_label.setText(
                    "Nenhuma curation na aba Curar do Flashpoint. Curations importadas ou criadas no Flashpoint "
                    "aparecem aqui (pasta Curations\\Working).")
            else:
                self.status_label.setText("Nada encontrado. Tente outro nome ou remova os filtros.")
        elif truncated:
            self.status_label.setText(
                f"Mostrando os primeiros {RESULT_LIMIT} resultados. Refine a busca para encontrar outros.")
        elif scope == SCOPE_CURATIONS:
            incomplete = sum(1 for c in self.results if c.problems)
            extra = f" · {incomplete} incompleta{'s' if incomplete != 1 else ''}" if incomplete else ""
            self.status_label.setText(
                f"{len(self.results)} curation{'s' if len(self.results) != 1 else ''}{extra}. Curations são "
                "abertas pelo Flashpoint Launcher como no botão “Executar” da aba Curar.")
        else:
            self.status_label.setText(f"{len(self.results)} resultado{'s' if len(self.results) != 1 else ''}.")

    def wait_search(self, timeout: float = 30.0) -> None:
        """Usado nos testes: espera a busca em andamento terminar."""
        for attr in ("_filters_task", "_task"):
            task = getattr(self, attr, None)
            if task is not None:
                task.wait(timeout)
        QApplication.processEvents()

    # ----------------------------------------------------------------- tabela
    def _row_info(self, item: FPGame | Curation) -> _Row:
        p = current_palette()
        if isinstance(item, Curation):
            if item.folder in self.curations_in_library:
                return _Row("Na biblioteca", p.text_muted, "", True)
            if item.uuid and item.uuid in self.in_library:
                return _Row("Publicada (já na biblioteca)", p.text_muted,
                            "Este jogo já está na sua biblioteca pela biblioteca principal do Flashpoint.", True)
            if item.problems:
                return _Row("Incompleta", p.warning, "\n".join(item.problems), False)
            return _Row("Disponível", p.success, "", False)
        if item.id in self.in_library:
            return _Row("Na biblioteca", p.text_muted, "", True)
        if item.broken:
            return _Row("Com problemas no Flashpoint", p.warning,
                        "O próprio Flashpoint marca este item como não funcionando corretamente.", False)
        return _Row("Disponível", p.success, "", False)

    def _fill_table(self) -> None:
        self._filling = True
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.results))
        for row, g in enumerate(self.results):
            info = self._row_info(g)
            check = QTableWidgetItem()
            flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
            if not info.in_library:
                flags |= Qt.ItemFlag.ItemIsUserCheckable
            check.setFlags(flags)
            check.setCheckState(Qt.CheckState.Checked if item_key(g) in self._selected and not info.in_library
                                else Qt.CheckState.Unchecked)
            self.table.setItem(row, COL_CHECK, check)
            if isinstance(g, Curation):
                kind = LIBRARY_SINGULAR.get(g.library, g.library.capitalize() or "—")
                values = {COL_TITLE: g.title, COL_PLATFORM: g.platform, COL_DEVELOPER: g.developer,
                          COL_YEAR: g.year, COL_LIBRARY: kind}
            else:
                values = {COL_TITLE: g.title, COL_PLATFORM: g.platform, COL_DEVELOPER: g.developer,
                          COL_YEAR: g.year, COL_LIBRARY: g.library_label}
            for col, text in values.items():
                item = QTableWidgetItem(text)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                if col == COL_TITLE:
                    tip = g.title
                    if g.description:
                        tip += "\n\n" + (g.description[:400] + ("…" if len(g.description) > 400 else ""))
                    if isinstance(g, Curation):
                        tip += f"\n\nPasta: {g.path}"
                    item.setToolTip(tip)
                self.table.setItem(row, col, item)
            status_item = QTableWidgetItem(info.status)
            status_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            status_item.setForeground(QColor(info.color))
            if info.tooltip:
                status_item.setToolTip(info.tooltip)
            self.table.setItem(row, COL_STATUS, status_item)
        self._filling = False
        self._update_buttons()

    def _toggle_row(self, row: int) -> None:
        item = self.table.item(row, COL_CHECK)
        if item is not None and item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            item.setCheckState(Qt.CheckState.Unchecked if item.checkState() == Qt.CheckState.Checked
                               else Qt.CheckState.Checked)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._filling or item.column() != COL_CHECK:
            return
        entry = self.results[item.row()]
        key = item_key(entry)
        if item.checkState() == Qt.CheckState.Checked:
            self._selected[key] = entry
        else:
            self._selected.pop(key, None)
        self._update_buttons()

    def set_checked(self, keys: list[str], value: bool = True) -> None:
        """Marca itens pelo ID do jogo (biblioteca principal) ou pela pasta da curation."""
        wanted = set(keys)
        for row, g in enumerate(self.results):
            if item_key(g) in wanted or (isinstance(g, Curation) and g.folder in wanted):
                item = self.table.item(row, COL_CHECK)
                if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                    item.setCheckState(Qt.CheckState.Checked if value else Qt.CheckState.Unchecked)

    def selected_games(self) -> list[FPGame]:
        return [g for g in self._selected.values() if isinstance(g, FPGame) and g.id not in self.in_library]

    def selected_curations(self) -> list[Curation]:
        return [c for c in self._selected.values()
                if isinstance(c, Curation) and c.folder not in self.curations_in_library]

    def current_item(self) -> FPGame | Curation | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if rows and 0 <= rows[0].row() < len(self.results):
            return self.results[rows[0].row()]
        return None

    def current_game(self) -> FPGame | None:
        item = self.current_item()
        return item if isinstance(item, FPGame) else None

    def _update_buttons(self) -> None:
        n = len(self.selected_games()) + len(self.selected_curations())
        self.add_btn.setText(f"Adicionar {jogos(n)}" if n else "Adicionar")
        self.add_btn.setEnabled(n > 0)
        self.count_label.setText(f"{jogos(n)} marcado{'s' if n != 1 else ''}" if n else "")
        self.show_btn.setEnabled(self.current_item() is not None)

    # ----------------------------------------------------------------- ações
    def show_in_flashpoint(self) -> None:
        item = self.current_item()
        if item is None:
            return
        if isinstance(item, Curation):
            from nexus_play.ui.desktop import open_path

            if not open_path(item.path):
                confirm.error(self, "Não foi possível abrir a pasta da curation.", str(item.path))
            return
        try:
            self.service.open_launcher(item.id)
        except FlashpointError as exc:
            confirm.error(self, "Não foi possível abrir o Flashpoint.", str(exc))

    def add_selected(self) -> bool:
        games, curations = self.selected_games(), self.selected_curations()
        total = len(games) + len(curations)
        if not total:
            return False
        dialog = QProgressDialog("Adicionando jogos…", "Parar", 0, total, self)
        dialog.setWindowTitle("Adicionar jogos do Flashpoint")
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(400)
        offset = 0

        def progress(i: int, title: str) -> bool:
            dialog.setValue(offset + i)
            dialog.setLabelText(f"Adicionando “{title}”…")
            QApplication.processEvents()
            return not dialog.wasCanceled()

        report = FlashpointAddReport()
        if games:
            part = self.service.add_games(games, progress)
            report.added += part.added
            report.skipped += part.skipped
            report.errors += part.errors
        offset = len(games)
        if curations and not dialog.wasCanceled():
            part = self.service.add_curations(curations, progress)
            report.added += part.added
            report.skipped += part.skipped
            report.errors += part.errors
        self.report = report
        dialog.setValue(total)
        dialog.close()
        if report.errors:
            confirm.error(self, f"{jogos(len(report.errors))} não puderam ser adicionados.",
                          "\n".join(report.errors[:10]))
        self.accept()
        return True

    def reject(self) -> None:
        self._current_seq = -1
        super().reject()
