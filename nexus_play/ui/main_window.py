"""Janela principal: barra lateral + páginas com transição animada."""

from __future__ import annotations

import logging
from collections.abc import Mapping

from PySide6.QtCore import QByteArray, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QHBoxLayout, QMainWindow, QWidget

from nexus_play import APP_DISPLAY_NAME
from nexus_play.core.context import AppContext
from nexus_play.ui.brand import app_icon
from nexus_play.ui.desktop import style_title_bar
from nexus_play.ui.gamepad_nav import GamepadNavigator
from pathlib import Path

from nexus_play.core.launcher import LaunchError
from nexus_play.core.library import check_paths
from nexus_play.core.text import format_duration
from nexus_play.ui.dialogs import confirm
from nexus_play.ui.dialogs.flashpoint_dialog import FlashpointDialog
from nexus_play.ui.dialogs.import_dialog import ImportDialog
from nexus_play.ui.pages.base import Page
from nexus_play.ui.pages.details import GameDetailsPage
from nexus_play.ui.pages.home import HomePage
from nexus_play.ui.pages.library import LibraryPage
from nexus_play.ui.pages.minecraft import MinecraftPage
from nexus_play.ui.pages.controllers import ControllersPage
from nexus_play.ui.pages.stats import StatsPage
from nexus_play.ui.pages.platforms import PlatformsPage
from nexus_play.ui.pages.settings import SettingsPage
from nexus_play.core.performance import COVER_MEMORY, PriorityController, prune_thumbnails
from nexus_play.ui import shortcuts as shortcut_defs
from nexus_play.ui.theme import build_palette, current_palette
from nexus_play.ui.theming import change_theme
from nexus_play.ui.tray import TrayController
from nexus_play.ui.widgets.cover_cache import CoverCache
from nexus_play.ui.widgets.game_views import set_pin_color
from nexus_play.ui.widgets.animated_stack import AnimatedStack
from nexus_play.ui.widgets.sidebar import NavItem, Sidebar
from nexus_play.ui.widgets.tasks import BackgroundTask
from nexus_play.ui.widgets.toast import ToastManager

log = logging.getLogger("nexus.ui")

COMPACT_BREAKPOINT = 980
# Arquivos que, soltos sozinhos na janela, abrem direto o cadastro do jogo.
SINGLE_FILE_TYPES = {".exe", ".lnk", ".url", ".bat", ".cmd", ".html", ".htm", ".swf"}

NAV_ITEMS = [
    NavItem("home", "Início", "home", "Ctrl+1"),
    NavItem("library", "Biblioteca", "library", "Ctrl+2"),
    NavItem("controllers", "Controles", "gamepad", "Ctrl+3"),
    NavItem("platforms", "Plataformas", "layers", "Ctrl+4"),
    NavItem("minecraft", "Minecraft", "cube", "Ctrl+7"),
    NavItem("stats", "Estatísticas", "chart", "Ctrl+5"),
]
FOOTER_ITEMS = [NavItem("settings", "Configurações", "sliders", "Ctrl+6")]
PAGE_CLASSES: list[type[Page]] = [
    HomePage, LibraryPage, ControllersPage, PlatformsPage, MinecraftPage, StatsPage, SettingsPage, GameDetailsPage,
]
# Páginas sem item no menu, que não são lembradas ao reabrir o app.
TRANSIENT_PAGES = {"details"}
PAGE_BY_ID: dict[str, type[Page]] = {cls.page_id: cls for cls in PAGE_CLASSES}


class LazyPages(Mapping):
    """Páginas da janela por id; cada uma é criada no primeiro acesso."""

    def __init__(self, factory) -> None:
        self._factory = factory
        self._built: dict[str, Page] = {}

    def __getitem__(self, page_id: str) -> Page:
        page = self._built.get(page_id)
        if page is None:
            if page_id not in PAGE_BY_ID:
                raise KeyError(page_id)
            page = self._factory(page_id)
            self._built[page_id] = page
        return page

    def __iter__(self):
        return iter(PAGE_BY_ID)

    def __len__(self) -> int:
        return len(PAGE_BY_ID)

    def __contains__(self, page_id) -> bool:
        return page_id in PAGE_BY_ID

    def is_built(self, page_id: str) -> bool:
        return page_id in self._built

    def built(self) -> list[Page]:
        """Só as páginas já criadas (sem criar as outras)."""
        return list(self._built.values())


class MainWindow(QMainWindow):
    closed = Signal()            # a janela foi fechada de fato (o app deve encerrar)

    def __init__(self, context: AppContext) -> None:
        super().__init__()
        self.context = context
        self.restart_requested = False
        self._quitting = False
        self._tray_hint_shown = False
        self.priority = PriorityController()
        palette = build_palette(context.settings.get("ui.theme"), context.settings.get("ui.accent_color"))
        if palette != current_palette() and QApplication.instance() is not None:
            change_theme(QApplication.instance(), palette)
        self.setWindowTitle(APP_DISPLAY_NAME)
        self.setWindowIcon(app_icon())
        self.setMinimumSize(760, 540)
        self.resize(1320, 820)

        central = QWidget(self)
        central.setObjectName("ContentArea")
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.sidebar = Sidebar(NAV_ITEMS, FOOTER_ITEMS, context.version, central)
        self.sidebar.page_requested.connect(self.navigate)
        layout.addWidget(self.sidebar)

        self.stack = AnimatedStack(central)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        self.toasts = ToastManager(central)
        self._shortcut_objects: dict[str, QShortcut] = {}
        self._register_shortcuts()

        # Cada página é montada na primeira vez que é usada (abre mais rápido).
        self.pages = LazyPages(self._build_page)

        self._history: list[str] = []
        self._path_task: BackgroundTask | None = None
        self.setAcceptDrops(True)
        self._minimized_for_game = False
        context.sessions.session_started.connect(self._on_session_started)
        context.sessions.session_ended.connect(self._on_session_ended)
        context.sessions.launch_failed.connect(self._on_launch_failed)

        self._apply_animation_setting(context.settings.get("ui.animations"))
        set_pin_color(context.settings.get("ui.pin_color"))
        context.settings.subscribe(self._on_setting_changed)
        self._restore_geometry()
        self.gamepad = GamepadNavigator(self, context.controllers, context.settings)
        self.tray = TrayController(self)
        self.apply_cover_memory()

        start_page = context.settings.get("window.last_page")
        self.navigate(start_page if start_page in self.pages else "home")

    # -------------------------------------------------------------- navegação
    def _build_page(self, page_id: str) -> Page:
        page = PAGE_BY_ID[page_id](self.context, self)
        self.stack.addWidget(page)
        if self.findChildren(CoverCache):
            self.apply_cover_memory()
        log.debug("Página montada: %s", page_id)
        return page

    @property
    def current_page_id(self) -> str:
        widget = self.stack.currentWidget()
        return widget.page_id if isinstance(widget, Page) else ""

    def navigate(self, page_id: str, *, remember: bool = True) -> None:
        page = self.pages.get(page_id)
        if page is None:
            log.warning("Página desconhecida: %s", page_id)
            return
        current = self.current_page_id
        if current and current != page_id and current in self.pages:
            self.pages[current].on_leave()
        if remember and current and current != page_id:
            self._history = (self._history + [current])[-20:]
        if page_id in TRANSIENT_PAGES:
            # Mantém destacado no menu a página de onde o usuário veio.
            origin = next((p for p in reversed(self._history) if p not in TRANSIENT_PAGES), "library")
            self.sidebar.set_current(origin)
        else:
            self.sidebar.set_current(page_id)
            self.context.settings.set("window.last_page", page_id)
        self.stack.show_widget(page)
        page.on_shown()

    def go_back(self) -> None:
        """Volta para a página anterior (Esc / Alt+←)."""
        while self._history:
            previous = self._history.pop()
            if previous in self.pages and previous != self.current_page_id:
                self.navigate(previous, remember=False)
                return
        if self.current_page_id in TRANSIENT_PAGES:
            self.navigate("library", remember=False)

    def show_game(self, game_id: int) -> None:
        details: GameDetailsPage = self.pages["details"]  # type: ignore[assignment]
        if details.load(game_id):
            self.navigate("details")
        else:
            self.toasts.show("Este jogo não existe mais na biblioteca.", "error")

    # ------------------------------------------------------------------ jogar
    def _on_launch_failed(self, game_id: int, message: str) -> None:
        game = self.context.library.get(game_id)
        title = game.title if game else "o jogo"
        self.notify(f"Não foi possível abrir “{title}”: {message}", "error", 12000, system=True)

    def play_game(self, game_id: int) -> bool:
        """Abre o jogo, mostrando avisos e erros. Retorna True se abriu."""
        sessions = self.context.sessions
        game = self.context.library.get(game_id)
        if game is None:
            self.toasts.show("Este jogo não existe mais na biblioteca.", "error")
            return False
        if sessions.is_running(game_id):
            self.toasts.show(f"“{game.title}” já está em execução.", "info")
            return False
        if game.source == "minecraft_java":
            self._ask_minecraft_preselect()
        try:
            result = sessions.launch(game_id)
        except LaunchError as exc:
            log.warning("Falha ao iniciar %s: %s", game.title, exc)
            confirm.error(self, f"Não foi possível iniciar “{game.title}”.", str(exc))
            return False
        profile_note = self._profile_note(game_id)
        notice = getattr(result, "notice", None)
        if notice:
            # Minecraft Java: o launcher abre e o usuário confirma em “Jogar”.
            self.toasts.show(f"Abrindo o Minecraft Launcher. {notice}{profile_note}", "info", 9000)
        elif result.tracked:
            self.toasts.show(f"Iniciando “{game.title}”…{profile_note}", "success",
                             7000 if profile_note else 4000)
        else:
            self.toasts.show(
                f"“{game.title}” foi aberto. O tempo de jogo não pode ser medido para este jogo; "
                "informe o processo do jogo nas opções dele para medir." + profile_note,
                "info", timeout_ms=7000,
            )
        return True

    def toggle_pin(self, game_id: int) -> None:
        """Fixa ou desafixa um jogo/instância no topo (botão do cartão e menus)."""
        game = self.context.library.get(game_id)
        if game is None:
            return
        self.context.library.set_pinned([game_id], not game.is_pinned)
        self.toasts.show(f"“{game.title}” foi desafixado." if game.is_pinned else
                         f"“{game.title}” foi fixado no topo.", "info", 2500)

    def _ask_minecraft_preselect(self) -> None:
        """Na primeira vez em que uma instalação Java é aberta, pergunta se ela
        pode ficar pré-selecionada no Minecraft Launcher."""
        from nexus_play.core.minecraft import PRESELECT_SETTING
        from nexus_play.ui.pages.minecraft import ask_java_preselect

        settings = self.context.settings
        if settings.get(PRESELECT_SETTING) is not None:
            return
        ask_java_preselect(self, settings)
        if self.pages.is_built("minecraft"):
            self.pages["minecraft"].sync_preselect_check()

    def _profile_note(self, game_id: int) -> str:
        """Lembrete do perfil de controle associado ao jogo (exibido ao jogar)."""
        try:
            profile = self.context.profiles.game_profile(game_id)
        except Exception:
            log.exception("Falha ao ler o perfil de controle do jogo")
            return ""
        if profile is None:
            return ""
        from nexus_play.controllers.profiles import describe_mappings
        changes = describe_mappings(profile)
        detail = f" ({', '.join(changes[:3])}{'…' if len(changes) > 3 else ''})" if changes else ""
        return f" Perfil de controle: {profile.name}{detail}."

    def _on_session_started(self, _game_id: int) -> None:
        if self.context.settings.get("performance.lower_priority"):
            self.priority.lower()
        if self.context.settings.get("launch.minimize_on_play") and not self.isMinimized():
            self._minimized_for_game = True
            self.showMinimized()

    def _on_session_ended(self, game_id: int, seconds: int, reason: str) -> None:
        game = self.context.library.get(game_id)
        title = game.title if game else "O jogo"
        if not self.context.sessions.running_game_ids():
            self.priority.restore()
        if reason == "crash":
            self.notify(f"“{title}” fechou com erro. Veja os detalhes na página do jogo.", "error", 7000,
                        system=True)
        elif seconds > 0:
            self.notify(f"Você jogou “{title}” por {format_duration(seconds)}.", "success", 6000, system=True)
        if self._minimized_for_game and not self.context.sessions.running_game_ids():
            self._minimized_for_game = False
            self.bring_to_front()

    # ---------------------------------------------------------------- atalhos
    def _register_shortcuts(self) -> None:
        callbacks = {
            "game.add": self.add_game,
            "fullscreen": self._toggle_fullscreen,
            "back": self.go_back,
            "import": self.open_import,
            "scan": lambda: self.open_import(watched=True),
        }
        for item in NAV_ITEMS + FOOTER_ITEMS:
            callbacks[f"page.{item.page_id}"] = lambda pid=item.page_id: self.navigate(pid)
        for action in shortcut_defs.GLOBAL_ACTIONS:
            shortcut = QShortcut(self)
            shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
            shortcut.activated.connect(callbacks[action.id])
            self._shortcut_objects[action.id] = shortcut
        self.apply_shortcuts()

    def apply_shortcuts(self) -> None:
        """Aplica os atalhos (padrão ou personalizados em Configurações)."""
        keys = shortcut_defs.effective(self.context.settings.get("shortcuts.custom"))
        for action_id, shortcut in self._shortcut_objects.items():
            shortcut.setKey(QKeySequence(keys[action_id]))
            shortcut.setEnabled(bool(keys[action_id]))
        for item in NAV_ITEMS + FOOTER_ITEMS:
            button = self.sidebar.button(item.page_id)
            current = keys.get(f"page.{item.page_id}")
            if button is not None:
                button.setToolTip(item.label + (f"  ({shortcut_defs.native_text(current)})" if current else ""))

    def shortcut_keys(self, action_id: str) -> str:
        return self._shortcut_objects[action_id].key().toString(QKeySequence.SequenceFormat.PortableText)

    # -------------------------------------------------------------- importar
    def open_import(self, paths: list[str] | None = None, watched: bool = False, *,
                    roms: tuple | None = None) -> int:
        """Abre o assistente de importação. Retorna quantos jogos entraram.
        ``roms`` = (plataforma, pasta): procura os jogos de um emulador."""
        dialog = ImportDialog(self.context, self)
        if roms is not None:
            dialog.scan_roms(*roms)
        elif paths:
            dialog.scan_paths(paths)
        elif watched:
            dialog.scan_watched()
        dialog.exec()
        added = (len(dialog.report.added) if dialog.report else 0) + dialog.flashpoint_added
        if added:
            self.navigate("library")
            self.toasts.show(
                f"{added} jogo{'s' if added != 1 else ''} adicionado{'s' if added != 1 else ''} à biblioteca.",
                "success",
            )
        return added

    def open_flashpoint_browser(self, scope: int = 0) -> int:
        """Abre o Flashpoint (0 = biblioteca principal, 1 = curations).
        Retorna quantos jogos entraram."""
        dialog = FlashpointDialog(self.context, self, scope=scope)
        dialog.exec()
        report = dialog.report
        added = len(report.added) if report else 0
        if added:
            self.toasts.show(
                f"{added} jogo{'s' if added != 1 else ''} do Flashpoint adicionado{'s' if added != 1 else ''} "
                "à biblioteca.", "success")
        elif report and report.skipped:
            self.toasts.show("Os jogos escolhidos já estavam na biblioteca.", "info")
        return added

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        event.acceptProposedAction()
        self.handle_dropped(paths)

    def handle_dropped(self, paths: list[str]) -> None:
        paths = [p for p in paths if p]
        if not paths:
            return
        single = Path(paths[0])
        if len(paths) == 1 and single.is_file() and single.suffix.casefold() in SINGLE_FILE_TYPES:
            self.navigate("library")
            self.pages["library"].add_game(str(single))
        else:
            self.open_import(paths)

    # ------------------------------------------------------ verificar caminhos
    def check_all_paths(self, notify: bool = True) -> None:
        """Confere em segundo plano se os arquivos e pastas dos jogos existem."""
        if self._path_task is not None and self._path_task.running:
            return
        games = self.context.library.query_all_for_import()
        flashpoint = self.context.flashpoint

        def work(cancel, progress):
            statuses = check_paths(games, cancel)
            statuses.update(flashpoint.install_statuses(games))
            return statuses

        task = BackgroundTask(work, self)
        task.finished.connect(lambda result, n=notify: self._on_paths_checked(result, n))
        self._path_task = task.start()

    def _on_paths_checked(self, statuses, notify: bool) -> None:
        self._path_task = None
        if isinstance(statuses, BaseException):
            if notify:
                self.toasts.show(f"Não foi possível verificar os caminhos: {statuses}", "error")
            return
        self.context.library.apply_install_statuses(statuses)
        problems = sum(1 for s in statuses.values() if s in ("missing", "not_installed"))
        if problems:
            self.toasts.show(
                f"{problems} jogo{'s' if problems != 1 else ''} com arquivo não encontrado ou desinstalado. "
                "Use “Exibir: Caminho inválido” na Biblioteca para ver.", "warning", 7000)
        elif notify:
            self.toasts.show(f"Todos os {len(statuses)} jogos foram verificados. Nenhum problema.", "success")

    def run_startup_tasks(self) -> None:
        settings = self.context.settings
        limit = int(settings.get("performance.thumb_cache_mb")) * 1024 * 1024
        thumbs = self.context.paths.thumbs
        self._prune_task = BackgroundTask(lambda cancel, progress: prune_thumbnails(thumbs, limit), self).start()
        if settings.get("library.check_paths_on_startup") and self.context.library.count():
            self.check_all_paths(notify=False)
        if settings.get("scan.on_startup") and self.context.importer.folders.list_watched():
            self._startup_scan()

    def _startup_scan(self) -> None:
        importer = self.context.importer
        task = BackgroundTask(lambda cancel, progress: importer.scan_watched(cancel=cancel), self)

        def done(result) -> None:
            if isinstance(result, BaseException):
                return
            candidates, _errors = result
            new = [c for c in importer.classify(candidates) if c.is_new]
            if new:
                self.toasts.show(
                    f"{len(new)} jogo{'s' if len(new) != 1 else ''} novo{'s' if len(new) != 1 else ''} "
                    "nas suas pastas. Pressione F5 para revisar e importar.", "info", 9000)

        task.finished.connect(done)
        self._scan_task = task.start()

    def add_game(self) -> None:
        self.navigate("library")
        self.pages["library"].add_game()

    def shortcut_descriptions(self) -> list[tuple[str, str]]:
        keys = shortcut_defs.effective(self.context.settings.get("shortcuts.custom"))
        result = [(shortcut_defs.native_text(keys[a.id]), a.description) for a in shortcut_defs.GLOBAL_ACTIONS]
        return result + list(shortcut_defs.PAGE_SHORTCUTS)

    def _toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    # ------------------------------------------------------- responsividade
    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.sidebar.set_compact(self.width() < COMPACT_BREAKPOINT)

    # ---------------------------------------------------------- preferências
    def _on_setting_changed(self, key: str, value) -> None:
        if key == "ui.animations":
            self._apply_animation_setting(value)
        elif key in ("ui.theme", "ui.accent_color"):
            self.apply_appearance()
        elif key == "ui.pin_color":
            set_pin_color(value)
            if self.pages.is_built("minecraft"):
                self.pages["minecraft"].on_pin_color_changed()
        elif key == "shortcuts.custom":
            self.apply_shortcuts()
        elif key == "tray.enabled":
            self.tray.apply_setting()
        elif key == "performance.cover_memory":
            self.apply_cover_memory()
        elif key == "performance.lower_priority":
            if value and self.context.sessions.running_game_ids():
                self.priority.lower()
            elif not value:
                self.priority.restore()

    def apply_appearance(self) -> None:
        """Aplica tema e cor de destaque na hora, em toda a interface aberta."""
        settings = self.context.settings
        palette = build_palette(settings.get("ui.theme"), settings.get("ui.accent_color"))
        app = QApplication.instance()
        if app is not None:
            change_theme(app, palette)
        style_title_bar(self, palette.sidebar)
        for page in self.pages.built():
            try:
                page.on_theme_changed()
            except Exception:  # noqa: BLE001 - uma página com erro não impede as outras
                log.exception("Falha ao atualizar o tema da página %s", page.page_id)
        log.info("Tema aplicado: %s (destaque %s)", palette.name, palette.accent)

    def apply_cover_memory(self) -> None:
        limit = COVER_MEMORY.get(self.context.settings.get("performance.cover_memory"), COVER_MEMORY["normal"])
        for cache in self.findChildren(CoverCache):
            cache.set_limit(limit)

    # ------------------------------------------------------------ notificações
    def window_in_view(self) -> bool:
        return self.isVisible() and not self.isMinimized() and self.isActiveWindow()

    def notify(self, message: str, kind: str = "info", timeout_ms: int = 4000, *, system: bool = False) -> None:
        """Aviso dentro do app; com ``system``, também pelo Windows quando a
        janela não está à vista (minimizada, na bandeja ou atrás de um jogo)."""
        self.toasts.show(message, kind, timeout_ms)
        if system and not self.window_in_view():
            self.tray.notify(APP_DISPLAY_NAME, message, kind)

    def handle_instance_message(self, message: str) -> None:
        """Mensagem de outra execução do Nexus Play (atalho de jogo, segunda janela)."""
        if message.startswith("launch:"):
            try:
                game_id = int(message.split(":", 1)[1])
            except ValueError:
                return
            self.play_game(game_id)
            return
        self.bring_to_front()

    # ---------------------------------------------------------- encerramento
    def request_quit(self) -> None:
        """Fecha o Nexus Play de verdade (menu da bandeja)."""
        self._quitting = True
        if not self.close():
            self._quitting = False

    def request_restart(self) -> bool:
        """Fecha e abre o Nexus Play de novo (o app.py faz a nova abertura)."""
        self.restart_requested = True
        self._quitting = True
        if not self.close():
            self.restart_requested = False
            self._quitting = False
            return False
        return True

    def _apply_animation_setting(self, enabled: bool) -> None:
        self.stack.animations_enabled = bool(enabled)
        self.sidebar.animations_enabled = bool(enabled)

    def _restore_geometry(self) -> None:
        encoded = self.context.settings.get("window.geometry")
        if not encoded:
            return
        try:
            self.restoreGeometry(QByteArray.fromBase64(encoded.encode("ascii")))
        except (ValueError, UnicodeError):
            log.warning("Geometria salva inválida; usando padrão")

    def save_state(self) -> None:
        geometry = bytes(self.saveGeometry().toBase64()).decode("ascii")
        self.context.settings.set("window.geometry", geometry)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        style_title_bar(self, current_palette().sidebar)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if (not self._quitting and self.context.settings.get("tray.close_to_tray") and self.tray.visible):
            event.ignore()
            self.hide()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self.tray.notify(APP_DISPLAY_NAME, "O Nexus Play continua aberto na bandeja. Para fechar, use "
                                 "“Sair do Nexus Play” no ícone da bandeja.")
            return
        running = self.context.sessions.running_titles()
        if running:
            names = ", ".join(f"“{t}”" for t in running)
            if not confirm.ask(
                self, f"{names} {'está' if len(running) == 1 else 'estão'} em execução.",
                "O jogo continuará aberto, mas o Nexus Play deixará de contar o tempo de jogo a partir "
                "de agora. O tempo jogado até aqui fica salvo.",
                confirm_text="Fechar o Nexus Play", cancel_text="Continuar aberto",
            ):
                event.ignore()
                return
        try:
            self.save_state()
        except Exception:  # salvar a janela nunca pode impedir o fechamento
            log.exception("Falha ao salvar estado da janela")
        self.priority.restore()
        self.tray.shutdown()
        super().closeEvent(event)
        self.closed.emit()

    def bring_to_front(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
