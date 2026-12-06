import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest

from nexus_play.data.database import (
    Database,
    DatabaseCorruptError,
    DatabaseError,
    MigrationError,
    discover_migrations,
)

EXPECTED_TABLES = {
    "platforms", "games", "genres", "game_genres", "categories", "game_categories",
    "play_sessions", "launch_errors", "watched_folders", "scan_ignore", "settings",
    "controller_profiles", "controller_mappings", "game_controller_profiles",
    "known_controllers", "flashpoint_installs", "schema_version",
}


def tables(db: Database) -> set[str]:
    return {r[0] for r in db.query_all("SELECT name FROM sqlite_master WHERE type='table'")}


def make_db(tmp_path: Path, migrations: Path | None = None) -> Database:
    kwargs = {"migrations_dir": migrations} if migrations else {}
    return Database(tmp_path / "nexus.db", tmp_path / "backups", **kwargs).open()


def test_fresh_database_gets_full_schema(database):
    assert EXPECTED_TABLES <= tables(database)
    assert database.schema_version() == len(discover_migrations())
    assert database.query_one("PRAGMA foreign_keys")[0] == 1
    assert database.query_one("PRAGMA journal_mode")[0] == "wal"


def test_builtin_platforms_seeded(database):
    names = {r["name"] for r in database.query_all("SELECT name FROM platforms")}
    assert names == {"Windows", "Navegador"}
    assert database.query_one("SELECT COUNT(*) FROM games")[0] == 0


def test_migrate_is_idempotent(database):
    assert database.migrate() == []


def test_fresh_database_does_not_backup(database):
    assert database.list_backups() == []


def test_constraints_reject_invalid_game(database):
    with pytest.raises(sqlite3.IntegrityError):
        database.execute(
            "INSERT INTO games (title, launch_type, launch_target, added_at, updated_at)"
            " VALUES ('   ', 'executable', 'x.exe', 'now', 'now')"
        )
    with pytest.raises(sqlite3.IntegrityError):
        database.execute(
            "INSERT INTO games (title, launch_type, launch_target, added_at, updated_at)"
            " VALUES ('Jogo', 'magia', 'x', 'now', 'now')"
        )


def test_cascade_delete_sessions(database):
    database.execute(
        "INSERT INTO games (id, title, launch_type, launch_target, added_at, updated_at)"
        " VALUES (1, 'Jogo', 'executable', 'C:/j.exe', 'now', 'now')"
    )
    database.execute("INSERT INTO play_sessions (game_id, started_at) VALUES (1, 'now')")
    database.execute("DELETE FROM games WHERE id = 1")
    assert database.query_one("SELECT COUNT(*) FROM play_sessions")[0] == 0


def _write(dir_: Path, name: str, sql: str) -> None:
    (dir_ / name).write_text(sql, encoding="utf-8")


def test_upgrade_creates_pre_migration_backup(tmp_path):
    mig = tmp_path / "mig"
    mig.mkdir()
    _write(mig, "0001_base.sql", "CREATE TABLE a (x INTEGER);")
    db = make_db(tmp_path, mig)
    assert db.migrate() == [1]
    db.execute("INSERT INTO a VALUES (42)")
    _write(mig, "0002_mais.sql", "ALTER TABLE a ADD COLUMN y TEXT;")
    assert db.migrate() == [2]
    backups = db.list_backups()
    assert [b.reason for b in backups] == ["pre-migracao"]
    old = sqlite3.connect(backups[0].path)
    assert old.execute("SELECT x FROM a").fetchone()[0] == 42
    assert old.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == 1
    old.close()
    db.close()


def test_failed_migration_rolls_back(tmp_path):
    mig = tmp_path / "mig"
    mig.mkdir()
    _write(mig, "0001_base.sql", "CREATE TABLE a (x INTEGER);")
    db = make_db(tmp_path, mig)
    db.migrate()
    _write(mig, "0002_quebrada.sql", "CREATE TABLE b (y INTEGER);\nINSERT INTO nao_existe VALUES (1);")
    with pytest.raises(MigrationError):
        db.migrate()
    assert db.schema_version() == 1
    assert "b" not in tables(db)
    assert not db.conn.in_transaction
    db.close()


def test_newer_schema_is_refused(tmp_path):
    mig = tmp_path / "mig"
    mig.mkdir()
    _write(mig, "0001_base.sql", "CREATE TABLE a (x INTEGER);")
    db = make_db(tmp_path, mig)
    db.migrate()
    db.execute("INSERT INTO schema_version VALUES (99, 'futuro', 'now')")
    with pytest.raises(MigrationError, match="mais nova"):
        db.migrate()
    db.close()


def test_migration_sequence_gap_detected(tmp_path):
    _write(tmp_path, "0001_a.sql", "")
    _write(tmp_path, "0003_c.sql", "")
    with pytest.raises(MigrationError, match="Sequência"):
        discover_migrations(tmp_path)


def test_backup_and_restore_round_trip(database, app_paths):
    database.execute("INSERT INTO categories (name, created_at) VALUES ('Antes', 'now')")
    backup = database.backup("manual")
    database.execute("INSERT INTO categories (name, created_at) VALUES ('Depois', 'now')")
    database.restore(backup)
    names = [r["name"] for r in database.query_all("SELECT name FROM categories")]
    assert names == ["Antes"]
    reasons = {b.reason for b in database.list_backups()}
    assert {"manual", "pre-restauracao"} <= reasons
    # o estado anterior à restauração foi preservado
    pre = database.last_backup({"pre-restauracao"})
    conn = sqlite3.connect(pre.path)
    assert {r[0] for r in conn.execute("SELECT name FROM categories")} == {"Antes", "Depois"}
    conn.close()


def test_restore_rejects_invalid_file(database, tmp_path):
    bogus = tmp_path / "bogus.db"
    bogus.write_bytes(b"isto nao e um banco" * 100)
    with pytest.raises(DatabaseError):
        database.restore(bogus)
    assert database.is_open


def test_auto_backup_rotation(database):
    for _ in range(13):
        database.backup("auto")
    assert len([b for b in database.list_backups() if b.reason == "auto"]) == 10


def test_backup_if_due(database):
    first = database.backup_if_due()
    assert first is not None
    assert database.backup_if_due() is None
    assert database.backup_if_due(interval=timedelta(seconds=-1)) is not None


def test_corrupt_file_detected_and_quarantined(tmp_path):
    path = tmp_path / "nexus.db"
    path.write_bytes(b"lixo" * 2000)
    db = Database(path, tmp_path / "backups")
    with pytest.raises(DatabaseCorruptError):
        db.open()
    moved = db.quarantine_damaged()
    assert moved is not None and moved.exists() and not path.exists()
    db.open().migrate()
    assert db.schema_version() >= 1
    db.close()


def test_has_changes(database):
    assert not database.has_changes()
    database.execute("INSERT INTO categories (name, created_at) VALUES ('X', 'now')")
    assert database.has_changes()
