"""Importação de jogos: transforma o que foi encontrado (pastas, arquivos,
lojas) em sugestões, marca o que já está na biblioteca ou foi ignorado, e
adiciona à biblioteca só o que o usuário confirmar na revisão."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from nexus_play.core.library import LibraryError, LibraryService
from nexus_play.core.models import Game, Platform
from nexus_play.core.process_watch import normalize_dir
from nexus_play.core.scanner import FoundGame, scan_folder
from nexus_play.data.repositories.folders import FolderRepository
from nexus_play.integrations.stores import STORE_NAMES, StoreScan

log = logging.getLogger("nexus.importer")

STATUS_NEW = "new"
STATUS_IN_LIBRARY = "in_library"
STATUS_IGNORED = "ignored"

STORE_PLATFORM_KIND = "store"


@dataclass
class ImportCandidate:
    title: str
    launch_type: str
    launch_target: str
    source: str = "scan"                 # scan | import | steam | epic | gog
    external_id: str | None = None
    install_dir: str | None = None
    launch_args: str | None = None
    working_dir: str | None = None
    alternatives: list[str] = field(default_factory=list)
    cover: str | None = None
    background: str | None = None
    platform_name: str | None = None
    platform_kind: str = "other"
    origin: str = ""                     # texto exibido na revisão (loja ou pasta)
    status: str = STATUS_NEW
    existing_title: str | None = None
    selected: bool = True

    @property
    def is_new(self) -> bool:
        return self.status == STATUS_NEW

    def all_targets(self) -> list[str]:
        return [self.launch_target, *self.alternatives]


@dataclass
class ImportReport:
    added: list[Game] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _platform_for_file(path: str) -> tuple[str | None, str]:
    suffix = Path(path).suffix.casefold()
    if suffix in (".html", ".htm"):
        return "HTML5", "browser"
    if suffix == ".swf":
        return "Flash", "flash"
    return None, "other"   # programas: plataforma padrão "Windows"


def _readable_image(path: str | None) -> str | None:
    """Imagem utilizável, ou None (uma capa corrompida não impede a importação)."""
    if not path or not Path(path).is_file():
        return None
    from PySide6.QtGui import QImageReader

    return path if QImageReader(path).canRead() else None


def candidates_from_found(found: Iterable[FoundGame], source: str = "scan") -> list[ImportCandidate]:
    result = []
    for item in found:
        platform, kind = _platform_for_file(item.target) if item.launch_type == "file" else (None, "other")
        result.append(ImportCandidate(
            title=item.title, launch_type=item.launch_type, launch_target=item.target,
            source=source, alternatives=list(item.alternatives),
            install_dir=item.folder, platform_name=platform, platform_kind=kind,
            origin=item.folder or str(Path(item.target).parent),
        ))
    return result


def candidates_from_store(scan: StoreScan) -> list[ImportCandidate]:
    name = STORE_NAMES.get(scan.store, scan.name)
    return [
        ImportCandidate(
            title=g.title, launch_type=g.launch_type, launch_target=g.launch_target,
            source=g.store, external_id=g.external_id, install_dir=g.install_dir,
            launch_args=g.launch_args, working_dir=g.working_dir,
            cover=g.cover, background=g.background,
            platform_name=name, platform_kind=STORE_PLATFORM_KIND, origin=name,
        )
        for g in scan.games
    ]


class ImportService:
    def __init__(self, library: LibraryService, folders: FolderRepository) -> None:
        self.library = library
        self.folders = folders

    # ------------------------------------------------------------- classificar
    def classify(self, candidates: list[ImportCandidate]) -> list[ImportCandidate]:
        """Marca o que já está na biblioteca (mesmo arquivo, mesma pasta ou
        mesmo jogo da loja) e o que o usuário ignorou antes. Remove repetidos."""
        by_target: dict[str, str] = {}
        by_external: dict[tuple[str, str], str] = {}
        by_dir: dict[str, str] = {}
        for game in self.library.query_all_for_import():
            by_target[game.launch_target.casefold()] = game.title
            if game.external_id:
                by_external[(game.source, game.external_id)] = game.title
            folder = normalize_dir(game.install_dir) or (
                normalize_dir(str(Path(game.launch_target).parent)) if game.launch_type == "executable" else None)
            if folder:
                by_dir.setdefault(folder, game.title)
        ignored = self.folders.ignored()

        seen: set[str] = set()
        unique: list[ImportCandidate] = []
        for cand in candidates:
            key = (f"{cand.source}:{cand.external_id}" if cand.external_id else cand.launch_target).casefold()
            if key in seen:
                continue
            seen.add(key)
            existing = None
            if cand.external_id:
                existing = by_external.get((cand.source, cand.external_id))
            if existing is None:
                existing = next((by_target[t.casefold()] for t in cand.all_targets() if t.casefold() in by_target),
                                None)
            if existing is None and cand.install_dir:
                existing = by_dir.get(normalize_dir(cand.install_dir) or "")
            if existing is not None:
                cand.status, cand.existing_title, cand.selected = STATUS_IN_LIBRARY, existing, False
            elif cand.launch_target.casefold() in ignored or (
                    cand.external_id and f"{cand.source}:{cand.external_id}".casefold() in ignored):
                cand.status, cand.selected = STATUS_IGNORED, False
            unique.append(cand)
        return unique

    # --------------------------------------------------------------- procurar
    def scan_paths(self, paths: Iterable[str | Path], *, cancel: threading.Event | None = None,
                   progress: Callable[[int, str], None] | None = None) -> tuple[list[ImportCandidate], list[str]]:
        """Pastas e arquivos escolhidos (ou arrastados para a janela)."""
        from nexus_play.core.emulators import players_for_file

        found: list[FoundGame] = []
        errors: list[str] = []
        roms: list[ImportCandidate] = []
        players = self.library.list_players()
        for path in paths:
            if cancel and cancel.is_set():
                break
            # Arquivo com uma das extensões cadastradas num emulador/player: é jogo dele.
            if players and Path(path).is_file():
                owners = players_for_file(players, path)
                if owners:
                    roms.append(self._rom_candidate(owners[0], Path(path)))
                    continue
            result = scan_folder(path, cancel=cancel, progress=progress)
            found.extend(result.games)
            errors.extend(result.errors)
        return candidates_from_found(found, "scan") + roms, errors

    @staticmethod
    def _rom_candidate(platform: Platform, rom: Path) -> ImportCandidate:
        from nexus_play.core.scanner import clean_title

        return ImportCandidate(
            title=clean_title(rom.stem), launch_type="emulator", launch_target=str(rom),
            source="scan", platform_name=platform.name, platform_kind=platform.kind,
            origin=f"{platform.name} · {rom.parent}",
        )

    def scan_roms(self, platform: Platform, folder: str | Path, *, cancel: threading.Event | None = None,
                  progress: Callable[[int, str], None] | None = None) -> tuple[list[ImportCandidate], list[str]]:
        """Arquivos de jogo de um emulador/player (pelas extensões dele)."""
        from nexus_play.core.emulators import EmulatorError, parse_extensions, scan_roms
        from nexus_play.core.scanner import clean_title

        try:
            exts = parse_extensions(platform.extensions or "")
        except EmulatorError as exc:
            return [], [str(exc)]
        result = scan_roms(folder, exts, cancel=cancel, progress=progress)
        candidates = [self._rom_candidate(platform, rom) for rom in result.roms]
        return candidates, result.errors

    def scan_watched(self, *, cancel: threading.Event | None = None,
                     progress: Callable[[int, str], None] | None = None) -> tuple[list[ImportCandidate], list[str]]:
        folders = self.folders.list_watched()
        candidates, errors = self.scan_paths([f.path for f in folders], cancel=cancel, progress=progress)
        if not (cancel and cancel.is_set()):
            self.folders.mark_scanned(f.id for f in folders)
        return candidates, errors

    # ---------------------------------------------------------------- importar
    def ignore(self, candidates: Iterable[ImportCandidate]) -> int:
        keys = []
        for cand in candidates:
            keys.append(f"{cand.source}:{cand.external_id}" if cand.external_id else cand.launch_target)
            cand.status, cand.selected = STATUS_IGNORED, False
        return self.folders.add_ignored(keys)

    def import_candidates(self, candidates: Iterable[ImportCandidate],
                          progress: Callable[[int, str], bool] | None = None) -> ImportReport:
        """Adiciona os candidatos selecionados. ``progress(i, título)`` pode
        devolver False para interromper."""
        report = ImportReport()
        chosen = [c for c in candidates if c.selected and c.is_new]
        platforms = self.library.platforms
        with self.library.batch():
            for i, cand in enumerate(chosen):
                if progress is not None and progress(i, cand.title) is False:
                    break
                game = Game(
                    title=cand.title.strip() or Path(cand.launch_target).stem,
                    launch_type=cand.launch_type, launch_target=cand.launch_target,
                    launch_args=cand.launch_args, working_dir=cand.working_dir,
                    install_dir=cand.install_dir if cand.launch_type != "executable" or cand.source != "scan"
                    else None,
                    source=cand.source, external_id=cand.external_id,
                )
                try:
                    if cand.platform_name:
                        game.platform_id = platforms.get_or_create(cand.platform_name, cand.platform_kind).id
                    saved = self.library.save_game(
                        game,
                        cover=_readable_image(cand.cover),
                        background=_readable_image(cand.background),
                    )
                except (LibraryError, ValueError, OSError) as exc:
                    report.errors.append(f"{cand.title}: {exc}")
                    continue
                except Exception as exc:  # noqa: BLE001 - um item com problema não interrompe os demais
                    log.exception("Falha ao importar %s", cand.title)
                    report.errors.append(f"{cand.title}: {exc}")
                    continue
                cand.status, cand.existing_title, cand.selected = STATUS_IN_LIBRARY, saved.title, False
                report.added.append(saved)
        log.info("Importação: %d adicionados, %d erros", len(report.added), len(report.errors))
        return report
