"""Serviço do Flashpoint: instalação configurada, catálogo e adição de jogos
à biblioteca do Nexus Play (os jogos continuam sendo abertos pelo Launcher
oficial do Flashpoint)."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Callable, Iterable

from nexus_play.core.library import LibraryError, LibraryService
from nexus_play.core.models import Game
from nexus_play.core.launcher import CURATION_SOURCE
from nexus_play.core.settings import SettingsService
from nexus_play.data.assets import AssetError
from nexus_play.integrations import flashpoint as fp
from nexus_play.integrations import flashpoint_curations as fc

log = logging.getLogger("nexus.flashpoint")

SOURCE = "flashpoint"
PLATFORM_NAME = "Flashpoint"
PLATFORM_KIND = "flashpoint"
CURATION_PLATFORM_NAME = "Flashpoint (curations)"
SETTING_PATH = "flashpoint.path"
MAX_GENRES = 6
MAX_TEXT = 20_000


@dataclass
class FlashpointAddReport:
    added: list[Game] = field(default_factory=list)
    skipped: int = 0                     # já estavam na biblioteca
    errors: list[str] = field(default_factory=list)


def game_from_flashpoint(item: fp.FPGame) -> Game:
    year = item.year
    return Game(
        title=item.title.strip()[:200] or item.id,
        launch_type="flashpoint",
        launch_target=item.id,
        source=SOURCE,
        external_id=item.id,
        developer=(item.developer or "").strip()[:200] or None,
        publisher=(item.publisher or "").strip()[:200] or None,
        release_date=(item.release_date[:10] if len(item.release_date or "") >= 10 else year) or None,
        description=(item.description or "").strip()[:MAX_TEXT] or None,
        genres=[t[:60] for t in item.tags[:MAX_GENRES]],
    )


def game_from_curation(cur: fc.Curation) -> Game:
    year = cur.year
    return Game(
        title=cur.title.strip()[:200] or cur.folder,
        launch_type="flashpoint",
        launch_target=cur.folder,
        source=CURATION_SOURCE,
        external_id=cur.folder,
        developer=cur.developer[:200] or None,
        publisher=cur.publisher[:200] or None,
        release_date=(cur.release_date[:10] if len(cur.release_date) >= 10 else year) or None,
        description=cur.description[:MAX_TEXT] or None,
        notes=("Notas da curation:\n" + cur.notes)[:MAX_TEXT] if cur.notes else None,
        genres=[t[:60] for t in cur.tags[:MAX_GENRES]],
    )


class FlashpointService:
    def __init__(self, settings: SettingsService, library: LibraryService) -> None:
        self.settings = settings
        self.library = library
        self._lock = threading.Lock()
        self._install: fp.FlashpointInstall | None = None
        self._catalog: fp.FlashpointCatalog | None = None
        self._detected = False
        self.last_error: str | None = None

    # ----------------------------------------------------------- instalação
    @property
    def configured_path(self) -> str | None:
        value = self.settings.get(SETTING_PATH)
        return str(value) if value else None

    def install(self) -> fp.FlashpointInstall | None:
        """Instalação atual (detectada uma vez e guardada)."""
        with self._lock:
            if not self._detected:
                self._detect_locked()
            return self._install

    def _detect_locked(self) -> None:
        self._close_catalog_locked()
        self.last_error = None
        configured = self.configured_path
        if configured:
            try:
                self._install = fp.load_install(configured)
            except fp.FlashpointError as exc:
                self._install = None
                self.last_error = str(exc)
        else:
            self._install = fp.detect()
        self._detected = True
        if self._install:
            log.info("Flashpoint: %s (%s)", self._install.root, self._install.version)

    def refresh(self) -> fp.FlashpointInstall | None:
        with self._lock:
            self._detect_locked()
            return self._install

    def set_path(self, path: str) -> fp.FlashpointInstall:
        """Usa a pasta escolhida pelo usuário. Levanta ``FlashpointError``."""
        install = fp.load_install(path)
        fp.FlashpointCatalog(install).open().close()   # garante que o catálogo é legível
        self.settings.set(SETTING_PATH, str(install.root))
        self.refresh()
        return install

    def use_automatic(self) -> fp.FlashpointInstall | None:
        self.settings.set(SETTING_PATH, None)
        return self.refresh()

    def open_launcher(self, game_id: str | None = None) -> None:
        """Abre o Flashpoint Launcher (mostrando o jogo, se informado).
        Levanta ``FlashpointError``."""
        from nexus_play.integrations.shell import ShellError, shell_execute

        install = self.install()
        if install is None or not install.launcher.is_file():
            raise fp.FlashpointError(self.last_error or "O Flashpoint não foi encontrado neste computador.")
        params = None
        if game_id:
            if not fp.is_game_id(game_id):
                raise fp.FlashpointError("Identificador de jogo do Flashpoint inválido.")
            params = f'"{fp.open_url(game_id)}"'
        try:
            shell_execute(str(install.launcher), params, str(install.launcher.parent))
        except ShellError as exc:
            raise fp.FlashpointError(exc.message) from exc

    # -------------------------------------------------------------- catálogo
    def catalog(self) -> fp.FlashpointCatalog:
        """Catálogo aberto em modo somente leitura. Levanta ``FlashpointError``."""
        install = self.install()
        with self._lock:
            if install is None:
                raise fp.FlashpointError(self.last_error or "O Flashpoint não foi encontrado neste computador.")
            if self._catalog is None:
                self._catalog = fp.FlashpointCatalog(install).open()
            return self._catalog

    def _close_catalog_locked(self) -> None:
        if self._catalog is not None:
            self._catalog.close()
            self._catalog = None

    def close(self) -> None:
        with self._lock:
            self._close_catalog_locked()

    # ------------------------------------------------------------ biblioteca
    def library_ids(self) -> dict[str, int]:
        """ID do Flashpoint (biblioteca principal) -> ID do jogo no Nexus Play."""
        return self.library.games.external_ids(SOURCE)

    def add_games(self, items: Iterable[fp.FPGame],
                  progress: Callable[[int, str], bool] | None = None) -> FlashpointAddReport:
        """Adiciona à biblioteca (pula os que já estão). ``progress`` pode
        devolver False para interromper."""
        report = FlashpointAddReport()
        existing = self.library_ids()
        catalog = self._catalog
        chosen = []
        for item in items:
            if item.id in existing:
                report.skipped += 1
            else:
                chosen.append(item)
                existing[item.id] = -1
        if not chosen:
            return report
        platform_id = self.library.platforms.get_or_create(PLATFORM_NAME, PLATFORM_KIND).id
        with self.library.batch():
            for i, item in enumerate(chosen):
                if progress is not None and progress(i, item.title) is False:
                    break
                game = game_from_flashpoint(item)
                game.platform_id = platform_id
                cover = background = None
                if catalog is not None:
                    cover, background = catalog.image_paths(item.id)
                try:
                    saved = self._save_with_images(game, cover, background)
                except (LibraryError, ValueError, OSError) as exc:
                    report.errors.append(f"{item.title}: {exc}")
                    continue
                except Exception as exc:  # noqa: BLE001 - um item com problema não interrompe os demais
                    log.exception("Falha ao adicionar %s", item.title)
                    report.errors.append(f"{item.title}: {exc}")
                    continue
                report.added.append(saved)
            if report.added and catalog is not None:
                available = catalog.install.launcher.is_file()
                self.library.apply_install_statuses(
                    {g.id: "installed" if available else "not_installed" for g in report.added})
        log.info("Flashpoint: %d adicionados, %d já existiam, %d erros",
                 len(report.added), report.skipped, len(report.errors))
        return report

    def _save_with_images(self, game: Game, cover: str | None, background: str | None) -> Game:
        """Salva com as imagens; se uma imagem estiver corrompida, salva sem ela."""
        try:
            return self.library.save_game(game, cover=_readable(cover), background=_readable(background),
                                          extract_icon=False)
        except (AssetError, LibraryError):
            if not (cover or background):
                raise
            log.warning("Imagem ilegível em %s; adicionando sem imagens", game.title)
            return self.library.save_game(game, cover=None, background=None, extract_icon=False)

    def install_statuses(self, games: Iterable[Game]) -> dict[int, str]:
        """Jogos do Flashpoint ficam disponíveis enquanto o Flashpoint existir;
        curations, enquanto a pasta delas estiver na aba Curar."""
        install = self.install()
        available = install is not None and install.launcher.is_file()
        result: dict[int, str] = {}
        for g in games:
            if g.launch_type != "flashpoint" or g.id is None:
                continue
            ok = available
            if ok and g.source == CURATION_SOURCE:
                ok = fc.is_curation_key(g.launch_target) and (fc.working_dir(install) / g.launch_target).is_dir()
            result[g.id] = "installed" if ok else "not_installed"
        return result

    # ------------------------------------------------------------- curations
    def curations(self) -> list[fc.Curation]:
        """Curations da aba Curar (somente leitura). Levanta ``FlashpointError``."""
        install = self.install()
        if install is None:
            raise fp.FlashpointError(self.last_error or "O Flashpoint não foi encontrado neste computador.")
        return fc.list_curations(install)

    def curation_ids(self) -> dict[str, int]:
        """Pasta da curation -> ID do jogo no Nexus Play."""
        return self.library.games.external_ids(CURATION_SOURCE)

    def add_curations(self, items: Iterable[fc.Curation],
                      progress: Callable[[int, str], bool] | None = None) -> FlashpointAddReport:
        """Adiciona curations à biblioteca. Pula as que já estão (pela pasta) e as
        já publicadas e adicionadas da biblioteca principal (pelo UUID)."""
        report = FlashpointAddReport()
        existing = self.curation_ids()
        published = self.library_ids()
        chosen = []
        for cur in items:
            if cur.folder in existing or (cur.uuid and cur.uuid in published):
                report.skipped += 1
            else:
                chosen.append(cur)
                existing[cur.folder] = -1
        if not chosen:
            return report
        platform_id = self.library.platforms.get_or_create(CURATION_PLATFORM_NAME, PLATFORM_KIND).id
        with self.library.batch():
            for i, cur in enumerate(chosen):
                if progress is not None and progress(i, cur.title) is False:
                    break
                game = game_from_curation(cur)
                game.platform_id = platform_id
                try:
                    saved = self._save_with_images(game, cur.logo, cur.screenshot)
                except (LibraryError, ValueError, OSError) as exc:
                    report.errors.append(f"{cur.title}: {exc}")
                    continue
                except Exception as exc:  # noqa: BLE001
                    log.exception("Falha ao adicionar a curation %s", cur.folder)
                    report.errors.append(f"{cur.title}: {exc}")
                    continue
                report.added.append(saved)
            if report.added:
                self.library.apply_install_statuses(self.install_statuses(report.added))
        log.info("Curations: %d adicionadas, %d já existiam, %d erros",
                 len(report.added), report.skipped, len(report.errors))
        return report

    def open_curate_tab(self) -> None:
        """Abre o Flashpoint Launcher (a aba Curar é escolhida pelo usuário)."""
        self.open_launcher()


def _readable(path: str | None) -> str | None:
    if not path:
        return None
    from PySide6.QtGui import QImageReader

    return path if QImageReader(path).canRead() else None
