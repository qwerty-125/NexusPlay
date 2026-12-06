"""Assistente "Importar jogos": escolher a origem, procurar e revisar.

Nada entra na biblioteca sem passar pela revisão, onde o usuário marca o
que importar, corrige nomes e escolhe o programa principal de cada jogo.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView,
    QApplication, QLabel, QProgressBar, QProgressDialog, QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from nexus_play.core.importer import (
    STATUS_IGNORED, STATUS_IN_LIBRARY, ImportCandidate, candidates_from_store,
)
from nexus_play.integrations.stores import StoreScan, epic, gog, steam
from nexus_play.ui import icons
from nexus_play.ui.dialogs import confirm
from nexus_play.ui.screen_fit import fit_to_screen, scroll_body
from nexus_play.ui.theme import current_palette, rgba
from nexus_play.ui.widgets.common import Card, button, label
from nexus_play.ui.widgets.tasks import BackgroundTask

log = logging.getLogger("nexus.ui.import")

STORE_MODULES = {"steam": steam, "epic": epic, "gog": gog}
FILES_FILTER = ("Jogos (*.exe *.lnk *.url *.bat *.cmd *.html *.htm *.swf);;Todos os arquivos (*.*)")

COL_CHECK, COL_NAME, COL_TARGET, COL_ORIGIN, COL_STATUS = range(5)


def scan_stores(stores: list[str] | None = None) -> list[StoreScan]:
    results = []
    for key in stores or list(STORE_MODULES):
        try:
            results.append(STORE_MODULES[key].scan())
        except Exception as exc:  # noqa: BLE001 - uma loja com problema não impede as outras
            log.exception("Falha ao ler a loja %s", key)
            scan = StoreScan(key, key)
            scan.message = f"Não foi possível ler: {exc}"
            results.append(scan)
    return results


def jogos(n: int) -> str:
    return "1 jogo" if n == 1 else f"{n} jogos"


class SourceRow(QFrame):
    """Linha de origem: ícone, título, descrição e botão de ação."""

    def __init__(self, icon_name: str, title: str, text: str, action: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 10, 0, 10)
        layout.setSpacing(14)
        p = current_palette()
        badge = QLabel()
        badge.setPixmap(icons.pixmap(icon_name, p.accent, 20))
        badge.setFixedSize(40, 40)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(f"background: {rgba(p.accent, 0.12)}; border-radius: 10px;")
        layout.addWidget(badge)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.title_label = label(title)
        self.title_label.setStyleSheet("font-weight: 600;")
        texts.addWidget(self.title_label)
        self.text_label = label(text, "muted", wrap=True)
        texts.addWidget(self.text_label)
        layout.addLayout(texts, 1)
        self.button = button(action)
        layout.addWidget(self.button, 0, Qt.AlignmentFlag.AlignVCenter)


class ImportDialog(QDialog):
    def __init__(self, context, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self.importer = context.importer
        self.candidates: list[ImportCandidate] = []
        self.report = None
        self.flashpoint_added = 0
        self.store_results: dict[str, StoreScan] = {}
        self._task: BackgroundTask | None = None
        self._filling = False

        self.setWindowTitle("Importar jogos")
        self.setModal(True)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.pages = QStackedWidget()
        root.addWidget(self.pages)
        self._build_sources()
        self._build_progress()
        self._build_review()
        self.pages.setCurrentWidget(self.sources_page)
        # Limitada à tela: em notebooks e telas pequenas o conteúdo rola e os botões continuam à vista.
        fit_to_screen(self, 1000, 680, 640, 420)
        self.refresh_stores()

    # ------------------------------------------------------------- páginas
    def _page(self, title: str, subtitle: str) -> tuple[QWidget, QVBoxLayout, QHBoxLayout]:
        """Página com conteúdo rolável e rodapé fixo (os botões nunca saem da janela)."""
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(32, 26, 32, 22)
        outer.setSpacing(14)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        layout.addWidget(label(title, "page-title"))
        sub = label(subtitle, "page-subtitle", wrap=True)
        layout.addWidget(sub)
        page.scroll = scroll_body(content)
        outer.addWidget(page.scroll, 1)
        footer = QHBoxLayout()
        outer.addLayout(footer)
        self.pages.addWidget(page)
        return page, layout, footer

    def _build_sources(self) -> None:
        self.sources_page, layout, footer = self._page(
            "Importar jogos",
            "Escolha onde procurar. Você revisa tudo antes de qualquer jogo entrar na biblioteca.",
        )
        local = Card()
        local.body.setSpacing(0)
        local.body.addWidget(label("No computador", "section-title"))
        self.folder_row = SourceRow(
            "folder", "Procurar em uma pasta",
            "Uma pasta com vários jogos (um por subpasta) ou a pasta de um único jogo.", "Escolher pasta…")
        self.folder_row.button.clicked.connect(self.choose_folder)
        local.body.addWidget(self.folder_row)
        self.files_row = SourceRow(
            "plus", "Escolher arquivos",
            "Programas, atalhos e jogos web (.html, .swf). Dá para escolher vários de uma vez.",
            "Escolher arquivos…")
        self.files_row.button.clicked.connect(self.choose_files)
        local.body.addWidget(self.files_row)
        self.watched_row = SourceRow("refresh", "Pastas monitoradas", "", "Procurar novos jogos")
        self.watched_row.button.clicked.connect(self.scan_watched)
        local.body.addWidget(self.watched_row)
        layout.addWidget(local)

        stores = Card()
        stores.body.setSpacing(0)
        head = QHBoxLayout()
        head.addWidget(label("Lojas e Flashpoint", "section-title"))
        head.addSpacing(16)
        note = label("Lê apenas os arquivos já existentes neste computador. Nada é alterado neles.", "faint",
                     wrap=True)
        note.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        head.addWidget(note, 1)
        stores.body.addLayout(head)
        self.store_rows: dict[str, SourceRow] = {}
        for key, name in (("steam", "Steam"), ("epic", "Epic Games"), ("gog", "GOG")):
            row = SourceRow("store", name, "Verificando…", "Ver jogos")
            row.button.setEnabled(False)
            row.button.clicked.connect(lambda _=False, k=key: self.show_store(k))
            stores.body.addWidget(row)
            self.store_rows[key] = row
        install = self.context.flashpoint.install()
        self.flashpoint_row = SourceRow(
            "layers", "Flashpoint",
            f"{install.version} encontrado. Busque no catálogo ou nas curations (aba Curar) e escolha o que adicionar." if install
            else "Não encontrado. Configure em Plataformas → Flashpoint.",
            "Buscar jogos…")
        self.flashpoint_row.button.setEnabled(install is not None)
        self.flashpoint_row.button.clicked.connect(self.open_flashpoint)
        stores.body.addWidget(self.flashpoint_row)
        layout.addWidget(stores)
        layout.addStretch(1)
        footer.addStretch(1)
        close = button("Fechar")
        close.clicked.connect(self.reject)
        footer.addWidget(close)
        self._update_watched_row()

    def _build_progress(self) -> None:
        self.progress_page, layout, footer = self._page(
            "Procurando jogos…", "Isso pode levar alguns segundos em pastas grandes.")
        layout.addSpacing(20)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        layout.addWidget(self.progress_bar)
        self.progress_label = label("", "muted", wrap=True)
        layout.addWidget(self.progress_label)
        layout.addStretch(1)
        footer.addStretch(1)
        self.cancel_scan_btn = button("Cancelar")
        self.cancel_scan_btn.clicked.connect(self.cancel_scan)
        footer.addWidget(self.cancel_scan_btn)

    def _build_review(self) -> None:
        self.review_page, layout, footer = self._page("Revisar jogos encontrados", "")
        self.review_subtitle = layout.itemAt(1).widget()
        tools_box = QVBoxLayout()
        tools_box.setSpacing(6)
        tools = QHBoxLayout()
        tools.setSpacing(8)
        tools_box.addLayout(tools)
        # Em janelas estreitas a caixa "Mostrar…" desce para uma segunda linha.
        self._tools_row, self._tools_row2 = tools, QHBoxLayout()
        tools_box.addLayout(self._tools_row2)
        self.select_all_btn = button("Marcar todos", variant="ghost", icon="check")
        self.select_all_btn.clicked.connect(lambda: self.set_all_selected(True))
        self.select_none_btn = button("Desmarcar todos", variant="ghost", icon="close")
        self.select_none_btn.clicked.connect(lambda: self.set_all_selected(False))
        self.ignore_btn = button("Ignorar marcados", variant="ghost", icon="eye-off",
                                 tooltip="Os itens ignorados não aparecem nas próximas procuras.")
        self.ignore_btn.clicked.connect(self.ignore_selected)
        for b in (self.select_all_btn, self.select_none_btn, self.ignore_btn):
            tools.addWidget(b)
        tools.addStretch(1)
        self.show_all_check = QCheckBox("Mostrar os que já estão na biblioteca ou foram ignorados")
        self.show_all_check.toggled.connect(self._apply_visibility)
        tools.addWidget(self.show_all_check)
        layout.addLayout(tools_box)

        self.table = QTableWidget(0, 5)
        self.table.setObjectName("GameTable")
        self.table.setHorizontalHeaderLabels(["", "Nome", "Programa ou link", "Origem", "Situação"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                   | QAbstractItemView.EditTrigger.EditKeyPressed
                                   | QAbstractItemView.EditTrigger.SelectedClicked)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(COL_CHECK, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(COL_CHECK, 40)
        header.setSectionResizeMode(COL_NAME, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COL_TARGET, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(COL_TARGET, 250)
        header.setSectionResizeMode(COL_ORIGIN, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(COL_ORIGIN, 200)
        self.table.setColumnWidth(COL_STATUS, 190)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.setMinimumHeight(170)
        header.setMinimumSectionSize(60)
        layout.addWidget(self.table, 1)
        hint = label("Clique duas vezes no nome para corrigi-lo. Quando a pasta tem mais de um programa, "
                     "escolha o principal na coluna “Programa ou link”.", "faint", wrap=True)
        layout.addWidget(hint)
        self.errors_label = label("", "faint", wrap=True)
        self.errors_label.setStyleSheet(f"color: {current_palette().warning};")
        self.errors_label.hide()
        layout.addWidget(self.errors_label)

        self.back_btn = button("Voltar", icon="chevron-left")
        self.back_btn.clicked.connect(lambda: self.pages.setCurrentWidget(self.sources_page))
        footer.addWidget(self.back_btn)
        footer.addStretch(1)
        cancel = button("Cancelar")
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        self.import_btn = button("Importar", variant="primary", icon="download")
        self.import_btn.clicked.connect(self.import_selected)
        footer.addWidget(self.import_btn)

    def resizeEvent(self, event) -> None:  # noqa: N802 - API do Qt
        super().resizeEvent(event)
        self._arrange_review_tools()

    def _arrange_review_tools(self) -> None:
        """Põe "Mostrar os que já estão…" ao lado dos botões ou, se faltar largura, embaixo deles."""
        if not hasattr(self, "_tools_row"):
            return
        needed = sum(b.sizeHint().width() for b in (self.select_all_btn, self.select_none_btn, self.ignore_btn))
        needed += self.show_all_check.sizeHint().width() + 8 * 4 + 24
        # Largura útil da página (margens de 32 px e a barra de rolagem), mesmo com a página ainda oculta.
        available = self.width() - 64 - 16
        target = self._tools_row if available >= needed else self._tools_row2
        if target.indexOf(self.show_all_check) < 0:
            target.addWidget(self.show_all_check)
        # Colunas proporcionais à largura: em janelas estreitas o nome do jogo continua legível.
        width = available
        for column, default, share, minimum in ((COL_TARGET, 250, 0.24, 130), (COL_ORIGIN, 200, 0.2, 110),
                                                (COL_STATUS, 190, 0.15, 90)):
            self.table.setColumnWidth(column, max(minimum, min(default, int(width * share))))

    # ---------------------------------------------------------------- origens
    def _update_watched_row(self) -> None:
        folders = self.importer.folders.list_watched()
        if folders:
            names = ", ".join(Path(f.path).name or f.path for f in folders[:3])
            more = f" e mais {len(folders) - 3}" if len(folders) > 3 else ""
            self.watched_row.text_label.setText(f"{len(folders)} pasta(s): {names}{more}. Atalho: F5.")
            self.watched_row.button.setEnabled(True)
        else:
            self.watched_row.text_label.setText(
                "Nenhuma pasta cadastrada. Adicione as pastas onde ficam seus jogos em Configurações → "
                "Biblioteca e importação.")
            self.watched_row.button.setEnabled(False)

    def refresh_stores(self) -> None:
        task = BackgroundTask(lambda cancel, progress: scan_stores(), self)
        task.finished.connect(self._on_stores_scanned)
        self._store_task = task.start()

    def _on_stores_scanned(self, results) -> None:
        if isinstance(results, BaseException):
            for row in self.store_rows.values():
                row.text_label.setText(f"Não foi possível verificar: {results}")
            return
        for scan in results:
            self.store_results[scan.store] = scan
            row = self.store_rows.get(scan.store)
            if row is None:
                continue
            row.text_label.setText(scan.message)
            row.button.setEnabled(scan.found and bool(scan.games))

    def show_store(self, key: str) -> None:
        scan = self.store_results.get(key)
        if scan is None:
            return
        errors = list(scan.errors)
        self.show_review(candidates_from_store(scan), errors, f"{scan.name}: ")

    def open_flashpoint(self) -> None:
        from nexus_play.ui.dialogs.flashpoint_dialog import FlashpointDialog

        dialog = FlashpointDialog(self.context, self)
        dialog.exec()
        if dialog.report and dialog.report.added:
            self.flashpoint_added += len(dialog.report.added)
            self.accept()

    def choose_folder(self) -> None:
        start = str(Path.home())
        path = QFileDialog.getExistingDirectory(self, "Escolher pasta de jogos", start)
        if path:
            self.scan_paths([path])

    def choose_files(self) -> None:
        from nexus_play.core.emulators import extensions_of

        exts = sorted({e for p in self.context.library.list_players() for e in extensions_of(p)})
        flt = FILES_FILTER
        if exts:   # jogos de emuladores configurados entram na lista de tipos aceitos
            flt = ("Jogos (*.exe *.lnk *.url *.bat *.cmd *.html *.htm *.swf " + " ".join("*" + e for e in exts)
                   + ");;Todos os arquivos (*.*)")
        paths, _ = QFileDialog.getOpenFileNames(self, "Escolher jogos", str(Path.home()), flt)
        if paths:
            self.scan_paths(paths)

    # ---------------------------------------------------------------- procurar
    def _start_scan(self, fn, title: str) -> None:
        self.pages.setCurrentWidget(self.progress_page)
        self.progress_label.setText(title)
        self.cancel_scan_btn.setEnabled(True)
        self._task = BackgroundTask(fn, self)
        self._task.progress.connect(
            lambda n, text: self.progress_label.setText(f"{n} pastas verificadas…\n{text}"))
        self._task.finished.connect(self._on_scan_finished)
        self._task.start()

    def scan_paths(self, paths: list[str]) -> None:
        importer = self.importer
        self._start_scan(lambda cancel, progress: importer.scan_paths(paths, cancel=cancel, progress=progress),
                         "Procurando em " + ", ".join(paths[:2]) + ("…" if len(paths) > 2 else ""))

    def scan_roms(self, platform, folder: str) -> None:
        """Jogos de um emulador/player (arquivos com as extensões dele)."""
        importer = self.importer
        self._start_scan(
            lambda cancel, progress: importer.scan_roms(platform, folder, cancel=cancel, progress=progress),
            f"Procurando jogos de {platform.name} em {folder}")

    def scan_watched(self, include_stores: bool = True) -> None:
        importer = self.importer

        def work(cancel, progress):
            candidates, errors = importer.scan_watched(cancel=cancel, progress=progress)
            if include_stores and not cancel.is_set():
                for scan in scan_stores():
                    if scan.found:
                        candidates.extend(candidates_from_store(scan))
                        errors.extend(scan.errors)
            return candidates, errors

        self._start_scan(work, "Procurando jogos novos nas pastas monitoradas e nas lojas…")

    def cancel_scan(self) -> None:
        if self._task is not None:
            self._task.cancel()
            self.cancel_scan_btn.setEnabled(False)
            self.progress_label.setText("Cancelando…")

    def _on_scan_finished(self, result) -> None:
        task, self._task = self._task, None
        if isinstance(result, BaseException):
            self.pages.setCurrentWidget(self.sources_page)
            confirm.error(self, "Não foi possível concluir a procura.", str(result))
            return
        candidates, errors = result
        if task is not None and task.cancel_event.is_set():
            errors = ["A procura foi cancelada; a lista pode estar incompleta.", *errors]
        self.show_review(candidates, errors)

    # ----------------------------------------------------------------- revisão
    def show_review(self, candidates: list[ImportCandidate], errors: list[str] | None = None,
                    prefix: str = "") -> None:
        self.candidates = self.importer.classify(candidates)
        self._fill_table()
        new = sum(1 for c in self.candidates if c.is_new)
        known = sum(1 for c in self.candidates if c.status == STATUS_IN_LIBRARY)
        ignored = sum(1 for c in self.candidates if c.status == STATUS_IGNORED)
        if not self.candidates:
            text = "Nenhum jogo encontrado."
        else:
            parts = [f"{jogos(new)} novo{'s' if new != 1 else ''}"]
            if known:
                parts.append(f"{known} já na biblioteca")
            if ignored:
                parts.append(f"{ignored} ignorado{'s' if ignored != 1 else ''} antes")
            text = " · ".join(parts)
        self.review_subtitle.setText(prefix + text)
        self.show_all_check.setChecked(new == 0 and bool(self.candidates))
        self._apply_visibility()
        errors = errors or []
        self.errors_label.setVisible(bool(errors))
        if errors:
            shown = "\n".join(errors[:4]) + (f"\n… e mais {len(errors) - 4}" if len(errors) > 4 else "")
            self.errors_label.setText("Avisos:\n" + shown)
        self._update_import_button()
        self.pages.setCurrentWidget(self.review_page)
        self._arrange_review_tools()

    def _fill_table(self) -> None:
        self._filling = True
        p = current_palette()
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.candidates))
        for row, cand in enumerate(self.candidates):
            check = QTableWidgetItem()
            flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
            if cand.is_new:
                flags |= Qt.ItemFlag.ItemIsUserCheckable
            check.setFlags(flags)
            check.setCheckState(Qt.CheckState.Checked if cand.selected else Qt.CheckState.Unchecked)
            self.table.setItem(row, COL_CHECK, check)

            name = QTableWidgetItem(cand.title)
            name.setToolTip(cand.title)
            if not cand.is_new:
                name.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.table.setItem(row, COL_NAME, name)

            if cand.alternatives and cand.is_new:
                combo = QComboBox()
                for target in cand.all_targets():
                    combo.addItem(Path(target).name, target)
                    combo.setItemData(combo.count() - 1, target, Qt.ItemDataRole.ToolTipRole)
                combo.setToolTip(cand.launch_target)
                combo.currentIndexChanged.connect(lambda _i, r=row, c=combo: self._choose_target(r, c))
                self.table.setCellWidget(row, COL_TARGET, combo)
            else:
                shown = Path(cand.launch_target).name if cand.launch_type in ("executable", "file", "emulator") \
                    else cand.launch_target
                target_item = QTableWidgetItem(shown)
                target_item.setToolTip(cand.launch_target)
                target_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(row, COL_TARGET, target_item)

            origin = QTableWidgetItem(cand.origin)
            origin.setToolTip(cand.origin)
            origin.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            origin.setForeground(Qt.GlobalColor.gray)
            self.table.setItem(row, COL_ORIGIN, origin)

            if cand.status == STATUS_IN_LIBRARY:
                status_text = f"Já na biblioteca ({cand.existing_title})" if cand.existing_title else "Já na biblioteca"
                color = p.text_muted
            elif cand.status == STATUS_IGNORED:
                status_text, color = "Ignorado antes", p.text_faint
            else:
                status_text, color = "Novo", p.success
            status = QTableWidgetItem(status_text)
            status.setToolTip(status_text)
            status.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            status.setForeground(QColor(color))
            self.table.setItem(row, COL_STATUS, status)
        self._filling = False

    def _apply_visibility(self) -> None:
        show_all = self.show_all_check.isChecked()
        for row, cand in enumerate(self.candidates):
            self.table.setRowHidden(row, not (cand.is_new or show_all))

    def _choose_target(self, row: int, combo: QComboBox) -> None:
        cand = self.candidates[row]
        targets = cand.all_targets()
        chosen = combo.currentData()
        cand.launch_target = chosen
        cand.alternatives = [t for t in targets if t != chosen]
        combo.setToolTip(chosen)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._filling:
            return
        cand = self.candidates[item.row()]
        if item.column() == COL_CHECK:
            cand.selected = item.checkState() == Qt.CheckState.Checked and cand.is_new
        elif item.column() == COL_NAME:
            text = " ".join(item.text().split())
            if text:
                cand.title = text
            else:
                self._filling = True
                item.setText(cand.title)
                self._filling = False
        self._update_import_button()

    def selected_candidates(self) -> list[ImportCandidate]:
        return [c for c in self.candidates if c.selected and c.is_new]

    def set_all_selected(self, value: bool) -> None:
        self._filling = True
        for row, cand in enumerate(self.candidates):
            if cand.is_new and not self.table.isRowHidden(row):
                cand.selected = value
                self.table.item(row, COL_CHECK).setCheckState(
                    Qt.CheckState.Checked if value else Qt.CheckState.Unchecked)
        self._filling = False
        self._update_import_button()

    def _update_import_button(self) -> None:
        n = len(self.selected_candidates())
        self.import_btn.setText(f"Importar {jogos(n)}" if n else "Importar")
        self.import_btn.setEnabled(n > 0)
        self.ignore_btn.setEnabled(n > 0)

    def ignore_selected(self) -> None:
        chosen = self.selected_candidates()
        if not chosen:
            return
        if not confirm.ask(
            self, f"Ignorar {jogos(len(chosen))}?",
            "Eles não aparecerão nas próximas procuras. Você pode desfazer isso em Configurações → "
            "Biblioteca e importação → Itens ignorados.",
            confirm_text="Ignorar",
        ):
            return
        self.importer.ignore(chosen)
        self.show_review(self.candidates, [])

    # ---------------------------------------------------------------- importar
    def import_selected(self) -> bool:
        chosen = self.selected_candidates()
        if not chosen:
            return False
        dialog = QProgressDialog("Importando jogos…", "Parar", 0, len(chosen), self)
        dialog.setWindowTitle("Importar jogos")
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(400)

        def progress(i: int, title: str) -> bool:
            dialog.setValue(i)
            dialog.setLabelText(f"Importando “{title}”…")
            QApplication.processEvents()
            return not dialog.wasCanceled()

        self.report = self.importer.import_candidates(chosen, progress)
        dialog.setValue(len(chosen))
        dialog.close()
        if self.report.errors:
            confirm.error(
                self, f"{jogos(len(self.report.errors))} não puderam ser importados.",
                "\n".join(self.report.errors[:10]),
            )
        self.accept()
        return True

    def reject(self) -> None:
        if self._task is not None:
            self._task.cancel()
        super().reject()
