"""Pastas monitoradas (onde procurar jogos) e itens ignorados na importação."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from nexus_play.data.database import Database, utc_now_iso


class FolderError(Exception):
    """Erro com mensagem pronta para o usuário."""


@dataclass
class WatchedFolder:
    id: int
    path: str
    recursive: bool
    auto_scan: bool
    last_scan_at: str | None


class FolderRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ------------------------------------------------------ pastas monitoradas
    def list_watched(self) -> list[WatchedFolder]:
        rows = self.db.query_all("SELECT * FROM watched_folders ORDER BY path COLLATE NOCASE")
        return [WatchedFolder(r["id"], r["path"], bool(r["recursive"]), bool(r["auto_scan"]), r["last_scan_at"])
                for r in rows]

    def add_watched(self, path: str | Path) -> WatchedFolder:
        folder = Path(path)
        if not folder.is_absolute():
            raise FolderError("Escolha uma pasta com o caminho completo.")
        if not folder.is_dir():
            raise FolderError(f"A pasta não foi encontrada: {folder}")
        text = str(folder)
        for existing in self.list_watched():
            if existing.path.casefold() == text.casefold():
                raise FolderError("Esta pasta já está na lista.")
        try:
            cur = self.db.execute(
                "INSERT INTO watched_folders (path, recursive, auto_scan, created_at) VALUES (?, 1, 1, ?)",
                (text, utc_now_iso()),
            )
        except sqlite3.IntegrityError as exc:
            raise FolderError("Esta pasta já está na lista.") from exc
        return next(f for f in self.list_watched() if f.id == cur.lastrowid)

    def remove_watched(self, folder_id: int) -> None:
        self.db.execute("DELETE FROM watched_folders WHERE id = ?", (folder_id,))

    def mark_scanned(self, folder_ids: Iterable[int]) -> None:
        now = utc_now_iso()
        with self.db.transaction() as conn:
            for fid in folder_ids:
                conn.execute("UPDATE watched_folders SET last_scan_at = ? WHERE id = ?", (now, fid))

    # --------------------------------------------------------------- ignorados
    def ignored(self) -> set[str]:
        return {r[0].casefold() for r in self.db.query_all("SELECT path FROM scan_ignore")}

    def count_ignored(self) -> int:
        return int(self.db.query_one("SELECT COUNT(*) FROM scan_ignore")[0])

    def add_ignored(self, targets: Iterable[str]) -> int:
        now = utc_now_iso()
        added = 0
        with self.db.transaction() as conn:
            for target in targets:
                cur = conn.execute("INSERT OR IGNORE INTO scan_ignore (path, created_at) VALUES (?, ?)",
                                   (target, now))
                added += cur.rowcount
        return added

    def clear_ignored(self) -> int:
        return int(self.db.execute("DELETE FROM scan_ignore").rowcount)
