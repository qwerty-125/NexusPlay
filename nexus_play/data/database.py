"""Acesso ao SQLite: conexão, migrações, backups e recuperação.

Proteções contra perda de dados:
* WAL + ``synchronous=NORMAL`` + chaves estrangeiras ativas.
* Cada migração roda em uma transação; se falhar, nada é aplicado.
* Antes de migrar um banco existente é feita uma cópia completa.
* Backups automáticos com rotação; restauração sempre cria antes uma cópia
  do estado atual, e arquivos danificados são renomeados, nunca apagados.
"""

from __future__ import annotations

import logging
import re
import shutil
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

from nexus_play.paths import resource

log = logging.getLogger("nexus.database")

MIGRATIONS_DIR = resource("data", "migrations")
_MIGRATION_RE = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")
_BACKUP_RE = re.compile(r"^nexus-(\d{8}-\d{6})(?:-(\d+))?-([a-z-]+)\.db$")

# Motivos de backup e quantos manter de cada grupo.
ROTATED_REASONS = {"auto": 10, "saida": 10, "pre-migracao": 5, "pre-restauracao": 5}
BACKUP_REASONS = set(ROTATED_REASONS) | {"manual"}


class DatabaseError(Exception):
    """Erro de banco com mensagem pronta para o usuário."""


class DatabaseCorruptError(DatabaseError):
    pass


class MigrationError(DatabaseError):
    pass


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    path: Path


@dataclass(frozen=True)
class BackupInfo:
    path: Path
    created_at: datetime
    reason: str
    size_bytes: int


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def discover_migrations(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    migrations: list[Migration] = []
    for path in directory.glob("*.sql"):
        match = _MIGRATION_RE.match(path.name)
        if not match:
            raise MigrationError(f"Nome de migração inválido: {path.name}")
        migrations.append(Migration(int(match.group(1)), match.group(2), path))
    migrations.sort(key=lambda m: m.version)
    for expected, migration in enumerate(migrations, start=1):
        if migration.version != expected:
            raise MigrationError(
                f"Sequência de migrações quebrada: esperado {expected:04d}, "
                f"encontrado {migration.path.name}"
            )
    return migrations


class Database:
    def __init__(
        self,
        path: Path,
        backups_dir: Path,
        migrations_dir: Path = MIGRATIONS_DIR,
    ) -> None:
        self.path = Path(path)
        self.backups_dir = Path(backups_dir)
        self.migrations_dir = Path(migrations_dir)
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.RLock()
        self._changes_at_open = 0

    # ------------------------------------------------------------------ conexão
    def open(self) -> "Database":
        if self._conn is not None:
            return self
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn: sqlite3.Connection | None = None
        try:
            conn = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.execute("PRAGMA foreign_keys = ON")
        except sqlite3.DatabaseError as exc:
            if conn is not None:
                conn.close()  # no Windows, o arquivo fica travado se não fechar
            raise DatabaseCorruptError(
                f"Não foi possível abrir o banco de dados ({exc})."
            ) from exc
        self._conn = conn
        if not self.quick_check():
            self.close()
            raise DatabaseCorruptError("O banco de dados falhou na verificação de integridade.")
        self._changes_at_open = conn.total_changes
        log.info("Banco aberto: %s", self.path)
        return self

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise DatabaseError("Banco de dados não está aberto.")
        return self._conn

    @property
    def is_open(self) -> bool:
        return self._conn is not None

    def close(self) -> None:
        if self._conn is None:
            return
        try:
            self._conn.execute("PRAGMA optimize")
        except sqlite3.Error:
            pass
        self._conn.close()
        self._conn = None
        log.info("Banco fechado")

    def has_changes(self) -> bool:
        return self._conn is not None and self._conn.total_changes > self._changes_at_open

    # -------------------------------------------------------------- consultas
    def execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        with self._lock:
            return self.conn.execute(sql, params)

    def execute_untracked(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        """Executa sem contar como alteração para o backup ao sair
        (ex.: posição da janela)."""
        with self._lock:
            before = self.conn.total_changes
            cursor = self.conn.execute(sql, params)
            self._changes_at_open += self.conn.total_changes - before
            return cursor

    def query_all(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, params).fetchall()

    def query_one(self, sql: str, params: tuple | dict = ()) -> sqlite3.Row | None:
        with self._lock:
            return self.conn.execute(sql, params).fetchone()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = self.conn
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            else:
                conn.execute("COMMIT")

    def quick_check(self) -> bool:
        try:
            rows = self.conn.execute("PRAGMA quick_check").fetchall()
        except sqlite3.DatabaseError as exc:
            log.error("quick_check falhou: %s", exc)
            return False
        ok = len(rows) == 1 and rows[0][0] == "ok"
        if not ok:
            log.error("quick_check: %s", [tuple(r) for r in rows[:10]])
        return ok

    # -------------------------------------------------------------- migrações
    def _ensure_version_table(self) -> None:
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_version ("
            " version INTEGER PRIMARY KEY,"
            " name TEXT NOT NULL,"
            " applied_at TEXT NOT NULL)"
        )

    def schema_version(self) -> int:
        row = self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_version'"
        ).fetchone()
        if row is None:
            return 0
        value = self.conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
        return int(value or 0)

    def migrate(self) -> list[int]:
        """Aplica migrações pendentes. Retorna as versões aplicadas."""
        migrations = discover_migrations(self.migrations_dir)
        latest = migrations[-1].version if migrations else 0
        with self._lock:
            current = self.schema_version()
            if current > latest:
                raise MigrationError(
                    f"Este banco foi criado por uma versão mais nova do Nexus Play "
                    f"(esquema {current}; esta versão conhece até {latest}). "
                    "Atualize o aplicativo para não perder dados."
                )
            pending = [m for m in migrations if m.version > current]
            if not pending:
                return []
            if current > 0:
                self.backup("pre-migracao")
            self._ensure_version_table()
            applied: list[int] = []
            for migration in pending:
                sql = migration.path.read_text(encoding="utf-8")
                conn = self.conn
                try:
                    conn.executescript("BEGIN IMMEDIATE;\n" + sql)
                    conn.execute(
                        "INSERT INTO schema_version (version, name, applied_at) VALUES (?, ?, ?)",
                        (migration.version, migration.name, utc_now_iso()),
                    )
                    conn.execute("COMMIT")
                except sqlite3.Error as exc:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                    raise MigrationError(
                        f"Falha ao aplicar a migração {migration.path.name}: {exc}"
                    ) from exc
                log.info("Migração aplicada: %s", migration.path.name)
                applied.append(migration.version)
            # Migrações não contam como alterações do usuário.
            self._changes_at_open = self.conn.total_changes
            return applied

    # ---------------------------------------------------------------- backups
    def backup(self, reason: str = "manual", destination: Path | None = None) -> Path:
        """Copia o banco aberto usando a API de backup do SQLite (segura com WAL)."""
        if reason not in BACKUP_REASONS:
            raise ValueError(f"Motivo de backup desconhecido: {reason}")
        if destination is None:
            self.backups_dir.mkdir(parents=True, exist_ok=True)
            destination = self._new_backup_path(reason)
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            target = sqlite3.connect(destination)
            try:
                self.conn.backup(target)
            finally:
                target.close()
        log.info("Backup criado (%s): %s", reason, destination)
        self._rotate_backups()
        return destination

    def snapshot(self, destination: Path) -> Path:
        """Cópia consistente do banco aberto (API de backup do SQLite), sem
        entrar na rotação de backups. Usada pelo backup completo."""
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            target = sqlite3.connect(destination)
            try:
                self.conn.backup(target)
            finally:
                target.close()
        return destination

    def latest_schema(self) -> int:
        migrations = discover_migrations(self.migrations_dir)
        return migrations[-1].version if migrations else 0

    def _new_backup_path(self, reason: str) -> Path:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        candidate = self.backups_dir / f"nexus-{stamp}-{reason}.db"
        counter = 1
        while candidate.exists():
            candidate = self.backups_dir / f"nexus-{stamp}-{counter}-{reason}.db"
            counter += 1
        return candidate

    def list_backups(self) -> list[BackupInfo]:
        if not self.backups_dir.exists():
            return []
        result: list[BackupInfo] = []
        for path in self.backups_dir.glob("nexus-*.db"):
            match = _BACKUP_RE.match(path.name)
            if not match:
                continue
            created = datetime.strptime(match.group(1), "%Y%m%d-%H%M%S")
            result.append(BackupInfo(path, created, match.group(3), path.stat().st_size))
        result.sort(key=lambda b: (b.created_at, b.path.name), reverse=True)
        return result

    def _rotate_backups(self) -> None:
        backups = self.list_backups()
        for reason, keep in ROTATED_REASONS.items():
            group = [b for b in backups if b.reason == reason]
            for old in group[keep:]:
                try:
                    old.path.unlink()
                    log.info("Backup antigo removido pela rotação: %s", old.path.name)
                except OSError as exc:
                    log.warning("Não foi possível remover %s: %s", old.path, exc)

    def last_backup(self, reasons: set[str] | None = None) -> BackupInfo | None:
        for info in self.list_backups():
            if reasons is None or info.reason in reasons:
                return info
        return None

    def backup_if_due(self, interval: timedelta = timedelta(hours=24)) -> Path | None:
        last = self.last_backup({"auto", "saida", "manual"})
        if last is not None and datetime.now() - last.created_at < interval:
            return None
        if self.schema_version() == 0:
            return None
        return self.backup("auto")

    # ----------------------------------------------------------- restauração
    @staticmethod
    def validate_backup(path: Path) -> int:
        """Verifica um arquivo de backup e retorna a versão do esquema dele."""
        if not path.is_file():
            raise DatabaseError(f"Arquivo de backup não encontrado: {path}")
        try:
            conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
            try:
                rows = conn.execute("PRAGMA quick_check").fetchall()
                if not (len(rows) == 1 and rows[0][0] == "ok"):
                    raise DatabaseCorruptError("O backup selecionado está danificado.")
                version = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
            finally:
                conn.close()
        except sqlite3.DatabaseError as exc:
            raise DatabaseCorruptError(f"O arquivo não é um backup válido do Nexus Play ({exc}).") from exc
        if not version:
            raise DatabaseError("O arquivo não contém dados do Nexus Play.")
        return int(version)

    def restore(self, backup_path: Path) -> None:
        """Substitui o banco atual pelo backup indicado e reaplica migrações."""
        backup_path = Path(backup_path)
        self.validate_backup(backup_path)
        with self._lock:
            if self.is_open:
                # O estado atual fica preservado no backup "pre-restauracao".
                self.backup("pre-restauracao")
                self.close()
                self._remove_db_files()
            else:
                # Banco que nem abre: guarda o arquivo renomeado, nunca apaga.
                self._move_aside_files(label="danificado")
            shutil.copy2(backup_path, self.path)
            self.open()
            self.migrate()
        log.info("Banco restaurado a partir de %s", backup_path)

    def quarantine_damaged(self) -> Path | None:
        """Renomeia um banco danificado (nunca apaga) para permitir recomeçar."""
        with self._lock:
            if self.is_open:
                self.close()
            return self._move_aside_files(label="danificado")

    def _remove_db_files(self) -> None:
        for suffix in ("", "-wal", "-shm"):
            Path(str(self.path) + suffix).unlink(missing_ok=True)

    def _move_aside_files(self, label: str) -> Path | None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        moved_main: Path | None = None
        for suffix in ("", "-wal", "-shm"):
            source = Path(str(self.path) + suffix)
            if not source.exists():
                continue
            target = self.path.with_name(f"{self.path.stem}.{label}-{stamp}{self.path.suffix}{suffix}")
            source.replace(target)
            if suffix == "":
                moved_main = target
        if moved_main is not None:
            log.warning("Banco movido para %s", moved_main)
        return moved_main
