"""Categorias personalizadas."""

from __future__ import annotations

import re
import sqlite3

from nexus_play.core.models import Category, not_minecraft_sql
from nexus_play.data.database import Database, utc_now_iso

MAX_NAME = 60
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

# Cores sugeridas para novas categorias (alternadas).
CATEGORY_COLORS = ["#5B7CFF", "#9B5CFF", "#22C3E6", "#34D399", "#FBBF24", "#F472B6", "#F87171", "#A3E635"]


class CategoryError(ValueError):
    pass


def _clean_name(name: str) -> str:
    name = " ".join((name or "").split())
    if not name:
        raise CategoryError("Informe um nome para a categoria.")
    if len(name) > MAX_NAME:
        raise CategoryError(f"O nome pode ter no máximo {MAX_NAME} caracteres.")
    return name


def _clean_color(color: str | None) -> str | None:
    if color is None:
        return None
    if not _COLOR_RE.match(color):
        raise CategoryError("Cor inválida.")
    return color.upper()


class CategoryRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def list(self) -> list[Category]:
        rows = self.db.query_all(
            "SELECT c.*, (SELECT COUNT(*) FROM game_categories gc JOIN games g ON g.id = gc.game_id "
            f"WHERE gc.category_id = c.id AND g.is_hidden = 0 AND {not_minecraft_sql('g')}) AS game_count "
            "FROM categories c ORDER BY c.sort_order, c.name COLLATE NOCASE"
        )
        return [
            Category(id=r["id"], name=r["name"], color=r["color"], icon=r["icon"],
                     sort_order=r["sort_order"], game_count=r["game_count"])
            for r in rows
        ]

    def get(self, category_id: int) -> Category | None:
        return next((c for c in self.list() if c.id == category_id), None)

    def next_color(self) -> str:
        count = int(self.db.query_one("SELECT COUNT(*) FROM categories")[0])
        return CATEGORY_COLORS[count % len(CATEGORY_COLORS)]

    def add(self, name: str, color: str | None = None) -> Category:
        name = _clean_name(name)
        color = _clean_color(color) or self.next_color()
        order = int(self.db.query_one("SELECT COALESCE(MAX(sort_order), 0) + 1 FROM categories")[0])
        try:
            cur = self.db.execute(
                "INSERT INTO categories (name, color, sort_order, created_at) VALUES (?, ?, ?, ?)",
                (name, color, order, utc_now_iso()),
            )
        except sqlite3.IntegrityError as exc:
            raise CategoryError(f"Já existe uma categoria chamada “{name}”.") from exc
        return self.get(int(cur.lastrowid))  # type: ignore[return-value]

    def update(self, category_id: int, name: str, color: str | None) -> Category:
        name = _clean_name(name)
        color = _clean_color(color)
        try:
            cur = self.db.execute(
                "UPDATE categories SET name = ?, color = COALESCE(?, color) WHERE id = ?",
                (name, color, category_id),
            )
        except sqlite3.IntegrityError as exc:
            raise CategoryError(f"Já existe uma categoria chamada “{name}”.") from exc
        if cur.rowcount == 0:
            raise CategoryError("A categoria não existe mais.")
        return self.get(category_id)  # type: ignore[return-value]

    def delete(self, category_id: int) -> None:
        """Exclui a categoria; os jogos dela permanecem na biblioteca."""
        self.db.execute("DELETE FROM categories WHERE id = ?", (category_id,))

    def move(self, category_id: int, offset: int) -> None:
        cats = self.list()
        idx = next((i for i, c in enumerate(cats) if c.id == category_id), None)
        if idx is None:
            return
        new_idx = max(0, min(len(cats) - 1, idx + offset))
        if new_idx == idx:
            return
        cats.insert(new_idx, cats.pop(idx))
        with self.db.transaction() as conn:
            for order, cat in enumerate(cats, start=1):
                conn.execute("UPDATE categories SET sort_order = ? WHERE id = ?", (order, cat.id))
