"""Persistência de jogos, gêneros e vínculos com categorias."""

from __future__ import annotations

import sqlite3
from typing import Iterable

from nexus_play.core.models import Game, GameQuery, not_minecraft_sql
from nexus_play.core.text import normalize, sort_key
from nexus_play.data.database import Database, utc_now_iso

# Colunas gravadas a partir do objeto Game (na ordem do INSERT).
_WRITABLE = (
    "title", "sort_title", "description", "developer", "publisher", "release_date",
    "platform_id", "launch_type", "launch_target", "launch_args", "working_dir",
    "run_as_admin", "monitor_process", "install_dir", "cover_path", "background_path", "icon_path",
    "source", "external_id", "install_status", "is_favorite", "is_hidden", "rating",
    "notes", "playtime_seconds", "play_count", "last_played_at", "path_checked_at",
)
_BOOL_FIELDS = {"run_as_admin", "is_favorite", "is_hidden"}

_SELECT = """
SELECT g.*, p.name AS platform_name,
       (SELECT group_concat(ge.name, char(31)) FROM game_genres gg
          JOIN genres ge ON ge.id = gg.genre_id WHERE gg.game_id = g.id) AS genre_names,
       (SELECT group_concat(gc.category_id) FROM game_categories gc
          WHERE gc.game_id = g.id) AS category_list
FROM games g
LEFT JOIN platforms p ON p.id = g.platform_id
"""

_ORDER = {
    "title": "g.sort_title COLLATE NOCASE ASC, g.id ASC",
    "title_desc": "g.sort_title COLLATE NOCASE DESC, g.id DESC",
    "added": "g.added_at DESC, g.id DESC",
    "last_played": "g.last_played_at IS NULL, g.last_played_at DESC, g.sort_title COLLATE NOCASE",
    "playtime": "g.playtime_seconds DESC, g.sort_title COLLATE NOCASE",
    "release": "g.release_date IS NULL, g.release_date DESC, g.sort_title COLLATE NOCASE",
}

_VIEW = {
    "all": "g.is_hidden = 0",
    "favorites": "g.is_hidden = 0 AND g.is_favorite = 1",
    "installed": "g.is_hidden = 0 AND g.install_status = 'installed'",
    "missing": "g.is_hidden = 0 AND g.install_status IN ('missing', 'not_installed')",
    "never_played": "g.is_hidden = 0 AND g.play_count = 0 AND g.playtime_seconds = 0",
    "hidden": "g.is_hidden = 1",
}


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _row_to_game(row: sqlite3.Row) -> Game:
    data = {key: row[key] for key in row.keys()}
    genres = data.pop("genre_names", None)
    categories = data.pop("category_list", None)
    data.pop("search_text", None)
    for key in _BOOL_FIELDS:
        data[key] = bool(data[key])
    game = Game(**data)
    game.genres = sorted(genres.split("\x1f"), key=str.casefold) if genres else []
    game.category_ids = sorted(int(x) for x in categories.split(",")) if categories else []
    return game


class GameRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ---------------------------------------------------------------- leitura
    def get(self, game_id: int) -> Game | None:
        row = self.db.query_one(_SELECT + " WHERE g.id = ?", (game_id,))
        return _row_to_game(row) if row else None

    def get_many(self, ids: Iterable[int]) -> list[Game]:
        ids = list(ids)
        if not ids:
            return []
        marks = ",".join("?" * len(ids))
        return [_row_to_game(r) for r in self.db.query_all(_SELECT + f" WHERE g.id IN ({marks})", tuple(ids))]

    def list(self, query: GameQuery | None = None) -> list[Game]:
        query = query or GameQuery()
        where = [_VIEW.get(query.view, _VIEW["all"])]
        if not query.include_minecraft:
            where.append(not_minecraft_sql("g"))
        params: list = []
        for word in normalize(query.text).split():
            where.append("g.search_text LIKE ? ESCAPE '\\'")
            params.append(f"%{_escape_like(word)}%")
        if query.platform_id is not None:
            where.append("g.platform_id = ?")
            params.append(query.platform_id)
        if query.category_id is not None:
            where.append("EXISTS (SELECT 1 FROM game_categories c WHERE c.game_id = g.id AND c.category_id = ?)")
            params.append(query.category_id)
        if query.genre:
            where.append(
                "EXISTS (SELECT 1 FROM game_genres gg JOIN genres ge ON ge.id = gg.genre_id "
                "WHERE gg.game_id = g.id AND ge.name = ? COLLATE NOCASE)"
            )
            params.append(query.genre)
        order = _ORDER.get(query.sort, _ORDER["title"])
        if query.pinned_first:
            # Fixados no topo, na ordem em que foram fixados; o resto segue a ordenação escolhida.
            order = "g.pinned_order IS NULL, g.pinned_order ASC, " + order
        sql = _SELECT + " WHERE " + " AND ".join(where) + " ORDER BY " + order
        if query.limit is not None:
            sql += " LIMIT ?"
            params.append(max(0, int(query.limit)))
        return [_row_to_game(r) for r in self.db.query_all(sql, tuple(params))]

    def external_ids(self, source: str) -> dict[str, int]:
        """ID na origem -> ID do jogo, para uma origem (consulta leve, sem montar os jogos)."""
        rows = self.db.query_all(
            "SELECT external_id, id FROM games WHERE source = ? AND external_id IS NOT NULL AND external_id != ''",
            (source,))
        return {r[0]: r[1] for r in rows}

    def list_all(self) -> list[Game]:
        """Todos os jogos, inclusive ocultos (importação e verificação de caminhos)."""
        return [_row_to_game(r) for r in self.db.query_all(_SELECT)]

    def set_install_statuses(self, statuses: dict[int, str]) -> int:
        """Grava a situação de vários jogos numa transação. Retorna quantos mudaram."""
        now = utc_now_iso()
        changed = 0
        with self.db.transaction() as conn:
            for game_id, status in statuses.items():
                cur = conn.execute(
                    "UPDATE games SET install_status = ?, path_checked_at = ? WHERE id = ? AND install_status != ?",
                    (status, now, game_id, status),
                )
                changed += cur.rowcount
                if not cur.rowcount:
                    conn.execute("UPDATE games SET path_checked_at = ? WHERE id = ?", (now, game_id))
        return changed

    def count(self, include_hidden: bool = True, include_minecraft: bool = True) -> int:
        where = [] if include_hidden else ["is_hidden = 0"]
        if not include_minecraft:
            where.append(not_minecraft_sql("games"))
        sql = "SELECT COUNT(*) FROM games" + (" WHERE " + " AND ".join(where) if where else "")
        return int(self.db.query_one(sql)[0])

    def find_by_target(self, target: str, exclude_id: int | None = None) -> list[Game]:
        rows = self.db.query_all(
            _SELECT + " WHERE g.launch_target = ? COLLATE NOCASE AND g.id IS NOT ?",
            (target.strip(), exclude_id),
        )
        return [_row_to_game(r) for r in rows]

    def used_genres(self) -> list[str]:
        rows = self.db.query_all(
            "SELECT DISTINCT ge.name FROM genres ge JOIN game_genres gg ON gg.genre_id = ge.id "
            "ORDER BY ge.name COLLATE NOCASE"
        )
        return [r[0] for r in rows]

    # ---------------------------------------------------------------- escrita
    @staticmethod
    def _search_text(game: Game) -> str:
        parts = [game.title, game.developer, game.publisher, " ".join(game.genres)]
        return normalize(" ".join(p for p in parts if p))

    def _values(self, game: Game) -> list:
        game.title = game.title.strip()
        game.sort_title = sort_key(game.title)
        values = []
        for col in _WRITABLE:
            value = getattr(game, col)
            if col in _BOOL_FIELDS:
                value = int(bool(value))
            elif isinstance(value, str):
                value = value.strip() or None
            values.append(value)
        return values

    def add(self, game: Game) -> Game:
        now = utc_now_iso()
        values = self._values(game)
        cols = ", ".join(_WRITABLE)
        marks = ", ".join("?" * len(_WRITABLE))
        with self.db.transaction() as conn:
            cur = conn.execute(
                f"INSERT INTO games ({cols}, search_text, added_at, updated_at) VALUES ({marks}, ?, ?, ?)",
                (*values, self._search_text(game), now, now),
            )
            game.id = int(cur.lastrowid)
            self._write_genres(conn, game.id, game.genres)
            self._write_categories(conn, game.id, game.category_ids)
        return self.get(game.id)  # type: ignore[return-value]

    def update(self, game: Game) -> Game:
        if game.id is None:
            raise ValueError("Jogo sem id não pode ser atualizado.")
        values = self._values(game)
        assignments = ", ".join(f"{c} = ?" for c in _WRITABLE)
        with self.db.transaction() as conn:
            cur = conn.execute(
                f"UPDATE games SET {assignments}, search_text = ?, updated_at = ? WHERE id = ?",
                (*values, self._search_text(game), utc_now_iso(), game.id),
            )
            if cur.rowcount == 0:
                raise LookupError("O jogo não existe mais na biblioteca.")
            self._write_genres(conn, game.id, game.genres)
            self._write_categories(conn, game.id, game.category_ids)
        return self.get(game.id)  # type: ignore[return-value]

    def delete(self, ids: Iterable[int]) -> list[Game]:
        games = self.get_many(ids)
        if not games:
            return []
        marks = ",".join("?" * len(games))
        with self.db.transaction() as conn:
            conn.execute(f"DELETE FROM games WHERE id IN ({marks})", tuple(g.id for g in games))
            conn.execute(
                "DELETE FROM genres WHERE id NOT IN (SELECT DISTINCT genre_id FROM game_genres)"
            )
        return games

    def set_flag(self, ids: Iterable[int], flag: str, value: bool) -> None:
        if flag not in ("is_favorite", "is_hidden"):
            raise ValueError(flag)
        ids = list(ids)
        if not ids:
            return
        marks = ",".join("?" * len(ids))
        self.db.execute(
            f"UPDATE games SET {flag} = ?, updated_at = ? WHERE id IN ({marks})",
            (int(value), utc_now_iso(), *ids),
        )

    def set_pinned(self, ids: Iterable[int], pinned: bool) -> None:
        """Fixa (no fim da fila dos fixados, sem mexer nos anteriores) ou desafixa."""
        ids = list(dict.fromkeys(ids))
        if not ids:
            return
        with self.db.transaction() as conn:
            if not pinned:
                marks = ",".join("?" * len(ids))
                conn.execute(f"UPDATE games SET pinned_order = NULL WHERE id IN ({marks})", tuple(ids))
                return
            row = conn.execute("SELECT MAX(pinned_order) FROM games").fetchone()
            next_order = (row[0] or 0) + 1
            for gid in ids:
                cur = conn.execute("UPDATE games SET pinned_order = ? WHERE id = ? AND pinned_order IS NULL",
                                   (next_order, gid))
                if cur.rowcount:
                    next_order += 1

    def set_category_membership(self, ids: Iterable[int], category_id: int, member: bool) -> None:
        ids = list(ids)
        with self.db.transaction() as conn:
            for gid in ids:
                if member:
                    conn.execute(
                        "INSERT OR IGNORE INTO game_categories (game_id, category_id) VALUES (?, ?)",
                        (gid, category_id),
                    )
                else:
                    conn.execute(
                        "DELETE FROM game_categories WHERE game_id = ? AND category_id = ?",
                        (gid, category_id),
                    )

    def set_install_status(self, game_id: int, status: str) -> None:
        self.db.execute(
            "UPDATE games SET install_status = ?, path_checked_at = ? WHERE id = ?",
            (status, utc_now_iso(), game_id),
        )

    def rebuild_search_text(self, only_missing: bool = True) -> int:
        sql = _SELECT + (" WHERE g.search_text = ''" if only_missing else "")
        games = [_row_to_game(r) for r in self.db.query_all(sql)]
        if not games:
            return 0
        with self.db.transaction() as conn:
            for game in games:
                conn.execute(
                    "UPDATE games SET search_text = ?, sort_title = ? WHERE id = ?",
                    (self._search_text(game), sort_key(game.title), game.id),
                )
        return len(games)

    @staticmethod
    def _write_genres(conn: sqlite3.Connection, game_id: int, genres: list[str]) -> None:
        conn.execute("DELETE FROM game_genres WHERE game_id = ?", (game_id,))
        for name in genres:
            conn.execute("INSERT OR IGNORE INTO genres (name) VALUES (?)", (name,))
            genre_id = conn.execute("SELECT id FROM genres WHERE name = ? COLLATE NOCASE", (name,)).fetchone()[0]
            conn.execute(
                "INSERT OR IGNORE INTO game_genres (game_id, genre_id) VALUES (?, ?)", (game_id, genre_id)
            )
        conn.execute("DELETE FROM genres WHERE id NOT IN (SELECT DISTINCT genre_id FROM game_genres)")

    @staticmethod
    def _write_categories(conn: sqlite3.Connection, game_id: int, category_ids: list[int]) -> None:
        conn.execute("DELETE FROM game_categories WHERE game_id = ?", (game_id,))
        for cid in set(category_ids):
            conn.execute(
                "INSERT INTO game_categories (game_id, category_id) "
                "SELECT ?, id FROM categories WHERE id = ?",
                (game_id, cid),
            )
