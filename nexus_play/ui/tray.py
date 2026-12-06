"""Ícone na bandeja do Windows e avisos do sistema.

O menu da bandeja abre a janela, joga um dos jogos recentes e fecha o Nexus
Play. Os avisos do Windows (balões/notificações) só são usados quando a janela
não está à vista; com ela aberta, os avisos aparecem dentro do app (toasts).
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from nexus_play import APP_DISPLAY_NAME
from nexus_play.core.models import GameQuery
from nexus_play.ui.brand import app_icon

if TYPE_CHECKING:
    from nexus_play.ui.main_window import MainWindow

log = logging.getLogger("nexus.tray")
RECENT_IN_MENU = 8

_KIND_ICONS = {
    "info": QSystemTrayIcon.MessageIcon.Information,
    "success": QSystemTrayIcon.MessageIcon.Information,
    "warning": QSystemTrayIcon.MessageIcon.Warning,
    "error": QSystemTrayIcon.MessageIcon.Critical,
}


def tray_supported() -> bool:
    return QSystemTrayIcon.isSystemTrayAvailable()


class TrayController(QObject):
    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self.window = window
        self.settings = window.context.settings
        self.icon: QSystemTrayIcon | None = None
        self.menu = QMenu(window)
        self.menu.aboutToShow.connect(self.rebuild_menu)
        self.rebuild_menu()
        self.messages_sent: list[tuple[str, str]] = []     # (título, texto) — diagnóstico e testes
        self.apply_setting()

    # ------------------------------------------------------------------ estado
    @property
    def visible(self) -> bool:
        return self.icon is not None and self.icon.isVisible()

    def apply_setting(self) -> None:
        wanted = bool(self.settings.get("tray.enabled")) and tray_supported()
        if wanted and self.icon is None:
            icon = QSystemTrayIcon(app_icon(), self)
            icon.setToolTip(APP_DISPLAY_NAME)
            icon.setContextMenu(self.menu)
            icon.activated.connect(self._on_activated)
            icon.messageClicked.connect(self.window.bring_to_front)
            icon.show()
            self.icon = icon
            log.info("Ícone da bandeja ativado")
        elif not wanted and self.icon is not None:
            self.icon.hide()
            self.icon.deleteLater()
            self.icon = None
            log.info("Ícone da bandeja desativado")

    def shutdown(self) -> None:
        if self.icon is not None:
            self.icon.hide()

    # -------------------------------------------------------------------- menu
    def rebuild_menu(self) -> None:
        self.menu.clear()
        open_action = self.menu.addAction("Abrir o Nexus Play")
        open_action.triggered.connect(self.window.bring_to_front)
        play_menu = self.menu.addMenu("Jogar")
        games = [g for g in self.window.context.library.query(
            GameQuery(view="all", sort="last_played", limit=RECENT_IN_MENU)) if g.last_played_at]
        if not games:
            empty = play_menu.addAction("Nenhum jogo jogado ainda")
            empty.setEnabled(False)
        running = self.window.context.sessions.running_game_ids()
        for game in games:
            text = game.title if game.id not in running else f"{game.title} (em execução)"
            action = play_menu.addAction(text)
            action.setEnabled(game.id not in running)
            action.triggered.connect(lambda _=False, gid=game.id: self.window.play_game(gid))
        self.menu.addSeparator()
        quit_action = self.menu.addAction("Sair do Nexus Play")
        quit_action.triggered.connect(self.window.request_quit)

    def _on_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.window.bring_to_front()

    # ----------------------------------------------------------------- avisos
    def notify(self, title: str, message: str, kind: str = "info", timeout_ms: int = 6000) -> bool:
        """Aviso do Windows. Retorna False se não puder ser exibido."""
        if not self.visible or not self.settings.get("notifications.system"):
            return False
        if not QSystemTrayIcon.supportsMessages():
            return False
        self.icon.showMessage(title, message, _KIND_ICONS.get(kind, _KIND_ICONS["info"]), timeout_ms)
        self.messages_sent.append((title, message))
        return True
