"""Página Início: continuar jogando, resumo e fileiras de jogos."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QMenu, QStackedWidget, QVBoxLayout, QWidget

from nexus_play.core.models import Game, GameQuery
from nexus_play.core.text import format_clock, format_duration, format_relative
from nexus_play.ui import icons
from nexus_play.ui.pages.base import Page
from nexus_play.ui.theme import current_palette
from nexus_play.ui.theming import set_themed_icon
from nexus_play.ui.widgets.common import EmptyState, StatCard, button, label
from nexus_play.ui.widgets.cover_cache import CoverCache
from nexus_play.ui.widgets.game_views import GameShelfView, GameTableModel
from nexus_play.ui.widgets.hero import CoverWidget, HeroBackdrop, load_pixmap

SHELF_LIMIT = 15


def greeting(now: datetime | None = None) -> str:
    hour = (now or datetime.now()).hour
    if 5 <= hour < 12:
        return "Bom dia"
    if 12 <= hour < 18:
        return "Boa tarde"
    return "Boa noite"


class Shelf(QWidget):
    """Seção com título, botão "Ver todos" e uma fileira de capas."""

    def __init__(self, title: str, covers: CoverCache, page: "HomePage", preset: tuple[str, str]) -> None:
        super().__init__()
        self.page = page
        self.model = GameTableModel(covers, self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        head = QHBoxLayout()
        self.title_label = label(title, "section-title")
        head.addWidget(self.title_label)
        head.addStretch(1)
        self.see_all = button("Ver todos", variant="ghost", icon="chevron-right")
        self.see_all.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.see_all.clicked.connect(lambda: page.open_library(*preset))
        head.addWidget(self.see_all)
        layout.addLayout(head)
        self.view = GameShelfView(self.model, covers, card_width=148)
        self.view.activated_game.connect(page.window_ref.show_game)
        self.view.play_requested.connect(page.window_ref.play_game)
        self.view.context_requested.connect(self._context_menu)
        self.view.pin_requested.connect(page.window_ref.toggle_pin)
        layout.addWidget(self.view)

    def set_games(self, games: list[Game], running: set[int]) -> None:
        self.model.set_games(games)
        self.model.set_running(running)
        self.setVisible(bool(games))

    def _context_menu(self, global_pos) -> None:
        ids = self.view.selected_ids()
        if ids:
            self.page.build_game_menu(ids[0]).exec(global_pos)


class HomePage(Page):
    page_id = "home"
    title = "Início"
    subtitle = " "

    def build(self) -> None:
        self.library = self.context.library
        self.sessions = self.context.sessions
        self.covers = CoverCache(self.context.assets, parent=self)
        self.hero_game_id: int | None = None

        self.add_btn = button("Adicionar jogo", variant="primary", icon="plus", tooltip="Adicionar jogo (Ctrl+N)")
        self.add_btn.clicked.connect(self.window_ref.add_game)
        self.header_layout.addWidget(self.add_btn, 0, Qt.AlignmentFlag.AlignBottom)

        self.stack = QStackedWidget()
        self.empty = EmptyState(
            "home", "Bem-vindo ao Nexus Play",
            "Adicione seus jogos instalados, portáteis, de navegador ou links de lojas. "
            "Aqui você verá o que jogou por último, seus favoritos e o seu tempo de jogo.",
        )
        first = button("Adicionar primeiro jogo", variant="primary", icon="plus")
        first.clicked.connect(self.window_ref.add_game)
        self.empty.add_action(first)
        self.stack.addWidget(self.empty)

        content = QWidget()
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(26)

        # ---- destaque: jogo em execução ou o último jogado
        self.hero = HeroBackdrop(radius=18)
        self.hero.setMinimumHeight(250)
        hl = QHBoxLayout(self.hero)
        hl.setContentsMargins(28, 26, 28, 26)
        hl.setSpacing(26)
        self.hero_cover = CoverWidget(130)
        hl.addWidget(self.hero_cover, 0, Qt.AlignmentFlag.AlignVCenter)
        hv = QVBoxLayout()
        hv.setSpacing(8)
        hv.addStretch(1)
        self.hero_eyebrow = label("", "eyebrow")
        hv.addWidget(self.hero_eyebrow)
        self.hero_title = label("", "hero-title", wrap=True)
        hv.addWidget(self.hero_title)
        self.hero_meta = label("", "hero-meta", wrap=True)
        hv.addWidget(self.hero_meta)
        hv.addSpacing(10)
        ha = QHBoxLayout()
        ha.setSpacing(10)
        self.hero_play = button("Jogar", variant="primary", icon="play")
        self.hero_play.setProperty("size", "hero")
        self.hero_play.setIconSize(QSize(18, 18))
        self.hero_play.setMinimumWidth(160)
        self.hero_play.clicked.connect(self._play_hero)
        ha.addWidget(self.hero_play)
        self.hero_details = button("Ver detalhes", icon="info")
        self.hero_details.setProperty("size", "hero")
        self.hero_details.clicked.connect(lambda: self.hero_game_id and self.window_ref.show_game(self.hero_game_id))
        ha.addWidget(self.hero_details)
        ha.addStretch(1)
        hv.addLayout(ha)
        hv.addStretch(1)
        hl.addLayout(hv, 1)
        cl.addWidget(self.hero)

        # ---- resumo
        stats = QHBoxLayout()
        stats.setSpacing(14)
        self.stat_games = StatCard("library", "Jogos na biblioteca")
        self.stat_total = StatCard("clock", "Tempo de jogo total")
        self.stat_week = StatCard("chart", "Últimos 7 dias")
        self.stat_sessions = StatCard("play", "Sessões de jogo")
        for card in (self.stat_games, self.stat_total, self.stat_week, self.stat_sessions):
            stats.addWidget(card, 1)
        cl.addLayout(stats)

        # ---- fileiras
        self.shelf_recent = Shelf("Jogados recentemente", self.covers, self, ("all", "last_played"))
        self.shelf_favorites = Shelf("Favoritos", self.covers, self, ("favorites", "title"))
        self.shelf_most = Shelf("Mais jogados", self.covers, self, ("all", "playtime"))
        self.shelf_added = Shelf("Adicionados recentemente", self.covers, self, ("all", "added"))
        for shelf in (self.shelf_recent, self.shelf_favorites, self.shelf_most, self.shelf_added):
            cl.addWidget(shelf)
        cl.addStretch(1)
        self.stack.addWidget(content)
        self.content = content
        self.body.addWidget(self.stack, 1)

        self._ticker = QTimer(self)
        self._ticker.setInterval(1000)
        self._ticker.timeout.connect(self._refresh_hero_button)
        self.library.games_changed.connect(self._on_changed)
        self.sessions.session_started.connect(self._on_changed)
        self.sessions.session_ended.connect(self._on_changed)
        self.refresh()

    # ----------------------------------------------------------------- dados
    def _on_changed(self, *_args) -> None:
        if self.window_ref.current_page_id == self.page_id:
            self.refresh()

    def on_theme_changed(self) -> None:
        self._refresh_hero_button()

    def on_shown(self) -> None:
        # Consultas limitadas e baratas: sempre atualiza ao exibir.
        self.refresh()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._ticker.stop()
        super().hideEvent(event)

    def _query(self, view: str, sort: str) -> list[Game]:
        return self.library.query(GameQuery(view=view, sort=sort, limit=SHELF_LIMIT))

    def refresh(self) -> None:
        total = self.library.count_library()
        name = greeting()
        if total == 0:
            self.subtitle_label.setText(f"{name}! Vamos montar sua coleção.")
            self.stack.setCurrentWidget(self.empty)
            self.hero_game_id = None
            return
        self.stack.setCurrentWidget(self.content)
        running = self.sessions.running_game_ids()

        recent = [g for g in self._query("all", "last_played") if g.last_played_at]
        favorites = self._query("favorites", "title")
        most = [g for g in self._query("all", "playtime") if g.playtime_seconds > 0]
        added = self._query("all", "added")
        self.shelf_recent.set_games(recent, running)
        self.shelf_favorites.set_games(favorites, running)
        self.shelf_most.set_games(most, running)
        self.shelf_added.set_games(added, running)

        totals = self.sessions.totals()
        self.stat_games.set_value(str(totals.games))
        self.stat_total.set_value(format_duration(totals.total_seconds) if totals.total_seconds else "—")
        self.stat_week.set_value(format_duration(totals.week_seconds) if totals.week_seconds else "—")
        self.stat_sessions.set_value(str(totals.sessions))

        hero: Game | None = None
        if running:
            hero = self.library.get(next(iter(running)))
        if hero is None and recent:
            hero = recent[0]
        self._set_hero(hero)
        self.subtitle_label.setText(
            f"{name}! Que tal continuar de onde parou?" if recent else f"{name}! Escolha um jogo para começar."
        )

    def _set_hero(self, game: Game | None) -> None:
        self.hero.setVisible(game is not None)
        self.hero_game_id = game.id if game else None
        if game is None:
            self._ticker.stop()
            return
        assets = self.context.assets
        background = load_pixmap(assets, game.background_path)
        cover = load_pixmap(assets, game.cover_path, 260, 390)
        if background is not None:
            self.hero.set_image(background, seed=game.title)
        else:
            self.hero.set_image(cover, blur=True, seed=game.title)
        self.hero_cover.set_cover(cover, load_pixmap(assets, game.icon_path), game.title)
        self.hero_title.setText(game.title)
        parts = []
        if game.last_played_at:
            parts.append(f"Jogado {format_relative(game.last_played_at)}")
        if game.playtime_seconds:
            parts.append(f"{format_duration(game.playtime_seconds)} no total")
        if game.platform_name:
            parts.append(game.platform_name)
        self.hero_meta.setText("  ·  ".join(parts))
        self._refresh_hero_button()

    def _refresh_hero_button(self) -> None:
        game_id = self.hero_game_id
        if game_id is None:
            return
        p = current_palette()
        running = self.sessions.is_running(game_id)
        self.hero_eyebrow.setText("EM EXECUÇÃO" if running else "CONTINUE JOGANDO")
        self.hero_eyebrow.setStyleSheet(f"color: {p.success};" if running else "")
        if running:
            self.hero_play.setText(f"Em execução · {format_clock(self.sessions.elapsed(game_id))}")
            self.hero_play.setProperty("variant", "running")
            set_themed_icon(self.hero_play, "clock", "success", 18)
            self.hero_play.setEnabled(False)
            if self.isVisible() and not self._ticker.isActive():
                self._ticker.start()
        else:
            self.hero_play.setText("Jogar")
            self.hero_play.setProperty("variant", "primary")
            set_themed_icon(self.hero_play, "play", "accent_text", 18)
            self.hero_play.setEnabled(True)
            self._ticker.stop()
        self.hero_play.style().unpolish(self.hero_play)
        self.hero_play.style().polish(self.hero_play)

    # ------------------------------------------------------------------ ações
    def _play_hero(self) -> None:
        if self.hero_game_id is not None:
            self.window_ref.play_game(self.hero_game_id)

    def open_library(self, view: str, sort: str) -> None:
        self.window_ref.navigate("library")
        self.window_ref.pages["library"].apply_preset(view, sort)

    def build_game_menu(self, game_id: int) -> QMenu:
        p = current_palette()
        menu = QMenu(self)
        game = self.library.get(game_id)
        if game is None:
            return menu
        running = self.sessions.is_running(game_id)
        play = menu.addAction(icons.icon("play", p.success, 16), "Em execução" if running else "Jogar")
        play.setEnabled(not running)
        play.triggered.connect(lambda: self.window_ref.play_game(game_id))
        details = menu.addAction(icons.icon("info", p.text, 16), "Ver detalhes")
        details.triggered.connect(lambda: self.window_ref.show_game(game_id))
        fav = menu.addAction(icons.icon("star", p.warning, 16),
                             "Remover dos favoritos" if game.is_favorite else "Adicionar aos favoritos")
        fav.triggered.connect(lambda: self.library.set_favorite([game_id], not game.is_favorite))
        pin = menu.addAction(icons.icon("pin", p.text, 16), "Desafixar" if game.is_pinned else "Fixar no topo")
        pin.triggered.connect(lambda: self.window_ref.toggle_pin(game_id))
        return menu
