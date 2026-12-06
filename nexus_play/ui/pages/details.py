"""Página do jogo: arte, botão Jogar, estatísticas, informações e histórico."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QSizePolicy, QVBoxLayout, QWidget,
)

from nexus_play.core.models import INSTALL_STATUS_LABELS, LAUNCH_TYPE_SHORT, SESSION_REASON_LABELS, Game
from nexus_play.core.text import (
    format_clock, format_date, format_datetime, format_duration, format_relative, format_release,
)
from nexus_play.ui import icons
from nexus_play.ui.dialogs import confirm
from nexus_play.ui.dialogs.game_dialog import GameDialog
from nexus_play.ui.pages.base import Page
from nexus_play.ui.theme import current_palette, rgba
from nexus_play.ui.theming import set_themed_icon
from nexus_play.ui.widgets.common import Card, StatCard, button, clear_layout, label
from nexus_play.ui.widgets.hero import CoverWidget, HeroBackdrop, load_pixmap

log = logging.getLogger("nexus.ui.details")

HERO_HEIGHT = 400
COVER_WIDTH = 196


def _untracked_hint(game: Game) -> str:
    if game.monitor_process or game.install_dir or game.launch_type not in ("url", "protocol"):
        return ""
    if game.launch_type == "url":
        return ("O tempo de jogo de jogos no navegador não é medido automaticamente. "
                "Para medir, edite o jogo e informe o processo do navegador ou do jogo.")
    return ("Jogos abertos por link de loja só têm o tempo medido se você informar a pasta ou o "
            "processo do jogo (ex.: Jogo.exe) nas opções do jogo.")


class GameDetailsPage(Page):
    page_id = "details"
    title = ""

    def build(self) -> None:
        self.game: Game | None = None
        self.library = self.context.library
        self.sessions = self.context.sessions
        self.title_label.parentWidget().hide()   # o título fica na faixa de destaque
        self.body.setContentsMargins(0, 0, 0, 36)
        self.body.setSpacing(0)

        # ---- faixa de destaque
        self.hero = HeroBackdrop()
        self.hero.setMinimumHeight(HERO_HEIGHT)
        hero_layout = QVBoxLayout(self.hero)
        hero_layout.setContentsMargins(40, 22, 40, 26)
        hero_layout.setSpacing(0)
        top = QHBoxLayout()
        self.back_btn = button("Voltar", variant="ghost", icon="chevron-left", tooltip="Voltar (Esc)")
        self.back_btn.clicked.connect(self.window_ref.go_back)
        top.addWidget(self.back_btn)
        top.addStretch(1)
        hero_layout.addLayout(top)
        hero_layout.addStretch(1)

        row = QHBoxLayout()
        row.setSpacing(30)
        self.cover = CoverWidget(COVER_WIDTH)
        row.addWidget(self.cover, 0, Qt.AlignmentFlag.AlignBottom)
        info = QVBoxLayout()
        info.setSpacing(8)
        info.addStretch(1)
        self.platform_label = label("", "eyebrow")
        info.addWidget(self.platform_label)
        self.name_label = label("", "hero-title", wrap=True)
        self.name_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info.addWidget(self.name_label)
        self.meta_label = label("", "hero-meta", wrap=True)
        info.addWidget(self.meta_label)
        info.addSpacing(12)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.play_btn = button("Jogar", variant="primary", icon="play", tooltip="Jogar (Enter)")
        self.play_btn.setProperty("size", "hero")
        self.play_btn.setIconSize(QSize(18, 18))
        self.play_btn.setMinimumWidth(180)
        self.play_btn.clicked.connect(self.play)
        actions.addWidget(self.play_btn)
        self.favorite_btn = button("", icon="star", tooltip="Adicionar aos favoritos")
        self.favorite_btn.setProperty("size", "hero")
        self.favorite_btn.setCheckable(True)
        self.favorite_btn.clicked.connect(self.toggle_favorite)
        actions.addWidget(self.favorite_btn)
        self.edit_btn = button("Editar", icon="edit", tooltip="Editar informações (F2)")
        self.edit_btn.setProperty("size", "hero")
        self.edit_btn.clicked.connect(self.edit)
        actions.addWidget(self.edit_btn)
        self.more_btn = button("", icon="chevron-down", tooltip="Mais opções")
        self.more_btn.setProperty("size", "hero")
        self.more_btn.clicked.connect(self._show_more_menu)
        actions.addWidget(self.more_btn)
        actions.addStretch(1)
        info.addLayout(actions)
        self.tracking_hint = label("", "faint", wrap=True)
        self.tracking_hint.setMaximumWidth(620)
        info.addWidget(self.tracking_hint)
        row.addLayout(info, 1)
        hero_layout.addLayout(row)
        self.body.addWidget(self.hero)

        # ---- conteúdo
        content = QWidget()
        cl = QVBoxLayout(content)
        cl.setContentsMargins(40, 10, 40, 0)
        cl.setSpacing(18)

        self.missing_banner = QFrame()
        self.missing_banner.setProperty("banner", "warning")
        mb = QHBoxLayout(self.missing_banner)
        mb.setContentsMargins(16, 12, 16, 12)
        mb.setSpacing(12)
        warn_icon = QLabel()
        set_themed_icon(warn_icon, "alert", "warning", 20)
        mb.addWidget(warn_icon)
        self.missing_text = label("", None, wrap=True)
        mb.addWidget(self.missing_text, 1)
        fix = button("Corrigir caminho", icon="edit")
        fix.clicked.connect(self.edit)
        mb.addWidget(fix)
        cl.addWidget(self.missing_banner)

        stats = QHBoxLayout()
        stats.setSpacing(14)
        self.stat_playtime = StatCard("clock", "Tempo de jogo")
        self.stat_last = StatCard("play", "Última vez")
        self.stat_sessions = StatCard("chart", "Sessões")
        self.stat_added = StatCard("plus", "Na biblioteca desde")
        for card in (self.stat_playtime, self.stat_last, self.stat_sessions, self.stat_added):
            stats.addWidget(card, 1)
        cl.addLayout(stats)

        columns = QHBoxLayout()
        columns.setSpacing(18)
        left = QVBoxLayout()
        left.setSpacing(18)
        right = QVBoxLayout()
        right.setSpacing(18)

        self.about_card = Card()
        self.about_card.body.addWidget(label("Sobre", "section-title"))
        self.description_label = label("", None, wrap=True)
        self.description_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.about_card.body.addWidget(self.description_label)
        self.notes_title = label("Suas notas", "section-title")
        self.about_card.body.addWidget(self.notes_title)
        self.notes_label = label("", "muted", wrap=True)
        self.notes_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.about_card.body.addWidget(self.notes_label)
        left.addWidget(self.about_card)

        self.history_card = Card()
        head = QHBoxLayout()
        head.addWidget(label("Histórico de sessões", "section-title"))
        head.addStretch(1)
        self.history_summary = label("", "muted")
        head.addWidget(self.history_summary)
        self.history_card.body.addLayout(head)
        self.history_rows = QVBoxLayout()
        self.history_rows.setSpacing(0)
        self.history_card.body.addLayout(self.history_rows)
        left.addWidget(self.history_card)
        left.addStretch(1)

        self.info_card = Card()
        self.info_card.body.addWidget(label("Informações", "section-title"))
        self.info_grid = QGridLayout()
        self.info_grid.setHorizontalSpacing(16)
        self.info_grid.setVerticalSpacing(10)
        self.info_grid.setColumnStretch(1, 1)
        self.info_card.body.addLayout(self.info_grid)
        right.addWidget(self.info_card)

        self.categories_card = Card()
        self.categories_card.body.addWidget(label("Categorias", "section-title"))
        self.categories_flow = QHBoxLayout()
        self.categories_flow.setSpacing(6)
        self.categories_card.body.addLayout(self.categories_flow)
        right.addWidget(self.categories_card)

        self.controller_card = Card()
        self.controller_card.body.addWidget(label("Controle", "section-title"))
        self.profile_combo = QComboBox()
        self.profile_combo.setAccessibleName("Perfil de controle deste jogo")
        self.profile_combo.currentIndexChanged.connect(lambda _: self._on_profile_chosen())
        self.controller_card.body.addWidget(self.profile_combo)
        self.profile_info = label("", "muted", wrap=True)
        self.controller_card.body.addWidget(self.profile_info)
        right.addWidget(self.controller_card)

        self.errors_card = Card()
        self.errors_card.body.addWidget(label("Problemas recentes ao iniciar", "section-title"))
        self.errors_rows = QVBoxLayout()
        self.errors_rows.setSpacing(8)
        self.errors_card.body.addLayout(self.errors_rows)
        right.addWidget(self.errors_card)
        right.addStretch(1)

        columns.addLayout(left, 3)
        columns.addLayout(right, 2)
        cl.addLayout(columns)
        self.body.addWidget(content)
        self.body.addStretch(1)

        # ---- atualização
        self._ticker = QTimer(self)
        self._ticker.setInterval(1000)
        self._ticker.timeout.connect(self._refresh_play_button)
        self.library.games_changed.connect(self._on_library_changed)
        self.sessions.session_started.connect(self._on_session_changed)
        self.sessions.session_ended.connect(self._on_session_changed)
        self.context.controllers.profiles_changed.connect(self._on_profiles_changed)
        for keys, callback in (("Esc", self.window_ref.go_back), ("Return", self.play),
                               ("Enter", self.play), ("F2", self.edit)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)

    # -------------------------------------------------------------- carregar
    def load(self, game_id: int) -> bool:
        game = self.library.get(game_id)
        if game is None:
            return False
        self.game = game
        self._populate()
        return True

    def _populate(self) -> None:
        game = self.game
        if game is None:
            return
        assets = self.context.assets
        p = current_palette()

        background = load_pixmap(assets, game.background_path)
        cover = load_pixmap(assets, game.cover_path, COVER_WIDTH * 2, COVER_WIDTH * 3)
        icon = load_pixmap(assets, game.icon_path)
        if background is not None:
            self.hero.set_image(background, seed=game.title)
        else:
            self.hero.set_image(cover, blur=True, seed=game.title)
        self.cover.set_cover(cover, icon, game.title)

        self.platform_label.setText((game.platform_name or LAUNCH_TYPE_SHORT.get(game.launch_type, "")).upper())
        self.name_label.setText(game.title)
        meta = [x for x in (game.developer, format_release(game.release_date)[-4:] if game.release_date else "",
                            ", ".join(game.genres)) if x]
        self.meta_label.setText("  ·  ".join(meta))
        self.meta_label.setVisible(bool(meta))
        self.favorite_btn.setChecked(game.is_favorite)
        self.favorite_btn.setIcon(icons.icon("star", p.warning if game.is_favorite else p.text, 18,
                                             stroke=2.4 if game.is_favorite else 1.8))
        self.favorite_btn.setToolTip("Remover dos favoritos" if game.is_favorite else "Adicionar aos favoritos")
        hint = _untracked_hint(game)
        self.tracking_hint.setText(hint)
        self.tracking_hint.setVisible(bool(hint))

        missing = game.install_status == "missing"
        self.missing_banner.setVisible(missing)
        if missing:
            self.missing_text.setText(
                f"O arquivo do jogo não foi encontrado em “{game.launch_target}”. "
                "Ele pode ter sido movido ou estar num disco desconectado."
            )

        stats = self.sessions.stats(game.id)
        self.stat_playtime.set_value(
            format_duration(game.playtime_seconds) if game.playtime_seconds else "—",
            "" if game.playtime_seconds else "Ainda não jogado pelo Nexus Play",
        )
        self.stat_last.set_value(
            format_relative(game.last_played_at) if game.last_played_at else "Nunca",
            format_datetime(game.last_played_at) if game.last_played_at else "",
        )
        detail = ""
        if stats.sessions:
            detail = f"Média de {format_duration(stats.average_seconds)} · mais longa {format_duration(stats.longest_seconds)}"
        self.stat_sessions.set_value(str(stats.sessions), detail)
        self.stat_added.set_value(format_date(game.added_at))

        self.description_label.setText(game.description or "Sem descrição. Use “Editar” para adicionar uma.")
        self.description_label.setProperty("role", None if game.description else "muted")
        self.description_label.style().unpolish(self.description_label)
        self.description_label.style().polish(self.description_label)
        self.notes_title.setVisible(bool(game.notes))
        self.notes_label.setVisible(bool(game.notes))
        self.notes_label.setText(game.notes or "")

        self._fill_info(game)
        self._fill_categories(game)
        self._fill_history(game, stats.sessions)
        self._fill_errors(game)
        self._fill_profile(game)
        self._refresh_play_button()

    def _fill_info(self, game: Game) -> None:
        clear_layout(self.info_grid)
        target_caption = {"url": "Endereço", "protocol": "Link", "flashpoint": "ID no Flashpoint"}.get(
            game.launch_type, "Arquivo")
        if game.source == "flashpoint_curation":
            target_caption = "Pasta da curation"
        elif game.launch_type == "emulator":
            target_caption = "Arquivo do jogo"
        rows = [
            ("Emulador" if game.launch_type == "emulator" else "Plataforma",
             game.platform_name or ("Nenhum — edite o jogo e escolha um" if game.launch_type == "emulator" else "—")),
            ("Desenvolvedora", game.developer or "—"),
            ("Publicadora", game.publisher or "—"),
            ("Lançamento", format_release(game.release_date) or "—"),
            ("Gêneros", ", ".join(game.genres) or "—"),
            ("Tipo", "Curation do Flashpoint" if game.source == "flashpoint_curation"
             else LAUNCH_TYPE_SHORT.get(game.launch_type, game.launch_type)),
            (target_caption, game.launch_target),
        ]
        self._minecraft_rows(game, rows)
        if game.launch_args:
            rows.append(("Argumentos", game.launch_args))
        if game.install_dir:
            rows.append(("Pasta do jogo", game.install_dir))
        if game.monitor_process:
            rows.append(("Processo do jogo", game.monitor_process))
        if game.run_as_admin:
            rows.append(("Permissão", "Executa como administrador"))
        rows.append(("Situação", INSTALL_STATUS_LABELS.get(game.install_status, game.install_status)))
        for i, (caption, value) in enumerate(rows):
            cap = label(caption, "muted")
            cap.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            val = label(value, None, wrap=True)
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            val.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            if caption == "Situação" and game.install_status == "missing":
                val.setStyleSheet(f"color: {current_palette().danger};")
            self.info_grid.addWidget(cap, i, 0)
            self.info_grid.addWidget(val, i, 1)

    def _minecraft_rows(self, game: Game, rows: list[tuple[str, str]]) -> None:
        """Origem, versão e loader das instalações e instâncias do Minecraft."""
        from nexus_play.integrations import minecraft as mc

        if game.source not in mc.SOURCES:
            return
        kinds = {mc.JAVA: "Minecraft Java Edition (Minecraft Launcher oficial)",
                 mc.BEDROCK: "Minecraft Bedrock Edition (Microsoft Store)",
                 mc.CURSEFORGE: "Instância do CurseForge", mc.MODRINTH: "Instância do Modrinth App"}
        rows[:] = [r for r in rows if r[0] not in ("Tipo", "Link")]
        rows.append(("Tipo", kinds[game.source]))
        rec = self.context.minecraft.record_for_game(game)
        if rec is not None:
            if rec.game_version:
                rows.append(("Versão do Minecraft", rec.game_version))
            if rec.loader:
                rows.append(("Loader", f"{rec.loader} {rec.loader_version}".strip()
                             if rec.loader_version else rec.loader))
            if game.source == mc.JAVA:
                rows.append(("Instalação no launcher", rec.name))
                if rec.version_id:
                    rows.append(("Versão no launcher", rec.version_id))
                if rec.path:
                    rows.append(("Pasta do jogo", rec.path))
            if not rec.available and rec.problem:
                rows.append(("Problema", rec.problem))
        if game.source in (mc.CURSEFORGE, mc.MODRINTH, mc.BEDROCK):
            rows.append(("Link", game.launch_target))

    def _fill_categories(self, game: Game) -> None:
        clear_layout(self.categories_flow)
        categories = [c for c in self.library.list_categories() if c.id in game.category_ids]
        self.categories_card.setVisible(bool(categories))
        for cat in categories:
            chip = label(cat.name, "chip")
            color = cat.color or current_palette().accent
            chip.setStyleSheet(f"border-color: {rgba(color, 0.55)}; color: {color}; background: {rgba(color, 0.10)};")
            self.categories_flow.addWidget(chip)
        self.categories_flow.addStretch(1)

    def _fill_history(self, game: Game, counted: int) -> None:
        clear_layout(self.history_rows)
        sessions = [s for s in self.sessions.history(game.id, 30) if s.ended_reason != "too_short"]
        self.history_summary.setText(f"{counted} sess{'ão' if counted == 1 else 'ões'}" if counted else "")
        p = current_palette()
        if not sessions:
            text = ("Nenhuma sessão registrada ainda. O tempo de jogo começa a ser contado quando você "
                    "joga pelo Nexus Play." if not _untracked_hint(game) else
                    "Nenhuma sessão registrada. Veja acima como medir o tempo deste jogo.")
            self.history_rows.addWidget(label(text, "muted", wrap=True))
            return
        for i, session in enumerate(sessions):
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 9, 0, 9)
            h.setSpacing(12)
            dot = QLabel()
            dot.setFixedSize(8, 8)
            color = p.danger if session.ended_reason == "crash" else (
                p.warning if session.ended_reason in ("recovered", "app_closed") else p.accent)
            dot.setStyleSheet(f"background: {color}; border-radius: 4px;")
            h.addWidget(dot)
            h.addWidget(label(format_datetime(session.started_at)))
            reason = SESSION_REASON_LABELS.get(session.ended_reason or "", "")
            if session.ended_reason == "crash" and session.exit_code is not None:
                reason = f"{reason} (código {session.exit_code})"
            if reason:
                h.addWidget(label(reason, "faint"))
            h.addStretch(1)
            h.addWidget(label(format_clock(session.duration_seconds), "muted"))
            if i:
                divider = QFrame()
                divider.setProperty("divider", True)
                self.history_rows.addWidget(divider)
            self.history_rows.addWidget(row)

    def _fill_profile(self, game: Game) -> None:
        from nexus_play.controllers.profiles import describe_mappings
        repo = self.context.profiles
        profiles = repo.list()
        current = repo.game_profile(game.id)
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        self.profile_combo.addItem("Nenhum perfil associado", None)
        for p in profiles:
            self.profile_combo.addItem(p.name, p.id)
        self.profile_combo.setCurrentIndex(max(0, self.profile_combo.findData(current.id)) if current else 0)
        self.profile_combo.setEnabled(bool(profiles))
        self.profile_combo.blockSignals(False)
        if not profiles:
            text = "Crie perfis na página Controles para associar um a este jogo."
        elif current is None:
            text = ("O perfil associado é lembrado ao jogar e serve de referência para exportar ao "
                    "emulador. Ele não muda o controle dentro do jogo.")
        else:
            changes = describe_mappings(current)
            text = (("Botões trocados: " + ", ".join(changes) + ". ") if changes else "Botões no padrão. ")
            text += "Lembrado ao jogar. Para emuladores RetroArch, exporte o perfil na página Controles."
        self.profile_info.setText(text)

    def _on_profiles_changed(self) -> None:
        if self.game is not None and self._is_current():
            self._fill_profile(self.game)

    def _on_profile_chosen(self) -> None:
        if self.game is None:
            return
        from nexus_play.controllers.profiles import ProfileError
        try:
            self.context.profiles.set_game_profile(self.game.id, self.profile_combo.currentData())
        except ProfileError as exc:
            self.toast(str(exc), "error")
        self.context.controllers.profiles_changed.emit()
        self._fill_profile(self.game)

    def _fill_errors(self, game: Game) -> None:
        clear_layout(self.errors_rows)
        errors = self.sessions.errors(game.id, 3)
        self.errors_card.setVisible(bool(errors))
        for err in errors:
            box = QVBoxLayout()
            box.setSpacing(2)
            box.addWidget(label(format_datetime(err.occurred_at), "faint"))
            msg = label(err.message.split("\n")[0], None, wrap=True)
            msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            box.addWidget(msg)
            self.errors_rows.addLayout(box)

    def _refresh_play_button(self) -> None:
        game = self.game
        if game is None:
            return
        running = self.sessions.is_running(game.id)
        p = current_palette()
        if running:
            self.play_btn.setText(f"Em execução · {format_clock(self.sessions.elapsed(game.id))}")
            self.play_btn.setProperty("variant", "running")
            set_themed_icon(self.play_btn, "clock", "success", 18)
            self.play_btn.setEnabled(False)
            if not self._ticker.isActive() and self.isVisible():
                self._ticker.start()
        else:
            self.play_btn.setText("Jogar")
            self.play_btn.setProperty("variant", "primary")
            set_themed_icon(self.play_btn, "play", "accent_text", 18)
            self.play_btn.setEnabled(True)
            self._ticker.stop()
        self.play_btn.style().unpolish(self.play_btn)
        self.play_btn.style().polish(self.play_btn)

    # ---------------------------------------------------------------- eventos
    def on_theme_changed(self) -> None:
        if self.game is not None:
            self._populate()
            self._refresh_play_button()

    def on_shown(self) -> None:
        if self.game is not None:
            self.load(self.game.id) or self.window_ref.go_back()
        self.play_btn.setFocus()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._ticker.stop()
        super().hideEvent(event)

    def _is_current(self) -> bool:
        return self.window_ref.current_page_id == self.page_id

    def _on_library_changed(self) -> None:
        if self.game is None or not self._is_current():
            return
        if not self.load(self.game.id):
            self.game = None
            self.window_ref.go_back()

    def _on_session_changed(self, game_id: int, *_args) -> None:
        if self.game is not None and game_id == self.game.id and self._is_current():
            self.load(game_id)

    # ------------------------------------------------------------------ ações
    def play(self) -> None:
        if self.game is not None and not self.sessions.is_running(self.game.id):
            self.window_ref.play_game(self.game.id)
            self._refresh_play_button()

    def toggle_favorite(self) -> None:
        if self.game is not None:
            self.library.set_favorite([self.game.id], not self.game.is_favorite)

    def edit(self) -> None:
        if self.game is None:
            return
        game = self.library.get(self.game.id)
        if game is None:
            return
        dialog = GameDialog(self.library, game, self.window())
        if dialog.exec() and dialog.saved_game:
            self.load(game.id)
            self.toast("Alterações salvas.", "success")

    def remove(self) -> None:
        game = self.game
        if game is None:
            return
        if self.sessions.is_running(game.id):
            self.toast("Feche o jogo antes de removê-lo da biblioteca.", "warning")
            return
        if not confirm.ask(
            self, f"Remover “{game.title}” da biblioteca?",
            "Os arquivos do jogo no seu computador não serão apagados. O histórico e o tempo de jogo "
            "registrados no Nexus Play serão perdidos.",
            confirm_text="Remover", danger=True,
        ):
            return
        self.game = None
        self.library.remove_games([game.id])
        self.toast(f"“{game.title}” foi removido da biblioteca.", "success")
        self.window_ref.go_back()

    def build_more_menu(self) -> QMenu:
        game = self.game
        p = current_palette()
        menu = QMenu(self)
        if game is None:
            return menu
        library_page = self.window_ref.pages["library"]
        if game.launch_type in ("executable", "file", "emulator") or game.install_dir:
            loc = menu.addAction(icons.icon("folder", p.text, 16), "Abrir local do arquivo")
            loc.triggered.connect(lambda: library_page.open_location(game.id))
            chk = menu.addAction(icons.icon("refresh", p.text, 16), "Verificar caminho")
            chk.triggered.connect(lambda: library_page.check_path(game.id))
            menu.addSeparator()
        if game.launch_type == "flashpoint" and game.source == "flashpoint_curation":
            folder = menu.addAction(icons.icon("folder", p.text, 16), "Abrir pasta da curation")
            folder.triggered.connect(self.open_curation_folder)
            show = menu.addAction(icons.icon("external", p.text, 16), "Abrir o Flashpoint")
            show.triggered.connect(self.show_in_flashpoint)
            menu.addSeparator()
        elif game.launch_type == "flashpoint":
            show = menu.addAction(icons.icon("external", p.text, 16), "Mostrar no Flashpoint")
            show.triggered.connect(self.show_in_flashpoint)
            menu.addSeparator()
        if sys.platform == "win32":
            link = menu.addAction(icons.icon("link", p.text, 16), "Criar atalho na área de trabalho")
            link.triggered.connect(lambda: self.create_desktop_shortcut())
        hide = menu.addAction(icons.icon("eye" if game.is_hidden else "eye-off", p.text, 16),
                              "Mostrar na biblioteca" if game.is_hidden else "Ocultar da biblioteca")
        hide.triggered.connect(lambda: self.library.set_hidden([game.id], not game.is_hidden))
        menu.addSeparator()
        rem = menu.addAction(icons.icon("trash", p.danger, 16), "Remover da biblioteca…")
        rem.triggered.connect(self.remove)
        return menu

    def create_desktop_shortcut(self, folder: Path | None = None) -> Path | None:
        """Atalho .lnk que abre o jogo pelo Nexus Play (conta o tempo de jogo)."""
        from nexus_play.integrations import windows
        from nexus_play.ui.dialogs.progress import run_with_progress

        game = self.game
        if game is None:
            return None
        target = Path(game.launch_target) if game.launch_type == "executable" and game.launch_target else None
        icon = str(target) if target is not None and target.suffix.lower() == ".exe" and target.is_file() else ""
        destination = Path(folder) if folder else windows.desktop_folder()
        try:
            link = run_with_progress(self.window(), "Criando o atalho…",
                                     lambda _p: windows.create_game_shortcut(game.id, game.title,
                                                                             destination, icon))
        except windows.WindowsIntegrationError as exc:
            self.toast(str(exc), "error")
            return None
        self.toast(f"Atalho “{link.stem}” criado na área de trabalho. Ele abre o jogo pelo Nexus Play.",
                   "success")
        return link

    def show_in_flashpoint(self) -> None:
        if self.game is None:
            return
        from nexus_play.integrations.flashpoint import FlashpointError

        curation = self.game.source == "flashpoint_curation"
        try:
            self.context.flashpoint.open_launcher(None if curation else self.game.launch_target)
        except FlashpointError as exc:
            self.toast(str(exc), "error")

    def open_curation_folder(self) -> None:
        from nexus_play.integrations import flashpoint_curations as fc
        from nexus_play.ui.desktop import open_path

        install = self.context.flashpoint.install()
        if self.game is None or install is None or not fc.is_curation_key(self.game.launch_target):
            self.toast("O Flashpoint não foi encontrado.", "error")
            return
        folder = fc.working_dir(install) / self.game.launch_target
        if not open_path(folder):
            self.toast(f"A pasta da curation não foi encontrada: {folder}", "error")

    def _show_more_menu(self) -> None:
        menu = self.build_more_menu()
        menu.exec(self.more_btn.mapToGlobal(self.more_btn.rect().bottomLeft()))

