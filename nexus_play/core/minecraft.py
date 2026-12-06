"""Serviço do Minecraft: integra o Minecraft Launcher oficial (Java), o
Minecraft Bedrock, o CurseForge e o Modrinth App à biblioteca.

* A leitura das plataformas (``integrations.minecraft``) roda fora da thread
  principal; o resultado é aplicado aqui, na thread principal.
* Cada instalação/instância vira um **jogo comum** da biblioteca (mesmos
  cartões, favoritos, categorias, tempo de jogo e estados), identificado pela
  origem (``source``) e pelo id na plataforma (``external_id``) — nunca em
  dobro. Versão e loader ficam na tabela ``minecraft_instances``.
* Uma instância que some da plataforma fica marcada como indisponível; o
  jogo e o histórico dela continuam na biblioteca até o usuário removê-lo.
* Um jogo removido pelo usuário não volta sozinho (pode ser adicionado de
  novo pela página Minecraft).
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

from nexus_play.core.launcher import LaunchError, LaunchHandle
from nexus_play.core.library import LibraryError, LibraryService
from nexus_play.core.models import Game
from nexus_play.core.settings import SettingsService
from nexus_play.data.assets import AssetError
from nexus_play.data.database import Database, utc_now_iso
from nexus_play.integrations import minecraft as mc
from nexus_play.integrations.shell import ShellError, shell_execute

log = logging.getLogger("nexus.minecraft")

PLATFORM_NAMES = {
    mc.JAVA: "Minecraft Java",
    mc.BEDROCK: "Minecraft Bedrock",
    mc.CURSEFORGE: "CurseForge",
    mc.MODRINTH: "Modrinth",
}
PRESELECT_SETTING = "minecraft.java_preselect"
# O usuário escolhe a instalação e clica em “Jogar” no launcher; CurseForge e
# Modrinth podem baixar ou atualizar arquivos antes de abrir o jogo.
JAVA_APPEAR_TIMEOUT = 15 * 60.0
MODDED_APPEAR_TIMEOUT = 15 * 60.0
BEDROCK_APPEAR_TIMEOUT = 180.0
JAVA_TARGET_PREFIX = "nexus-minecraft-java:"


@dataclass
class InstanceRecord:
    """Linha da tabela ``minecraft_instances``."""

    source: str
    external_id: str
    name: str
    game_version: str | None
    loader: str | None
    loader_version: str | None
    path: str | None
    version_id: str | None
    problem: str | None
    available: bool
    game_id: int | None
    removed_by_user: bool
    icon_ref: str | None
    icon_rel: str | None
    last_seen_at: str

    @property
    def details(self) -> str:
        """“1.21.1 · NeoForge 21.1.224” (só o que foi identificado)."""
        parts = []
        if self.game_version:
            parts.append(self.game_version)
        if self.loader:
            parts.append(f"{self.loader} {self.loader_version}".strip() if self.loader_version else self.loader)
        return " · ".join(parts)


@dataclass
class SyncReport:
    source: str
    added: int = 0
    updated: int = 0
    unavailable: int = 0
    errors: list[str] = field(default_factory=list)


def launch_target(inst: mc.Instance, bedrock_target: str | None = None) -> str:
    from urllib.parse import quote

    if inst.source == mc.CURSEFORGE:
        return mc.curseforge_launch_url(inst.key)
    if inst.source == mc.MODRINTH:
        return mc.modrinth_launch_url(inst.key)
    if inst.source == mc.BEDROCK:
        return bedrock_target or f"shell:AppsFolder\\{'_'.join(mc.BEDROCK_PACKAGE)}!Game"
    return JAVA_TARGET_PREFIX + quote(inst.key, safe="")


def _open(target: str, what: str) -> None:
    try:
        shell_execute(target)
    except ShellError as exc:
        raise LaunchError(f"Não foi possível abrir {what}: {exc.message}") from exc


# ===================================================================== abertura
def start_minecraft(game: Game, *, preselect: bool = False, backup_dir: Path | None = None) -> LaunchHandle:
    """Abre a instalação/instância pelo mecanismo oficial da plataforma.
    Levanta ``LaunchError``. Não lida com contas nem senhas: a autenticação
    fica com o launcher de cada plataforma."""
    source = game.source
    key = (game.external_id or "").strip()
    if source == mc.JAVA:
        return _start_java(game, key, preselect, backup_dir)
    if source == mc.BEDROCK:
        package = mc.detect_bedrock()
        if package is None:
            raise LaunchError("O Minecraft Bedrock Edition não está instalado neste computador.\n\n"
                              "Instale-o pela Microsoft Store ou pelo app Xbox.", missing_file=True)
        _open(mc.bedrock_target(package), "o Minecraft Bedrock")
        return LaunchHandle(pid=None, appear_timeout=BEDROCK_APPEAR_TIMEOUT)
    if source == mc.CURSEFORGE:
        if mc.detect_curseforge() is None:
            raise LaunchError("O CurseForge não está instalado (ou não registrou o link curseforge://).")
        if not mc.curseforge_instance_matches(game.install_dir, key):
            raise LaunchError(f"A instância “{game.title}” não existe mais no CurseForge "
                              f"(pasta {game.install_dir or '?'}).", missing_file=True)
        _open(mc.curseforge_launch_url(key), "o CurseForge")
        return LaunchHandle(pid=None, appear_timeout=MODDED_APPEAR_TIMEOUT,
                            cmdline_match={"--gameDir": game.install_dir or ""})
    if source == mc.MODRINTH:
        if mc.detect_modrinth() is None:
            raise LaunchError("O Modrinth App não está instalado (ou não registrou o link modrinth://).")
        if not game.install_dir or not Path(game.install_dir).is_dir():
            raise LaunchError(f"A instância “{game.title}” não foi encontrada no Modrinth App "
                              f"(pasta {game.install_dir or '?'}).", missing_file=True)
        _open(mc.modrinth_launch_url(key), "o Modrinth App")
        return LaunchHandle(pid=None, appear_timeout=MODDED_APPEAR_TIMEOUT,
                            cmdline_match={"--gameDir": game.install_dir})
    raise LaunchError(f"Origem de Minecraft desconhecida: {source}")


def _start_java(game: Game, key: str, preselect: bool, backup_dir: Path | None) -> LaunchHandle:
    launcher = mc.detect_java_launcher()
    if launcher is None:
        raise LaunchError("O Minecraft Launcher não está instalado neste computador.\n\n"
                          "Instale-o pela Microsoft Store, pelo app Xbox ou pelo site minecraft.net.",
                          missing_file=True)
    try:
        profiles = mc.read_java_profiles(launcher.work_dir)
    except mc.MinecraftError as exc:
        raise LaunchError(str(exc)) from exc
    profile = profiles.get(key)
    if profile is None:
        raise LaunchError(f"A instalação “{game.title}” não existe mais no Minecraft Launcher.",
                          missing_file=True)
    inst = mc.java_instance(key, profile, launcher.work_dir)
    notice = None
    if preselect:
        if mc.java_launcher_running():
            notice = (f"O Minecraft Launcher já estava aberto, então “{inst.name}” não pôde ser "
                      "pré-selecionada: escolha-a na lista ao lado do botão Jogar.")
        else:
            try:
                mc.select_java_installation(launcher.work_dir, key, backup_dir or launcher.work_dir)
                notice = f"“{inst.name}” já está selecionada no Minecraft Launcher: clique em Jogar."
            except mc.MinecraftError as exc:
                notice = f"{exc} Escolha “{inst.name}” na lista do launcher."
    else:
        notice = f"No Minecraft Launcher, escolha “{inst.name}” e clique em Jogar."
    _open(launcher.target, "o Minecraft Launcher")
    match = {"--gameDir": inst.path or str(launcher.work_dir)}
    if inst.version_id:
        match["--version"] = inst.version_id
    return LaunchHandle(pid=None, appear_timeout=JAVA_APPEAR_TIMEOUT, cmdline_match=match, notice=notice)


def open_platform(source: str) -> None:
    """Abre o programa da plataforma (sem iniciar nada). Levanta ``LaunchError``."""
    if source == mc.JAVA:
        launcher = mc.detect_java_launcher()
        if launcher is None:
            raise LaunchError("O Minecraft Launcher não está instalado neste computador.")
        _open(launcher.target, "o Minecraft Launcher")
    elif source == mc.BEDROCK:
        raise LaunchError("O Bedrock é aberto pelo botão Jogar.")
    else:
        program = mc.detect_curseforge() if source == mc.CURSEFORGE else mc.detect_modrinth()
        if program is None:
            raise LaunchError(f"O {mc.SOURCE_LABELS[source]} não está instalado neste computador.")
        try:
            shell_execute(str(program), None, str(program.parent))
        except ShellError as exc:
            raise LaunchError(exc.message) from exc


# ====================================================================== serviço
def _row(r) -> InstanceRecord:
    return InstanceRecord(
        source=r["source"], external_id=r["external_id"], name=r["name"], game_version=r["game_version"],
        loader=r["loader"], loader_version=r["loader_version"], path=r["path"], version_id=r["version_id"],
        problem=r["problem"], available=bool(r["available"]), game_id=r["game_id"],
        removed_by_user=bool(r["removed_by_user"]), icon_ref=r["icon_ref"], icon_rel=r["icon_rel"],
        last_seen_at=r["last_seen_at"],
    )


class MinecraftService(QObject):
    changed = Signal(str)          # origem cujos dados mudaram

    def __init__(self, db: Database, library: LibraryService, settings: SettingsService,
                 backup_dir: Path) -> None:
        super().__init__()
        self.db = db
        self.library = library
        self.settings = settings
        self.backup_dir = backup_dir
        self._scans: dict[str, mc.PlatformScan] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------- consultas
    def last_scan(self, source: str) -> mc.PlatformScan | None:
        with self._lock:
            return self._scans.get(source)

    def records(self, source: str) -> list[InstanceRecord]:
        rows = self.db.query_all(
            "SELECT * FROM minecraft_instances WHERE source = ? ORDER BY name COLLATE NOCASE", (source,))
        return [_row(r) for r in rows]

    def record(self, source: str, external_id: str) -> InstanceRecord | None:
        r = self.db.query_one("SELECT * FROM minecraft_instances WHERE source = ? AND external_id = ?",
                              (source, external_id))
        return _row(r) if r else None

    def record_for_game(self, game: Game) -> InstanceRecord | None:
        if game.source not in mc.SOURCES or not game.external_id:
            return None
        return self.record(game.source, game.external_id)

    def games(self, source: str) -> list[Game]:
        """Jogos da biblioteca desta origem (inclusive indisponíveis)."""
        rows = self.db.query_all("SELECT id FROM games WHERE source = ?", (source,))
        games = self.library.games.get_many([r["id"] for r in rows])
        # Fixados primeiro (na ordem em que foram fixados), depois por nome.
        return sorted(games, key=lambda g: (g.pinned_order is None, g.pinned_order or 0,
                                            g.sort_title or g.title.casefold()))

    def removed(self, source: str) -> list[InstanceRecord]:
        """Instâncias encontradas que o usuário removeu da biblioteca."""
        return [r for r in self.records(source) if r.removed_by_user and r.game_id is None and r.available]

    # ----------------------------------------------------------------- leitura
    @staticmethod
    def scan(source: str) -> mc.PlatformScan:
        """Lê a plataforma. Pode rodar em outra thread; não grava nada."""
        try:
            return mc.scan(source)
        except Exception as exc:  # noqa: BLE001 - vira mensagem na página
            log.exception("Falha ao ler %s", source)
            return mc.PlatformScan(source, True, error=f"Falha ao ler {mc.SOURCE_LABELS[source]}: {exc}")

    # ------------------------------------------------------------- aplicação
    def apply(self, scan: mc.PlatformScan) -> SyncReport:
        """Atualiza o cache e a biblioteca com uma leitura (thread principal)."""
        with self._lock:
            self._scans[scan.source] = scan
        report = SyncReport(scan.source)
        if scan.error:
            # Falha de leitura não quer dizer que algo foi removido: nada muda.
            self.changed.emit(scan.source)
            return report
        now = utc_now_iso()
        found = {inst.key: inst for inst in scan.instances if inst.key}
        known = {r.external_id: r for r in self.records(scan.source)}
        linked = self.library.games.external_ids(scan.source)
        bedrock_target = None
        if scan.source == mc.BEDROCK and scan.installed:
            package = mc.detect_bedrock()
            bedrock_target = mc.bedrock_target(package) if package else None
        with self.library.batch():
            for key, inst in found.items():
                try:
                    self._apply_instance(inst, known.get(key), linked.get(key), now, report, bedrock_target)
                except (LibraryError, LookupError, ValueError) as exc:
                    log.warning("Instância não sincronizada (%s %s): %s", scan.source, key, exc)
                    report.errors.append(f"{inst.name}: {exc}")
            for key, rec in known.items():
                if key in found:
                    continue
                self.db.execute(
                    "UPDATE minecraft_instances SET available = 0, problem = ? WHERE source = ? AND external_id = ?",
                    ("Não foi encontrada na plataforma." if scan.installed else "A plataforma não está instalada.",
                     scan.source, key))
                game_id = rec.game_id or linked.get(key)
                if game_id is not None:
                    self.library.games.set_install_status(game_id, "not_installed")
                report.unavailable += 1
            # Jogos desta origem sem registro no cache (ex.: lista importada de outro PC).
            for key, game_id in linked.items():
                if key not in found and key not in known:
                    self.library.games.set_install_status(game_id, "not_installed")
        log.info("Minecraft (%s): %d encontradas, %d novas, %d atualizadas, %d indisponíveis",
                 scan.source, len(found), report.added, report.updated, report.unavailable)
        self.changed.emit(scan.source)
        return report

    def _apply_instance(self, inst: mc.Instance, rec: InstanceRecord | None, game_id: int | None,
                        now: str, report: SyncReport, bedrock_target: str | None) -> None:
        if rec is not None and rec.game_id is not None and game_id is None:
            game_id = rec.game_id if self.library.games.get(rec.game_id) else None
        removed = bool(rec and rec.removed_by_user and game_id is None)
        game = self.library.games.get(game_id) if game_id is not None else None
        target = launch_target(inst, bedrock_target)
        install_dir = inst.path if inst.source in (mc.CURSEFORGE, mc.MODRINTH) else None
        status = "installed" if inst.available else "not_installed"
        if game is None and not removed:
            game = self._create_game(inst, target, install_dir)
            report.added += 1
        elif game is not None:
            changed = False
            new_title = inst.name
            # O nome acompanha a plataforma enquanto o usuário não o trocar no Nexus Play.
            if rec is not None and game.title == rec.name and new_title != game.title:
                game.title = new_title
                changed = True
            for attr, value in (("launch_target", target), ("install_dir", install_dir),
                                ("launch_type", "protocol"),
                                ("monitor_process", mc.BEDROCK_PROCESS if inst.source == mc.BEDROCK else None)):
                if getattr(game, attr) != value:
                    setattr(game, attr, value)
                    changed = True
            if changed:
                game = self.library.games.update(game)
                report.updated += 1
        if game is not None and game.install_status != status:
            self.library.games.set_install_status(game.id, status)
            game.install_status = status
        icon_ref, icon_rel = (rec.icon_ref, rec.icon_rel) if rec else (None, None)
        if game is not None:
            icon_ref, icon_rel = self._sync_icon(game, inst, icon_ref, icon_rel)
        self.db.execute(
            "INSERT INTO minecraft_instances (source, external_id, name, game_version, loader, loader_version, "
            "path, version_id, problem, available, game_id, removed_by_user, icon_ref, icon_rel, "
            "first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(source, external_id) DO UPDATE SET name = excluded.name, "
            "game_version = excluded.game_version, loader = excluded.loader, "
            "loader_version = excluded.loader_version, path = excluded.path, version_id = excluded.version_id, "
            "problem = excluded.problem, available = excluded.available, game_id = excluded.game_id, "
            "removed_by_user = excluded.removed_by_user, icon_ref = excluded.icon_ref, "
            "icon_rel = excluded.icon_rel, last_seen_at = excluded.last_seen_at",
            (inst.source, inst.key, inst.name, inst.game_version, inst.loader, inst.loader_version, inst.path,
             inst.version_id, inst.problem, int(inst.available), game.id if game else None,
             int(removed), icon_ref, icon_rel, now, now))

    def _create_game(self, inst: mc.Instance, target: str, install_dir: str | None) -> Game:
        platform = self.library.platforms.get_or_create(PLATFORM_NAMES[inst.source], "store")
        game = Game(
            title=inst.name, launch_type="protocol", launch_target=target, source=inst.source,
            external_id=inst.key, install_dir=install_dir, platform_id=platform.id,
            monitor_process=mc.BEDROCK_PROCESS if inst.source == mc.BEDROCK else None,
            last_played_at=None,
        )
        saved = self.library.save_game(game, extract_icon=False)
        log.info("Minecraft: “%s” adicionado à biblioteca (%s)", saved.title, inst.source)
        return saved

    def _sync_icon(self, game: Game, inst: mc.Instance, old_ref: str | None,
                   old_rel: str | None) -> tuple[str | None, str | None]:
        """Copia o ícone da plataforma para a biblioteca, sem trocar uma imagem
        escolhida pelo usuário."""
        ref = inst.icon_ref()
        if ref is None or ref == old_ref:
            return old_ref, old_rel
        if game.icon_path and game.icon_path != old_rel:
            return old_ref, old_rel           # o usuário escolheu outra imagem
        assets = self.library.assets
        try:
            if inst.icon_file:
                rel = assets.import_image(inst.icon_file, "icon", game.id)
            else:
                image = QImage.fromData(inst.icon_data or b"")
                if image.isNull():
                    return old_ref, old_rel
                rel = assets.save_image(image, "icon", game.id)
        except (AssetError, OSError) as exc:
            log.warning("Ícone de “%s” não importado: %s", game.title, exc)
            return old_ref, old_rel
        game.icon_path = rel
        self.library.games.update(game)
        if old_rel and old_rel != rel:
            assets.delete(old_rel)
        return ref, rel

    def add_back(self, source: str, external_ids: list[str] | None = None) -> int:
        """Põe de volta na biblioteca instâncias removidas pelo usuário."""
        removed = [r for r in self.removed(source) if external_ids is None or r.external_id in external_ids]
        if not removed:
            return 0
        self.db.execute(
            f"UPDATE minecraft_instances SET removed_by_user = 0 WHERE source = ? AND external_id IN "
            f"({','.join('?' * len(removed))})", (source, *[r.external_id for r in removed]))
        scan = self.last_scan(source) or self.scan(source)
        self.apply(scan)
        return len(removed)

    # --------------------------------------------------------------- abertura
    def start(self, game: Game) -> LaunchHandle:
        """Usado pelo serviço de sessões para abrir jogos do Minecraft."""
        preselect = bool(self.settings.get(PRESELECT_SETTING)) and game.source == mc.JAVA
        return start_minecraft(game, preselect=preselect, backup_dir=self.backup_dir)
