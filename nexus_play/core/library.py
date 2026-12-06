"""Serviço da biblioteca: regras de negócio sobre jogos e categorias.

A interface usa apenas este serviço (nunca os repositórios diretamente) e é
avisada de mudanças pelos sinais ``games_changed`` e ``categories_changed``.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Iterable, Iterator

from PySide6.QtCore import QObject, Signal

from nexus_play.core.models import Category, Game, GameQuery, Platform
from nexus_play.core.validation import compute_install_status, validate_game
from nexus_play.data.assets import AssetError, AssetStore, extract_file_icon
from nexus_play.data.database import Database
from nexus_play.data.repositories.categories import CategoryRepository
from nexus_play.data.repositories.games import GameRepository
from nexus_play.data.repositories.platforms import PlatformRepository

log = logging.getLogger("nexus.library")


class _Keep:
    def __repr__(self) -> str:
        return "KEEP"


KEEP = _Keep()      # manter a imagem atual
REMOVE = "remove"   # remover a imagem atual


class LibraryError(Exception):
    """Erro com mensagem pronta para o usuário."""


class LibraryService(QObject):
    games_changed = Signal()
    categories_changed = Signal()
    platforms_changed = Signal()

    def __init__(self, db: Database, assets: AssetStore) -> None:
        super().__init__()
        self.db = db
        self.assets = assets
        self.games = GameRepository(db)
        self.categories = CategoryRepository(db)
        self.platforms = PlatformRepository(db)
        rebuilt = self.games.rebuild_search_text(only_missing=True)
        if rebuilt:
            log.info("Índice de busca atualizado para %d jogos", rebuilt)

    # ---------------------------------------------------------------- consultas
    def query(self, query: GameQuery | None = None) -> list[Game]:
        return self.games.list(query)

    def get(self, game_id: int) -> Game | None:
        return self.games.get(game_id)

    def count(self) -> int:
        return self.games.count()

    def count_library(self) -> int:
        """Jogos da biblioteca principal (sem as instalações/instâncias do Minecraft)."""
        return self.games.count(include_minecraft=False)

    def list_categories(self) -> list[Category]:
        return self.categories.list()

    def list_platforms(self) -> list[Platform]:
        return self.platforms.list()

    def list_players(self) -> list[Platform]:
        """Emuladores e players configurados."""
        return self.platforms.list_players()

    def save_player(self, platform: Platform) -> Platform:
        """Cria ou atualiza um emulador/player. Levanta ``LibraryError``."""
        from nexus_play.core.emulators import EmulatorError, format_extensions, parse_extensions, validate_platform

        try:
            validate_platform(platform)
            platform.extensions = format_extensions(parse_extensions(platform.extensions)) or None
            platform.working_dir = (platform.working_dir or "").strip() or None
            saved = self.platforms.save_player(platform)
        except (EmulatorError, ValueError) as exc:
            raise LibraryError(str(exc)) from exc
        log.info("Emulador/player salvo: %s (%s)", saved.name, saved.executable)
        self.platforms_changed.emit()
        self.games_changed.emit()     # nome da plataforma aparece nos jogos
        return saved

    def remove_platform(self, platform_id: int) -> None:
        """Remove a plataforma; os jogos dela continuam na biblioteca, sem plataforma."""
        try:
            self.platforms.delete(platform_id)
        except ValueError as exc:
            raise LibraryError(str(exc)) from exc
        log.info("Plataforma removida: %s", platform_id)
        self.platforms_changed.emit()
        self.games_changed.emit()

    def list_genres(self) -> list[str]:
        return self.games.used_genres()

    def query_all_for_import(self) -> list[Game]:
        return self.games.list_all()

    @contextmanager
    def batch(self) -> Iterator[None]:
        """Agrupa várias alterações: a interface é avisada uma vez só, no fim."""
        previous = self.signalsBlocked()
        self.blockSignals(True)
        try:
            yield
        finally:
            self.blockSignals(previous)
            if not previous:
                self.games_changed.emit()
                self.categories_changed.emit()

    def apply_install_statuses(self, statuses: dict[int, str]) -> int:
        """Grava o resultado de uma verificação de caminhos. Retorna quantos mudaram."""
        changed = self.games.set_install_statuses(statuses)
        if changed:
            self.games_changed.emit()
        return changed

    def duplicates_of(self, game: Game) -> list[Game]:
        if not game.launch_target:
            return []
        return self.games.find_by_target(game.launch_target, exclude_id=game.id)

    # ---------------------------------------------------------------- escrita
    def _resolve_platform(self, game: Game, platform_name: str | None) -> None:
        if platform_name is not None:
            name = platform_name.strip()
            game.platform_id = self.platforms.get_or_create(name).id if name else None
        elif game.platform_id is None:
            default = self.platforms.default_for_launch_type(game.launch_type)
            game.platform_id = default.id if default else None

    def _apply_image(self, game: Game, attr: str, kind: str, change) -> tuple[str | None, str | None]:
        """Aplica a troca de imagem. Retorna (arquivo antigo a apagar se a
        gravação der certo, arquivo novo a apagar se ela falhar)."""
        if change is KEEP:
            return None, None
        old = getattr(game, attr)
        if change is None or change == REMOVE:
            setattr(game, attr, None)
            return old, None
        try:
            new = self.assets.import_image(change, kind, game.id)
        except AssetError as exc:
            raise LibraryError(str(exc)) from exc
        setattr(game, attr, new)
        return old, new

    def save_game(
        self,
        game: Game,
        *,
        platform_name: str | None = None,
        cover=KEEP,
        background=KEEP,
        extract_icon: bool = True,
    ) -> Game:
        """Cria ou atualiza um jogo, com validação e imagens."""
        result = validate_game(game, check_files=False)
        if not result.ok:
            raise LibraryError(next(iter(result.errors.values())))
        self._resolve_platform(game, platform_name)
        game.install_status = compute_install_status(game)
        is_new = game.id is None

        stale: list[str] = []
        new_files: list[str] = []
        try:
            for attr, kind, change in (("cover_path", "cover", cover),
                                       ("background_path", "background", background)):
                old, new = self._apply_image(game, attr, kind, change)
                if old:
                    stale.append(old)
                if new:
                    new_files.append(new)
            if extract_icon and not game.icon_path and game.launch_type == "executable":
                image = extract_file_icon(game.launch_target)
                if not image.isNull():
                    game.icon_path = self.assets.save_image(image, "icon", game.id)
                    new_files.append(game.icon_path)
            saved = self.games.add(game) if is_new else self.games.update(game)
        except Exception:
            for rel in new_files:  # desfaz cópias de imagens de uma gravação que falhou
                self.assets.delete(rel)
            raise
        for rel in stale:
            self.assets.delete(rel)
        log.info("Jogo %s: %s (id %s)", "adicionado" if is_new else "atualizado", saved.title, saved.id)
        self.games_changed.emit()
        if game.category_ids:
            self.categories_changed.emit()
        return saved

    def remove_games(self, ids: Iterable[int]) -> list[Game]:
        """Remove da biblioteca. Os arquivos do jogo no disco não são tocados;
        apenas as imagens copiadas pelo Nexus Play são apagadas."""
        removed = self.games.delete(ids)
        for game in removed:
            for rel in (game.cover_path, game.background_path, game.icon_path):
                self.assets.delete(rel)
        if removed:
            log.info("Removidos da biblioteca: %s", ", ".join(g.title for g in removed))
            self.games_changed.emit()
            self.categories_changed.emit()
        return removed

    def set_favorite(self, ids: Iterable[int], value: bool) -> None:
        self.games.set_flag(ids, "is_favorite", value)
        self.games_changed.emit()

    def set_pinned(self, ids: Iterable[int], value: bool) -> None:
        """Fixa ou desafixa jogos no topo (não muda mais nada no jogo)."""
        self.games.set_pinned(ids, value)
        self.games_changed.emit()

    def set_hidden(self, ids: Iterable[int], value: bool) -> None:
        self.games.set_flag(ids, "is_hidden", value)
        self.games_changed.emit()
        self.categories_changed.emit()

    def refresh_install_status(self, game_id: int) -> str:
        game = self.games.get(game_id)
        if game is None:
            raise LibraryError("O jogo não existe mais na biblioteca.")
        status = compute_install_status(game)
        self.games.set_install_status(game_id, status)
        if status != game.install_status:
            self.games_changed.emit()
        return status

    # --------------------------------------------------------------- categorias
    def add_category(self, name: str, color: str | None = None) -> Category:
        category = self.categories.add(name, color)
        self.categories_changed.emit()
        return category

    def update_category(self, category_id: int, name: str, color: str | None) -> Category:
        category = self.categories.update(category_id, name, color)
        self.categories_changed.emit()
        return category

    def delete_category(self, category_id: int) -> None:
        self.categories.delete(category_id)
        self.categories_changed.emit()
        self.games_changed.emit()

    def move_category(self, category_id: int, offset: int) -> None:
        self.categories.move(category_id, offset)
        self.categories_changed.emit()

    def set_category_membership(self, ids: Iterable[int], category_id: int, member: bool) -> None:
        self.games.set_category_membership(ids, category_id, member)
        self.games_changed.emit()
        self.categories_changed.emit()


def check_paths(games: list[Game], cancel=None, progress=None) -> dict[int, str]:
    """Calcula a situação de cada jogo (arquivo/pasta existe?). Só lê o
    disco; pode rodar fora da thread principal."""
    statuses: dict[int, str] = {}
    for i, game in enumerate(games):
        if cancel is not None and cancel.is_set():
            break
        if progress is not None and i % 50 == 0:
            progress(i, len(games))
        if game.id is not None:
            statuses[game.id] = compute_install_status(game)
    return statuses
