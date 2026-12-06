"""Página Minecraft: Minecraft Launcher (Java e Bedrock), CurseForge e Modrinth.

As instalações e instâncias encontradas ficam só nesta página (não aparecem na
biblioteca principal), agrupadas por plataforma, com versão e loader, e usam os
mesmos recursos dos jogos: favoritos, categorias, fixação e tempo de jogo. A leitura
das plataformas roda em segundo plano (a interface não trava) e o último
resultado fica guardado no banco, mostrado enquanto a nova leitura acontece.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QProcess, QSize, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QStackedWidget, QVBoxLayout,
    QWidget,
)

from nexus_play.core.launcher import LaunchError
from nexus_play.core.minecraft import PRESELECT_SETTING, InstanceRecord, open_platform
from nexus_play.core.models import Game
from nexus_play.integrations import minecraft as mc
from nexus_play.ui import icons, minecraft_icons
from nexus_play.ui.dialogs import confirm
from nexus_play.ui.pages.base import Page
from nexus_play.ui.theme import current_palette
from nexus_play.ui.widgets.common import Card, EmptyState, button, label
from nexus_play.ui.widgets.cover_cache import CoverCache
from nexus_play.ui.widgets.game_views import GameGridView, GameTableModel, pin_color
from nexus_play.ui.widgets.tasks import BackgroundTask

log = logging.getLogger("nexus.ui.minecraft")

TAB_LAUNCHER, TAB_CURSEFORGE, TAB_MODRINTH = "launcher", "curseforge", "modrinth"
TABS = (
    (TAB_LAUNCHER, "Minecraft Launcher", "minecraft"),
    (TAB_CURSEFORGE, "CurseForge", "curseforge"),
    (TAB_MODRINTH, "Modrinth", "modrinth"),
)
TAB_SOURCES = {
    TAB_LAUNCHER: (mc.JAVA, mc.BEDROCK),
    TAB_CURSEFORGE: (mc.CURSEFORGE,),
    TAB_MODRINTH: (mc.MODRINTH,),
}
ICON_OF_SOURCE = {mc.JAVA: "minecraft", mc.BEDROCK: "bedrock", mc.CURSEFORGE: "curseforge",
                  mc.MODRINTH: "modrinth"}
PROGRAM_NAMES = {mc.JAVA: "Minecraft Launcher", mc.CURSEFORGE: "CurseForge", mc.MODRINTH: "Modrinth App"}
UNAVAILABLE_TEXT = "Indisponível"
PRESELECT_EXPLANATION = (
    "O Minecraft Launcher não permite que outros programas escolham a instalação a ser aberta. "
    "Para que a instalação escolhida aqui já apareça selecionada ao lado do botão Jogar, o Nexus Play "
    "pode marcá-la como a “última usada” no arquivo de instalações do launcher "
    "(launcher_profiles.json) antes de abri-lo.\n\n"
    "• Só a data de último uso da instalação é alterada; nada mais é tocado.\n"
    "• Uma cópia de segurança do arquivo é guardada antes de cada alteração.\n"
    "• Com o launcher já aberto, nada é alterado.\n"
    "• Contas, senhas e logins nunca são lidos nem alterados.\n\n"
    "Sem isso, o launcher abre normalmente e você escolhe a instalação na lista dele."
)


def ask_java_preselect(parent: QWidget, settings) -> bool:
    """Pergunta (uma vez) se a instalação pode ser pré-selecionada. Guarda a resposta."""
    answer = confirm.ask(parent, "Pré-selecionar a instalação no Minecraft Launcher?", PRESELECT_EXPLANATION,
                         confirm_text="Permitir", cancel_text="Agora não")
    settings.set(PRESELECT_SETTING, bool(answer))
    return bool(answer)


def plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _brand_label(name: str, size: int, parent: QWidget | None = None) -> QLabel:
    lbl = QLabel(parent)
    lbl.setFixedSize(size, size)
    lbl.setPixmap(minecraft_icons.pixmap(name, size))
    lbl.setProperty("brand_icon", name)
    return lbl


# ============================================================ painel de instâncias
class InstancesPanel(QWidget):
    """Grade de jogos de uma origem (Java, CurseForge ou Modrinth) com os
    estados da plataforma e uma barra para jogar a instância selecionada."""

    def __init__(self, page: "MinecraftPage", source: str) -> None:
        super().__init__(page)
        self.page = page
        self.source = source
        self.service = page.context.minecraft
        self._records: dict[str, InstanceRecord] = {}
        self._loading = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        # ---- informações da plataforma
        info = QHBoxLayout()
        info.setSpacing(10)
        self.info_label = label("", "muted", wrap=True)
        self.info_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info.addWidget(self.info_label, 1)
        self.open_btn = button(f"Abrir o {PROGRAM_NAMES[source]}", icon="external")
        self.open_btn.clicked.connect(self.open_program)
        info.addWidget(self.open_btn, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(info)
        self.extra_row = QHBoxLayout()   # opções próprias da plataforma (Java)
        self.extra_row.setSpacing(10)
        layout.addLayout(self.extra_row)

        # ---- instâncias removidas pelo usuário
        self.removed_bar = QFrame()
        self.removed_bar.setObjectName("Toolbar")
        rl = QHBoxLayout(self.removed_bar)
        rl.setContentsMargins(12, 6, 8, 6)
        self.removed_label = label("", "muted", wrap=True)
        rl.addWidget(self.removed_label, 1)
        self.add_back_btn = button("Adicionar de volta", icon="plus")
        self.add_back_btn.clicked.connect(self.add_back)
        rl.addWidget(self.add_back_btn)
        self.removed_bar.hide()
        layout.addWidget(self.removed_bar)

        # ---- conteúdo
        self.covers = CoverCache(page.context.assets, parent=self)
        self.model = GameTableModel(self.covers, self)
        self.grid = GameGridView(self.model, self.covers)
        self.grid.card_delegate.subtitle_fn = self._subtitle
        self.grid.card_delegate.status_texts = {"not_installed": UNAVAILABLE_TEXT, "missing": UNAVAILABLE_TEXT}
        self.grid.activated_game.connect(page.window_ref.show_game)
        self.grid.play_requested.connect(self.play)
        self.grid.context_requested.connect(self._show_context_menu)
        self.grid.pin_requested.connect(page.window_ref.toggle_pin)
        self.grid.selectionModel().selectionChanged.connect(lambda *_: self.update_action_bar())

        label_name = PROGRAM_NAMES[source]
        self.loading_state = EmptyState("refresh", "Procurando…",
                                        f"Lendo as instâncias do {label_name}. Isso leva só alguns segundos.")
        self.missing_state = EmptyState(
            "download", f"{label_name} não instalado",
            self._missing_text(), badge="Plataforma não instalada")
        self.empty_state = EmptyState("cube", "Nenhuma instância encontrada", self._empty_text())
        empty_open = button(f"Abrir o {label_name}", variant="primary", icon="external")
        empty_open.clicked.connect(self.open_program)
        self.empty_state.add_action(empty_open)
        self.error_state = EmptyState("alert", "Não foi possível ler a plataforma", "")
        retry = button("Tentar de novo", icon="refresh")
        retry.clicked.connect(lambda: self.page.refresh(force=True))
        self.error_state.add_action(retry)
        self.stack = QStackedWidget()
        for widget in (self.grid, self.loading_state, self.missing_state, self.empty_state, self.error_state):
            self.stack.addWidget(widget)
        layout.addWidget(self.stack, 1)

        # ---- barra de ação
        self.action_bar = QFrame()
        self.action_bar.setObjectName("Toolbar")
        al = QHBoxLayout(self.action_bar)
        al.setContentsMargins(12, 8, 10, 8)
        al.setSpacing(12)
        al.addWidget(_brand_label(ICON_OF_SOURCE[source], 32, self.action_bar))
        texts = QVBoxLayout()
        texts.setSpacing(0)
        self.sel_title = label("", "section-title")
        self.sel_detail = label("", "muted")
        texts.addWidget(self.sel_title)
        texts.addWidget(self.sel_detail)
        al.addLayout(texts, 1)
        self.details_btn = button("Detalhes", icon="info")
        self.details_btn.clicked.connect(self._show_selected_details)
        al.addWidget(self.details_btn)
        self.play_btn = button("Jogar", variant="primary", icon="play")
        self.play_btn.setMinimumWidth(120)
        self.play_btn.clicked.connect(self._play_selected)
        al.addWidget(self.play_btn)
        layout.addWidget(self.action_bar)
        self._last_error: tuple[int, str] | None = None

    # --------------------------------------------------------------- textos
    def _missing_text(self) -> str:
        if self.source == mc.JAVA:
            return ("O Minecraft Launcher oficial não foi encontrado. Instale-o pela Microsoft Store, pelo "
                    "app Xbox ou pelo site minecraft.net e clique em Atualizar.")
        if self.source == mc.CURSEFORGE:
            return "O app do CurseForge não foi encontrado. Instale-o pelo site curseforge.com e clique em Atualizar."
        return "O Modrinth App não foi encontrado. Instale-o pelo site modrinth.com/app e clique em Atualizar."

    def _empty_text(self) -> str:
        if self.source == mc.JAVA:
            return ("O Minecraft Launcher ainda não tem instalações. Abra-o, crie uma instalação "
                    "(ou jogue uma vez) e clique em Atualizar.")
        name = PROGRAM_NAMES[self.source]
        return f"Crie ou instale um modpack no {name} e clique em Atualizar."

    def _subtitle(self, game: Game) -> str:
        rec = self._records.get(game.external_id or "")
        if rec is None:
            return ""
        if not rec.available:
            return rec.problem or UNAVAILABLE_TEXT
        return rec.details

    # --------------------------------------------------------------- dados
    def set_loading(self, loading: bool) -> None:
        self._loading = loading
        self.refresh_view()

    def refresh_view(self) -> None:
        scan = self.service.last_scan(self.source)
        self._records = {r.external_id: r for r in self.service.records(self.source)}
        selected = self.grid.selected_ids()
        games = self.service.games(self.source)
        self.model.set_games(games)
        self.model.set_running(self.page.context.sessions.running_game_ids())
        if selected:
            self.grid.select_ids(selected)

        if scan is not None and scan.error and not games:
            self.error_state.findChildren(QLabel)[-1].setText(scan.error)
            self.stack.setCurrentWidget(self.error_state)
        elif games:
            self.stack.setCurrentWidget(self.grid)
        elif self._loading or scan is None:
            self.stack.setCurrentWidget(self.loading_state)
        elif not scan.installed:
            self.stack.setCurrentWidget(self.missing_state)
        else:
            self.stack.setCurrentWidget(self.empty_state)

        installed = scan is not None and scan.installed
        self.open_btn.setVisible(installed)
        self.info_label.setText(self._info_text(scan, games))
        removed = self.service.removed(self.source)
        self.removed_bar.setVisible(bool(removed))
        if removed:
            n = len(removed)
            self.removed_label.setText(
                f"{plural(n, 'instância removida', 'instâncias removidas')} do Nexus Play "
                f"{'não aparece' if n == 1 else 'não aparecem'} aqui.")
        self.action_bar.setVisible(bool(games))
        if games and not self.grid.selected_ids():
            self.grid.select_ids([games[0].id])
        self.update_action_bar()

    def _info_text(self, scan: mc.PlatformScan | None, games: list[Game]) -> str:
        if scan is None:
            return "Procurando…" if self._loading else ""
        parts = []
        if scan.error:
            parts.append(scan.error)
        elif scan.installed:
            name = PROGRAM_NAMES[self.source]
            parts.append(f"{name} {scan.version}" if scan.version else name)
            if scan.location:
                parts.append(scan.location)
        unavailable = sum(1 for g in games if g.install_status in ("not_installed", "missing"))
        if games:
            word = ("instalação", "instalações") if self.source == mc.JAVA else ("instância", "instâncias")
            text = plural(len(games), *word)
            if unavailable:
                text += f" ({unavailable} indisponíve{'l' if unavailable == 1 else 'is'})"
            parts.append(text)
        parts.extend(scan.notes)
        return "  ·  ".join(parts)

    # ---------------------------------------------------------- seleção/ação
    def selected_game(self) -> Game | None:
        ids = self.grid.selected_ids()
        if not ids:
            return None
        return self.model.game_at(self.model.row_of(ids[0]))

    def update_action_bar(self) -> None:
        game = self.selected_game()
        p = current_palette()
        self.details_btn.setEnabled(game is not None)
        if game is None:
            self.sel_title.setText("Selecione uma instância")
            self.sel_detail.setText("")
            self.play_btn.setEnabled(False)
            return
        rec = self._records.get(game.external_id or "")
        running = self.page.context.sessions.is_running(game.id)
        self.sel_title.setText(game.title)
        detail = [rec.details] if rec and rec.details else []
        color = p.text_muted
        if running:
            detail.append("Em execução")
            color = p.success
        elif rec is not None and not rec.available:
            detail.append(rec.problem or "Instância indisponível")
            color = p.warning
        elif self._last_error and self._last_error[0] == game.id:
            detail.append(f"Erro ao iniciar: {self._last_error[1]}")
            color = p.danger
        self.sel_detail.setText("  ·  ".join(detail) or PROGRAM_NAMES.get(self.source, ""))
        self.sel_detail.setStyleSheet(f"color: {color};")
        self.play_btn.setEnabled(not running and (rec is None or rec.available))
        self.play_btn.setText("Em execução" if running else "Jogar")

    def _play_selected(self) -> None:
        game = self.selected_game()
        if game is not None:
            self.play(game.id)

    def play(self, game_id: int) -> None:
        self.page.play(game_id, self)

    def note_launch_error(self, game_id: int, message: str | None) -> None:
        self._last_error = (game_id, message) if message else None
        self.update_action_bar()

    def _show_selected_details(self) -> None:
        game = self.selected_game()
        if game is not None:
            self.page.window_ref.show_game(game.id)

    def open_program(self) -> None:
        try:
            open_platform(self.source)
        except LaunchError as exc:
            self.page.toast(str(exc), "error")

    def add_back(self) -> None:
        count = self.service.add_back(self.source)
        if count:
            self.page.toast(f"{plural(count, 'instância voltou', 'instâncias voltaram')} para esta página.",
                            "success")

    # ----------------------------------------------------------- menu de contexto
    def _show_context_menu(self, global_pos) -> None:
        game = self.selected_game()
        if game is not None:
            self.page.build_context_menu(game, self).exec(global_pos)

    def apply_theme(self) -> None:
        for lbl in self.findChildren(QLabel):
            name = lbl.property("brand_icon")
            if name:
                lbl.setPixmap(minecraft_icons.pixmap(name, lbl.width()))
        self.update_action_bar()


# =================================================================== Bedrock
class BedrockPanel(QWidget):
    def __init__(self, page: "MinecraftPage") -> None:
        super().__init__(page)
        self.page = page
        self.service = page.context.minecraft
        self._loading = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        self.card = Card(padding=22)
        row = QHBoxLayout()
        row.setSpacing(18)
        row.addWidget(_brand_label("bedrock", 72, self.card), 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(4)
        texts.addWidget(label("Minecraft Bedrock Edition", "section-title"))
        self.version_label = label("", "muted")
        self.status_label = label("", "muted", wrap=True)
        texts.addWidget(self.version_label)
        texts.addWidget(self.status_label)
        texts.addSpacing(6)
        texts.addWidget(label("Aberto pela Microsoft Store (edição normal). O Minecraft Preview não é usado.",
                              "faint", wrap=True))
        row.addLayout(texts, 1)
        buttons = QVBoxLayout()
        buttons.setSpacing(8)
        self.play_btn = button("Jogar", variant="primary", icon="play")
        self.play_btn.setMinimumWidth(140)
        self.play_btn.clicked.connect(self._play)
        self.details_btn = button("Detalhes", icon="info")
        self.details_btn.clicked.connect(self._details)
        self.pin_btn = button("Fixar", icon="pin", tooltip="Fixar no topo")
        self.pin_btn.clicked.connect(self._toggle_pin)
        buttons.addWidget(self.play_btn)
        buttons.addWidget(self.details_btn)
        buttons.addWidget(self.pin_btn)
        buttons.addStretch(1)
        row.addLayout(buttons)
        self.card.body.addLayout(row)
        layout.addWidget(self.card)

        self.removed_bar = QFrame()
        self.removed_bar.setObjectName("Toolbar")
        rl = QHBoxLayout(self.removed_bar)
        rl.setContentsMargins(12, 6, 8, 6)
        rl.addWidget(label("O Minecraft Bedrock foi removido do Nexus Play.", "muted"), 1)
        add_back = button("Adicionar de volta", icon="plus")
        add_back.clicked.connect(self._add_back)
        rl.addWidget(add_back)
        self.removed_bar.hide()
        layout.addWidget(self.removed_bar)
        layout.addStretch(1)
        self._last_error: str | None = None

    def game(self) -> Game | None:
        games = self.service.games(mc.BEDROCK)
        return games[0] if games else None

    def set_loading(self, loading: bool) -> None:
        self._loading = loading
        self.refresh_view()

    def refresh_view(self) -> None:
        p = current_palette()
        scan = self.service.last_scan(mc.BEDROCK)
        game = self.game()
        running = game is not None and self.page.context.sessions.is_running(game.id)
        self.removed_bar.setVisible(bool(self.service.removed(mc.BEDROCK)))
        if scan is None:
            self.version_label.setText("Procurando…" if self._loading else "")
            status, color = ("Verificando a instalação…", p.text_muted)
        elif scan.error:
            status, color = (scan.error, p.danger)
        elif not scan.installed:
            self.version_label.setText("Plataforma não instalada")
            status, color = ("O Minecraft Bedrock Edition não está instalado neste computador. Instale-o pela "
                             "Microsoft Store ou pelo app Xbox e clique em Atualizar.", p.warning)
        else:
            self.version_label.setText(f"Versão {scan.version}" if scan.version else "Instalado")
            if running:
                status, color = ("Em execução", p.success)
            elif self._last_error:
                status, color = (f"Erro ao iniciar: {self._last_error}", p.danger)
            elif game is None:
                status, color = ("Encontrado, mas removido do Nexus Play.", p.text_muted)
            else:
                status, color = ("Encontrado e pronto para jogar.", p.text_muted)
        self.status_label.setText(status)
        self.status_label.setStyleSheet(f"color: {color};")
        available = bool(scan and scan.installed and not scan.error)
        self.play_btn.setEnabled(available and game is not None and not running)
        self.play_btn.setText("Em execução" if running else "Jogar")
        self.details_btn.setEnabled(game is not None)
        pinned = game is not None and game.is_pinned
        self.pin_btn.setEnabled(game is not None)
        self.pin_btn.setText("Desafixar" if pinned else "Fixar")
        self.pin_btn.setToolTip("Desafixar" if pinned else "Fixar no topo")
        # Fixado: o cartão ganha o mesmo contorno dos cartões de jogo.
        self.card.setStyleSheet(
            f"QFrame[card=\"true\"] {{ border: 2px solid {pin_color().name()}; }}" if pinned else "")

    def _toggle_pin(self) -> None:
        game = self.game()
        if game is not None:
            self.page.window_ref.toggle_pin(game.id)

    def _play(self) -> None:
        game = self.game()
        if game is not None:
            self.page.play(game.id, self)

    def note_launch_error(self, _game_id: int, message: str | None) -> None:
        self._last_error = message
        self.refresh_view()

    def _details(self) -> None:
        game = self.game()
        if game is not None:
            self.page.window_ref.show_game(game.id)

    def _add_back(self) -> None:
        if self.service.add_back(mc.BEDROCK):
            self.page.toast("O Minecraft Bedrock voltou para esta página.", "success")

    def apply_theme(self) -> None:
        for lbl in self.findChildren(QLabel):
            name = lbl.property("brand_icon")
            if name:
                lbl.setPixmap(minecraft_icons.pixmap(name, lbl.width()))
        self.refresh_view()


# ===================================================================== página
class MinecraftPage(Page):
    page_id = "minecraft"
    title = "Minecraft"
    subtitle = "Minecraft Launcher, CurseForge e Modrinth: suas instalações e instâncias, prontas para jogar."
    scrollable = False

    def build(self) -> None:
        self.service = self.context.minecraft
        self._tasks: dict[str, BackgroundTask] = {}
        self._scanned_at: dict[str, datetime] = {}
        self._current_tab = TAB_LAUNCHER
        self._edition = mc.JAVA

        self.refresh_btn = button("Atualizar", icon="refresh", tooltip="Procurar de novo nesta plataforma")
        self.refresh_btn.clicked.connect(lambda: self.refresh(force=True))
        self.header_layout.addWidget(self.refresh_btn, 0, Qt.AlignmentFlag.AlignBottom)

        # ---- abas
        toolbar = QFrame()
        toolbar.setObjectName("Toolbar")
        tl = QHBoxLayout(toolbar)
        tl.setContentsMargins(8, 6, 12, 6)
        tl.setSpacing(6)
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        self.tab_buttons: dict[str, QPushButton] = {}
        for tab_id, text, icon_name in TABS:
            btn = QPushButton(text)
            btn.setProperty("segmented", True)
            btn.setProperty("brand_icon", icon_name)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setIcon(minecraft_icons.icon(icon_name, 22))
            btn.setIconSize(QSize(22, 22))
            btn.clicked.connect(lambda _=False, t=tab_id: self.show_tab(t))
            self.tab_group.addButton(btn)
            self.tab_buttons[tab_id] = btn
            tl.addWidget(btn)
        tl.addStretch(1)
        self.status_label = label("", "count")
        tl.addWidget(self.status_label)
        self.body.addWidget(toolbar)

        # ---- conteúdo das abas
        self.tabs = QStackedWidget()
        self.java_panel = InstancesPanel(self, mc.JAVA)
        self.bedrock_panel = BedrockPanel(self)
        self.curseforge_panel = InstancesPanel(self, mc.CURSEFORGE)
        self.modrinth_panel = InstancesPanel(self, mc.MODRINTH)
        self.panels = {mc.JAVA: self.java_panel, mc.BEDROCK: self.bedrock_panel,
                       mc.CURSEFORGE: self.curseforge_panel, mc.MODRINTH: self.modrinth_panel}

        launcher = QWidget()
        ll = QVBoxLayout(launcher)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(12)
        editions = QHBoxLayout()
        editions.setSpacing(6)
        self.edition_group = QButtonGroup(self)
        self.edition_group.setExclusive(True)
        self.edition_buttons: dict[str, QPushButton] = {}
        for source, text, icon_name in ((mc.JAVA, "Java Edition", "minecraft"),
                                        (mc.BEDROCK, "Bedrock Edition", "bedrock")):
            btn = QPushButton(text)
            btn.setProperty("segmented", True)
            btn.setProperty("brand_icon", icon_name)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setIcon(minecraft_icons.icon(icon_name, 18))
            btn.setIconSize(QSize(18, 18))
            btn.clicked.connect(lambda _=False, s=source: self.show_edition(s))
            self.edition_group.addButton(btn)
            self.edition_buttons[source] = btn
            editions.addWidget(btn)
        editions.addStretch(1)
        ll.addLayout(editions)
        self.editions = QStackedWidget()
        self.editions.addWidget(self.java_panel)
        self.editions.addWidget(self.bedrock_panel)
        ll.addWidget(self.editions, 1)

        self.preselect_check = QCheckBox("Deixar a instalação escolhida já selecionada no launcher")
        self.preselect_check.setToolTip(PRESELECT_EXPLANATION)
        self.preselect_check.setChecked(bool(self.context.settings.get(PRESELECT_SETTING)))
        self.preselect_check.toggled.connect(self._on_preselect_toggled)
        self.java_panel.extra_row.addWidget(self.preselect_check)
        self.java_panel.extra_row.addStretch(1)

        self.tab_widgets = {TAB_LAUNCHER: launcher, TAB_CURSEFORGE: self.curseforge_panel,
                            TAB_MODRINTH: self.modrinth_panel}
        for widget in self.tab_widgets.values():
            self.tabs.addWidget(widget)
        self.body.addWidget(self.tabs, 1)

        # ---- sinais
        self.service.changed.connect(self._on_source_changed)
        self.context.library.games_changed.connect(self._refresh_all_views)
        sessions = self.context.sessions
        sessions.session_started.connect(self._sync_running)
        sessions.session_ended.connect(self._sync_running)

        self.edition_buttons[mc.JAVA].setChecked(True)
        self.tab_buttons[TAB_LAUNCHER].setChecked(True)
        self._refresh_all_views()

    # ------------------------------------------------------------------ abas
    def show_tab(self, tab_id: str) -> None:
        self._current_tab = tab_id
        self.tab_buttons[tab_id].setChecked(True)
        self.tabs.setCurrentWidget(self.tab_widgets[tab_id])
        self.refresh(force=False)
        self._update_status()

    def show_edition(self, source: str) -> None:
        self._edition = source
        self.edition_buttons[source].setChecked(True)
        self.editions.setCurrentWidget(self.panels[source])
        self._update_status()

    def on_shown(self) -> None:
        # Detecção inicial de cada aba ao ser aberta (depois disso, só com Atualizar).
        self.refresh(force=False)
        self._update_status()

    # -------------------------------------------------------------- leitura
    def refresh(self, force: bool = True) -> None:
        """Lê as plataformas da aba atual em segundo plano."""
        for source in TAB_SOURCES[self._current_tab]:
            if source in self._tasks:
                continue                       # já está lendo
            if not force and self.service.last_scan(source) is not None:
                continue
            task = BackgroundTask(lambda _cancel, _progress, s=source: self.service.scan(s), self)
            task.finished.connect(lambda result, s=source: self._on_scan_finished(s, result))
            self._tasks[source] = task
            self.panels[source].set_loading(True)
            task.start()
        self._update_status()

    def _on_scan_finished(self, source: str, result) -> None:
        self._tasks.pop(source, None)
        if isinstance(result, Exception):
            result = mc.PlatformScan(source, True, error=f"Falha ao ler {mc.SOURCE_LABELS[source]}: {result}")
        try:
            report = self.service.apply(result)
        except Exception as exc:  # noqa: BLE001 - mostrado na página
            log.exception("Falha ao aplicar a leitura de %s", source)
            self.toast(f"Não foi possível atualizar {mc.SOURCE_LABELS[source]}: {exc}", "error")
            report = None
        self._scanned_at[source] = datetime.now()
        self.panels[source].set_loading(False)
        if report is not None and report.added and self.isVisible():
            if source == mc.BEDROCK:
                added = "encontrado."
            elif source == mc.JAVA:
                added = f"{plural(report.added, 'nova instalação encontrada', 'novas instalações encontradas')}."
            else:
                added = f"{plural(report.added, 'nova instância encontrada', 'novas instâncias encontradas')}."
            self.toast(f"{mc.SOURCE_LABELS[source]}: {added}", "success")
        if report is not None and report.errors:
            self.toast(f"{mc.SOURCE_LABELS[source]}: {len(report.errors)} não sincronizada(s). "
                       f"{report.errors[0]}", "warning")
        self._update_status()

    def _update_status(self) -> None:
        sources = TAB_SOURCES[self._current_tab]
        if self._current_tab == TAB_LAUNCHER:
            sources = (self._edition,)
        if any(s in self._tasks for s in TAB_SOURCES[self._current_tab]):
            self.status_label.setText("Procurando…")
            self.refresh_btn.setEnabled(False)
            return
        self.refresh_btn.setEnabled(True)
        times = [self._scanned_at[s] for s in sources if s in self._scanned_at]
        self.status_label.setText(f"Atualizado às {min(times):%H:%M}" if times else "")

    # ------------------------------------------------------------ atualizações
    def _on_source_changed(self, source: str) -> None:
        panel = self.panels.get(source)
        if panel is not None:
            panel.refresh_view()

    def _refresh_all_views(self) -> None:
        for panel in self.panels.values():
            panel.refresh_view()

    def _sync_running(self, *_args) -> None:
        running = self.context.sessions.running_game_ids()
        for source, panel in self.panels.items():
            if isinstance(panel, InstancesPanel):
                panel.model.set_running(running)
                panel.update_action_bar()
            else:
                panel.refresh_view()

    def on_pin_color_changed(self) -> None:
        self.bedrock_panel.refresh_view()

    def on_theme_changed(self) -> None:
        for btn in (*self.tab_buttons.values(), *self.edition_buttons.values()):
            btn.setIcon(minecraft_icons.icon(btn.property("brand_icon"), btn.iconSize().width()))
        for panel in self.panels.values():
            panel.apply_theme()

    # --------------------------------------------------------------- jogar
    def play(self, game_id: int, panel) -> None:
        game = self.context.library.get(game_id)
        if game is None:
            return
        if game.install_status in ("not_installed", "missing"):
            rec = self.service.record_for_game(game)
            self.toast(f"“{game.title}” está indisponível: "
                       f"{(rec.problem if rec and rec.problem else 'não foi encontrada na plataforma')}. "
                       "Clique em Atualizar depois de corrigir.", "warning")
            return
        ok = self.window_ref.play_game(game_id)
        if not ok and not self.context.sessions.is_running(game_id):
            panel.note_launch_error(game_id, "veja a mensagem exibida")
        else:
            panel.note_launch_error(game_id, None)

    def _on_preselect_toggled(self, checked: bool) -> None:
        settings = self.context.settings
        if checked and settings.get(PRESELECT_SETTING) is not True:
            if not ask_java_preselect(self, settings):
                self.preselect_check.blockSignals(True)
                self.preselect_check.setChecked(False)
                self.preselect_check.blockSignals(False)
            return
        settings.set(PRESELECT_SETTING, bool(checked))

    def sync_preselect_check(self) -> None:
        self.preselect_check.blockSignals(True)
        self.preselect_check.setChecked(bool(self.context.settings.get(PRESELECT_SETTING)))
        self.preselect_check.blockSignals(False)

    # ----------------------------------------------------------- menu de contexto
    def build_context_menu(self, game: Game, panel: InstancesPanel) -> QMenu:
        p = current_palette()
        library = self.context.library
        menu = QMenu(self)
        running = self.context.sessions.is_running(game.id)
        play = menu.addAction(icons.icon("play", p.success, 16), "Em execução" if running else "Jogar")
        play.setShortcut("Return")
        play.setEnabled(not running and game.install_status not in ("not_installed", "missing"))
        font = play.font()
        font.setBold(True)
        play.setFont(font)
        play.triggered.connect(lambda: panel.play(game.id))
        details = menu.addAction(icons.icon("info", p.text, 16), "Ver detalhes")
        details.setShortcut("Space")
        details.triggered.connect(lambda: self.window_ref.show_game(game.id))
        menu.addSeparator()
        fav = menu.addAction(icons.icon("star", p.warning, 16),
                             "Remover dos favoritos" if game.is_favorite else "Adicionar aos favoritos")
        fav.triggered.connect(lambda: library.set_favorite([game.id], not game.is_favorite))
        pin = menu.addAction(icons.icon("pin", p.text, 16), "Desafixar" if game.is_pinned else "Fixar no topo")
        pin.triggered.connect(lambda: self.window_ref.toggle_pin(game.id))
        cat_menu = menu.addMenu(icons.icon("tag", p.text, 16), "Categorias")
        categories = library.list_categories()
        for cat in categories:
            action = QAction(icons.icon("tag", cat.color or p.accent, 14), cat.name, cat_menu)
            action.setCheckable(True)
            action.setChecked(cat.id in game.category_ids)
            action.triggered.connect(
                lambda checked, cid=cat.id: library.set_category_membership([game.id], cid, checked))
            cat_menu.addAction(action)
        if not categories:
            empty = cat_menu.addAction("Nenhuma categoria criada")
            empty.setEnabled(False)
        rec = self.service.record_for_game(game)
        folder = rec.path if rec and rec.path else game.install_dir
        if folder:
            menu.addSeparator()
            loc = menu.addAction(icons.icon("folder", p.text, 16), "Abrir pasta da instância")
            loc.triggered.connect(lambda: self._open_folder(folder))
        menu.addSeparator()
        remove = menu.addAction(icons.icon("trash", p.danger, 16), "Remover do Nexus Play…")
        remove.setShortcut(QKeySequence.StandardKey.Delete)
        remove.triggered.connect(lambda: self.remove_game(game))
        return menu

    def _open_folder(self, folder: str) -> None:
        if not Path(folder).is_dir():
            self.toast("A pasta da instância não foi encontrada.", "error")
            return
        if not QProcess.startDetached("explorer.exe", [str(Path(folder))]):
            self.toast("Não foi possível abrir o Explorador de Arquivos.", "error")

    def remove_game(self, game: Game) -> None:
        text = f"Remover “{game.title}” do Nexus Play?"
        informative = ("Nada é apagado no Minecraft, no CurseForge ou no Modrinth: mods, mundos e configurações "
                       "continuam como estão. O histórico e o tempo de jogo registrados no Nexus Play serão "
                       "perdidos. A instância não volta sozinha; use “Adicionar de volta” nesta página.")
        if not confirm.ask(self, text, informative, confirm_text="Remover", danger=True):
            return
        try:
            self.context.library.remove_games([game.id])
        except Exception as exc:  # noqa: BLE001
            log.exception("Falha ao remover jogo do Minecraft")
            self.toast(f"Não foi possível remover: {exc}", "error")
            return
        self.toast(f"“{game.title}” foi removido do Nexus Play.", "success")
        self._refresh_all_views()
