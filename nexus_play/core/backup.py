"""Backup completo (.nexusbackup) e restauração.

O backup do banco (``Database.backup``) guarda jogos, histórico, categorias,
perfis e configurações. O **backup completo** junta a isso as imagens copiadas
pelo Nexus Play (capas, fundos e ícones) num único arquivo ZIP:

    manifest.json   formato, versões, contagens e SHA-256 de cada arquivo
    nexus.db        cópia consistente do banco (API de backup do SQLite)
    assets/covers/…, assets/backgrounds/…, assets/icons/…

As miniaturas (``thumbs``) não entram: são regeneradas.

A restauração nunca destrói o estado atual antes de tudo estar conferido:
o arquivo é verificado (formato, nomes seguros, SHA-256, integridade do banco,
versão do esquema), um backup completo do estado atual é criado e, se algo
falhar no meio da troca, as pastas e o banco anteriores são devolvidos.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import sqlite3
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Callable

from nexus_play.data.database import Database, DatabaseError, utc_now_iso
from nexus_play.paths import AppPaths

log = logging.getLogger("nexus.backup")

EXTENSION = ".nexusbackup"
FORMAT = "nexus-play-backup"
FORMAT_VERSION = 1
ASSET_DIRS = ("covers", "backgrounds", "icons")
DB_ENTRY = "nexus.db"
MANIFEST_ENTRY = "manifest.json"
KEEP_PRE_RESTORE = 3
_NAME_RE = re.compile(r"^nexus-(\d{8}-\d{6})(?:-(\d+))?-(completo|pre-restauracao)\.nexusbackup$")
_CHUNK = 1024 * 1024
_SAFE_FILE = re.compile(r"^[^<>:\"/\\|?*\x00-\x1f]{1,200}$")

Progress = Callable[[int, int], None]


class BackupError(Exception):
    """Erro com mensagem pronta para o usuário."""


@dataclass
class Manifest:
    created_at: str
    app_version: str
    schema_version: int
    games: int = 0
    sessions: int = 0
    categories: int = 0
    profiles: int = 0
    files: dict[str, dict] = field(default_factory=dict)   # nome no ZIP -> {size, sha256}

    @property
    def image_count(self) -> int:
        return sum(1 for name in self.files if name.startswith("assets/"))

    def to_json(self) -> str:
        data = {"format": FORMAT, "format_version": FORMAT_VERSION, "created_at": self.created_at,
                "app_version": self.app_version, "schema_version": self.schema_version,
                "counts": {"games": self.games, "sessions": self.sessions, "categories": self.categories,
                           "profiles": self.profiles},
                "files": self.files}
        return json.dumps(data, ensure_ascii=False, indent=2)

    @classmethod
    def from_json(cls, text: str) -> "Manifest":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise BackupError("O arquivo não é um backup do Nexus Play (descrição ilegível).") from exc
        if not isinstance(data, dict) or data.get("format") != FORMAT:
            raise BackupError("O arquivo não é um backup completo do Nexus Play.")
        if not isinstance(data.get("format_version"), int) or data["format_version"] > FORMAT_VERSION:
            raise BackupError("Este backup foi criado por uma versão mais nova do Nexus Play. "
                              "Atualize o aplicativo para restaurá-lo.")
        files = data.get("files")
        counts = data.get("counts") or {}
        if not isinstance(files, dict) or not isinstance(counts, dict):
            raise BackupError("A descrição do backup está incompleta.")
        try:
            return cls(created_at=str(data["created_at"]), app_version=str(data.get("app_version", "")),
                       schema_version=int(data["schema_version"]),
                       games=int(counts.get("games", 0)), sessions=int(counts.get("sessions", 0)),
                       categories=int(counts.get("categories", 0)), profiles=int(counts.get("profiles", 0)),
                       files={str(k): dict(v) for k, v in files.items()})
        except (KeyError, TypeError, ValueError) as exc:
            raise BackupError("A descrição do backup está incompleta.") from exc


@dataclass(frozen=True)
class FullBackupInfo:
    path: Path
    created_at: datetime
    reason: str          # completo | pre-restauracao
    size_bytes: int


@dataclass
class RestoreResult:
    manifest: Manifest
    safety_backup: Path


# ------------------------------------------------------------------ utilidades
def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _counts(db_file: Path) -> dict[str, int]:
    conn = sqlite3.connect(f"file:{db_file.as_posix()}?mode=ro", uri=True)
    try:
        result = {}
        for key, table in (("games", "games"), ("sessions", "play_sessions"), ("categories", "categories"),
                           ("profiles", "controller_profiles")):
            try:
                result[key] = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            except sqlite3.Error:
                result[key] = 0
        return result
    finally:
        conn.close()


def _check_entry_name(name: str) -> None:
    """Só aceita os nomes que o próprio Nexus Play grava (proteção contra
    arquivos que tentam escrever fora da pasta de dados)."""
    if name in (DB_ENTRY, MANIFEST_ENTRY):
        return
    parts = PurePosixPath(name).parts
    if (len(parts) == 3 and parts[0] == "assets" and parts[1] in ASSET_DIRS
            and _SAFE_FILE.match(parts[2]) and parts[2] not in (".", "..") and "\\" not in name):
        return
    raise BackupError(f"O backup contém um arquivo inesperado ({name}) e não será usado.")


def default_name(reason: str = "completo") -> str:
    return f"nexus-{datetime.now():%Y%m%d-%H%M%S}-{reason}{EXTENSION}"


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    stem = path.name[: -len(EXTENSION)] if path.name.endswith(EXTENSION) else path.stem
    match = re.match(r"^(nexus-\d{8}-\d{6})-(.+)$", stem)
    for counter in range(1, 1000):
        name = (f"{match.group(1)}-{counter}-{match.group(2)}" if match else f"{stem}-{counter}") + EXTENSION
        candidate = path.with_name(name)
        if not candidate.exists():
            return candidate
    raise BackupError("Não foi possível escolher um nome para o backup.")


# --------------------------------------------------------------------- criação
def create_full_backup(db: Database, paths: AppPaths, destination: Path | None = None, *,
                       app_version: str = "", reason: str = "completo",
                       progress: Progress | None = None, cancel=None) -> tuple[Path, Manifest]:
    """Cria o arquivo .nexusbackup. Grava num arquivo temporário e só o
    renomeia no fim: um backup interrompido nunca parece válido."""
    if destination is None:
        destination = _unique(paths.backups / default_name(reason))
    destination = Path(destination)
    if not destination.name.lower().endswith(EXTENSION):
        destination = destination.with_name(destination.name + EXTENSION)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(destination.name + ".parcial")
    snapshot = destination.with_name(destination.name + ".db-temp")
    images: list[tuple[str, Path]] = []
    for folder in ASSET_DIRS:
        base = paths.assets / folder
        if base.is_dir():
            for file in sorted(base.iterdir()):
                if file.is_file() and _SAFE_FILE.match(file.name):
                    images.append((f"assets/{folder}/{file.name}", file))
    total = len(images) + 1
    try:
        db.snapshot(snapshot)
        counts = _counts(snapshot)
        manifest = Manifest(created_at=utc_now_iso(), app_version=app_version,
                            schema_version=db.schema_version(), **counts)
        with zipfile.ZipFile(temp, "w", allowZip64=True) as archive:
            manifest.files[DB_ENTRY] = {"size": snapshot.stat().st_size, "sha256": _sha256(snapshot)}
            archive.write(snapshot, DB_ENTRY, compress_type=zipfile.ZIP_DEFLATED)
            if progress:
                progress(1, total)
            for i, (name, file) in enumerate(images, start=2):
                if cancel is not None and cancel.is_set():
                    raise BackupError("Backup cancelado.")
                try:
                    manifest.files[name] = {"size": file.stat().st_size, "sha256": _sha256(file)}
                    # Imagens já são comprimidas (WebP/PNG): guardar sem recomprimir.
                    archive.write(file, name, compress_type=zipfile.ZIP_STORED)
                except FileNotFoundError:
                    manifest.files.pop(name, None)   # imagem apagada durante o backup
                if progress:
                    progress(i, total)
            archive.writestr(MANIFEST_ENTRY, manifest.to_json(), compress_type=zipfile.ZIP_DEFLATED)
        temp.replace(destination)
    except BackupError:
        temp.unlink(missing_ok=True)
        raise
    except (OSError, sqlite3.Error, DatabaseError, zipfile.BadZipFile) as exc:
        temp.unlink(missing_ok=True)
        raise BackupError(f"Não foi possível criar o backup: {exc}") from exc
    finally:
        snapshot.unlink(missing_ok=True)
    log.info("Backup completo criado: %s (%d jogos, %d imagens)", destination, manifest.games,
             manifest.image_count)
    _rotate(paths.backups)
    return destination, manifest


def list_full_backups(directory: Path) -> list[FullBackupInfo]:
    if not directory.is_dir():
        return []
    result = []
    for path in directory.glob(f"nexus-*{EXTENSION}"):
        match = _NAME_RE.match(path.name)
        if not match:
            continue
        try:
            created = datetime.strptime(match.group(1), "%Y%m%d-%H%M%S")
            result.append(FullBackupInfo(path, created, match.group(3), path.stat().st_size))
        except (OSError, ValueError):
            continue
    result.sort(key=lambda b: (b.created_at, b.path.name), reverse=True)
    return result


def _rotate(directory: Path) -> None:
    old = [b for b in list_full_backups(directory) if b.reason == "pre-restauracao"][KEEP_PRE_RESTORE:]
    for info in old:
        try:
            info.path.unlink()
            log.info("Backup completo antigo removido pela rotação: %s", info.path.name)
        except OSError as exc:
            log.warning("Não foi possível remover %s: %s", info.path, exc)


# ----------------------------------------------------------------- verificação
def read_manifest(path: Path) -> Manifest:
    """Lê só a descrição (rápido; não confere os arquivos)."""
    path = Path(path)
    if not path.is_file():
        raise BackupError(f"Arquivo não encontrado: {path}")
    try:
        with zipfile.ZipFile(path) as archive:
            try:
                text = archive.read(MANIFEST_ENTRY).decode("utf-8")
            except KeyError as exc:
                raise BackupError("O arquivo não é um backup completo do Nexus Play.") from exc
    except zipfile.BadZipFile as exc:
        raise BackupError("O arquivo está danificado ou não é um backup do Nexus Play.") from exc
    except OSError as exc:
        raise BackupError(f"Não foi possível ler o arquivo: {exc}") from exc
    return Manifest.from_json(text)


def extract_verified(path: Path, target: Path, latest_schema: int,
                     progress: Progress | None = None) -> Manifest:
    """Extrai para ``target`` conferindo nomes, tamanhos e SHA-256 de tudo, e a
    integridade e a versão do banco. Levanta ``BackupError`` sem tocar nos dados."""
    manifest = read_manifest(path)
    if manifest.schema_version > latest_schema:
        raise BackupError("Este backup foi criado por uma versão mais nova do Nexus Play "
                          f"(esquema {manifest.schema_version}). Atualize o aplicativo para restaurá-lo.")
    if DB_ENTRY not in manifest.files:
        raise BackupError("O backup não contém o banco de dados.")
    for name in manifest.files:
        _check_entry_name(name)
    target.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            for name in names:
                _check_entry_name(name)
            missing = [n for n in manifest.files if n not in names]
            if missing:
                raise BackupError(f"O backup está incompleto: faltam {len(missing)} arquivo(s).")
            total = len(manifest.files)
            for i, (name, info) in enumerate(manifest.files.items(), start=1):
                out = target.joinpath(*PurePosixPath(name).parts)
                out.parent.mkdir(parents=True, exist_ok=True)
                digest = hashlib.sha256()
                size = 0
                with archive.open(name) as src, out.open("wb") as dst:
                    for chunk in iter(lambda: src.read(_CHUNK), b""):
                        digest.update(chunk)
                        size += len(chunk)
                        dst.write(chunk)
                if digest.hexdigest() != info.get("sha256") or size != info.get("size"):
                    raise BackupError(f"O backup está danificado: {name} não confere com o original.")
                if progress:
                    progress(i, total)
    except zipfile.BadZipFile as exc:
        raise BackupError("O arquivo está danificado.") from exc
    except OSError as exc:
        raise BackupError(f"Não foi possível ler o backup: {exc}") from exc
    try:
        version = Database.validate_backup(target / DB_ENTRY)
    except DatabaseError as exc:
        raise BackupError(str(exc)) from exc
    if version > latest_schema:
        raise BackupError("O banco do backup é de uma versão mais nova do Nexus Play.")
    return manifest


def verify_full_backup(path: Path, latest_schema: int, work_dir: Path) -> Manifest:
    """Confere o backup inteiro numa pasta temporária, que é apagada depois."""
    temp = work_dir / f".verificacao-{datetime.now():%Y%m%d%H%M%S%f}"
    try:
        return extract_verified(path, temp, latest_schema)
    finally:
        shutil.rmtree(temp, ignore_errors=True)


# ----------------------------------------------------------------- restauração
@dataclass
class PreparedRestore:
    archive: Path
    staging: Path
    manifest: Manifest
    safety_backup: Path


def prepare_restore(db: Database, paths: AppPaths, archive: Path, *, app_version: str = "",
                    progress: Progress | None = None) -> PreparedRestore:
    """Parte demorada da restauração, que pode rodar em segundo plano: confere e
    extrai o backup e cria o backup completo de segurança do estado atual.
    Nada dos dados atuais é alterado aqui."""
    archive = Path(archive)
    staging = paths.root / f".restauracao-{datetime.now():%Y%m%d%H%M%S%f}"
    try:
        manifest = extract_verified(archive, staging / "novo", db.latest_schema(), progress)
        safety, _ = create_full_backup(db, paths, app_version=app_version, reason="pre-restauracao")
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return PreparedRestore(archive, staging, manifest, safety)


def discard_restore(prepared: PreparedRestore) -> None:
    shutil.rmtree(prepared.staging, ignore_errors=True)


def commit_restore(db: Database, paths: AppPaths, prepared: PreparedRestore) -> RestoreResult:
    """Troca banco e imagens (rápido; na thread da interface). Se falhar no
    meio, devolve as pastas e o banco anteriores."""
    new_dir, old_dir = prepared.staging / "novo", prepared.staging / "anterior"
    safety = prepared.safety_backup
    try:
        old_dir.mkdir(parents=True, exist_ok=True)
        previous_db = db.snapshot(old_dir / DB_ENTRY)
        moved: list[str] = []
        try:
            for folder in ASSET_DIRS:
                current = paths.assets / folder
                if current.exists():
                    current.replace(old_dir / folder)
                moved.append(folder)
                incoming = new_dir / "assets" / folder
                if incoming.is_dir():
                    incoming.replace(current)
                else:
                    current.mkdir(parents=True, exist_ok=True)
            db.restore(new_dir / DB_ENTRY)
        except Exception as exc:
            log.exception("Falha durante a restauração; desfazendo")
            for folder in moved:
                current = paths.assets / folder
                shutil.rmtree(current, ignore_errors=True)
                if (old_dir / folder).exists():
                    (old_dir / folder).replace(current)
                else:
                    current.mkdir(parents=True, exist_ok=True)
            try:
                db.restore(previous_db)
            except Exception:  # noqa: BLE001 - registra e informa; o backup de segurança existe
                log.exception("Falha ao devolver o banco anterior")
                raise BackupError(
                    "A restauração falhou e o banco anterior não pôde ser devolvido automaticamente. "
                    f"Restaure o backup de segurança {safety.name}.") from exc
            raise BackupError(f"A restauração falhou e nada foi alterado: {exc}") from exc
    finally:
        discard_restore(prepared)
    for thumb in paths.thumbs.glob("*"):     # miniaturas antigas podem não corresponder mais
        try:
            thumb.unlink()
        except OSError:
            pass
    log.info("Backup completo restaurado: %s (segurança: %s)", prepared.archive, safety)
    return RestoreResult(prepared.manifest, safety)


def restore_full_backup(db: Database, paths: AppPaths, archive: Path, *, app_version: str = "",
                        progress: Progress | None = None) -> RestoreResult:
    """Restauração completa numa chamada só (prepara e troca)."""
    prepared = prepare_restore(db, paths, archive, app_version=app_version, progress=progress)
    return commit_restore(db, paths, prepared)
