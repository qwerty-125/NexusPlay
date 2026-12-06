"""Integração com o BlueMaxima's Flashpoint (Infinity ou Ultimate).

O Nexus Play **não substitui** o Flashpoint: ele apenas
- localiza a instalação e lê, somente para consulta, o catálogo
  (``Data/flashpoint.sqlite``) e as playlists (``Data/Playlists/*.json``);
- abre os jogos pelo próprio Flashpoint Launcher, com a URL oficial que o
  Launcher oferece em “Copiar URL de atalho”: ``flashpoint://run/<id>``.

O Launcher continua responsável por baixar os dados do jogo, iniciar os
servidores e escolher o player correto. Nenhum arquivo do Flashpoint é
alterado e nada é baixado da internet pelo Nexus Play.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import string
import threading
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("nexus.flashpoint")

LAUNCHER_RELATIVE = Path("Launcher") / "Flashpoint.exe"
DATABASE_RELATIVE = Path("Data") / "flashpoint.sqlite"
PLAYERS_FOLDER = "FPSoftware"     # players usados pelos jogos (Flash, navegadores, plugins…)
SCHEME = "flashpoint"

LIBRARY_LABELS = {"arcade": "Jogos", "theatre": "Animações"}
LIBRARY_SINGULAR = {"arcade": "Jogo", "theatre": "Animação"}

_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_REQUIRED_COLUMNS = {"id", "title", "library", "developer", "publisher", "releaseDate",
                     "originalDescription", "tagsStr", "extreme", "broken"}


class FlashpointError(Exception):
    """Erro com mensagem pronta para o usuário."""


def is_game_id(value: str | None) -> bool:
    return bool(value and _UUID_RE.match(value.strip()))


def run_url(game_id: str) -> str:
    """URL oficial do Launcher para abrir um jogo."""
    return f"{SCHEME}://run/{game_id}"


def open_url(game_id: str) -> str:
    """URL oficial do Launcher para mostrar o jogo (sem abrir)."""
    return f"{SCHEME}://open/{game_id}"


# ----------------------------------------------------------------- instalação
@dataclass
class FlashpointInstall:
    root: Path
    version: str
    show_extreme: bool = False
    images_dir: Path | None = None
    playlists_dir: Path | None = None
    protocol_command: str | None = None   # comando registrado no Windows para flashpoint://

    @property
    def launcher(self) -> Path:
        return self.root / LAUNCHER_RELATIVE

    @property
    def database(self) -> Path:
        return self.root / DATABASE_RELATIVE

    @property
    def players_dir(self) -> Path:
        return self.root / PLAYERS_FOLDER

    @property
    def protocol_ok(self) -> bool:
        """O Windows abre ``flashpoint://`` com o Launcher desta instalação."""
        cmd = (self.protocol_command or "").casefold().replace("/", "\\")
        return bool(cmd) and str(self.launcher).casefold() in cmd

    @property
    def edition(self) -> str:
        v = self.version.casefold()
        if "infinity" in v:
            return "Infinity"
        if "ultimate" in v:
            return "Ultimate"
        return ""


def _read_json(path: Path) -> dict:
    try:
        with open(path, encoding="utf-8-sig") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def protocol_command() -> str | None:
    """Comando que o Windows usa para abrir links ``flashpoint://``."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{SCHEME}\shell\open\command") as key:
            value, _ = winreg.QueryValueEx(key, "")
            return str(value) if value else None
    except OSError:
        return None


def _root_from_command(command: str | None) -> Path | None:
    if not command:
        return None
    match = re.match(r'\s*"([^"]+)"|\s*(\S+)', command)
    if not match:
        return None
    exe = Path(match.group(1) or match.group(2))
    if exe.name.casefold() == "flashpoint.exe" and exe.parent.name.casefold() == "launcher":
        return exe.parent.parent
    return None


def load_install(path: str | Path, command: str | None = None) -> FlashpointInstall:
    """Valida uma pasta do Flashpoint. Aceita a pasta principal ou a do Launcher."""
    root = Path(path)
    if root.name.casefold() == "launcher" and (root / "Flashpoint.exe").is_file():
        root = root.parent
    if not root.is_dir():
        raise FlashpointError(f"A pasta não foi encontrada: {root}")
    if not (root / LAUNCHER_RELATIVE).is_file():
        raise FlashpointError(
            "Esta pasta não parece ser do Flashpoint: o arquivo Launcher\\Flashpoint.exe não foi encontrado.")
    if not (root / DATABASE_RELATIVE).is_file():
        raise FlashpointError(
            "O catálogo do Flashpoint (Data\\flashpoint.sqlite) não foi encontrado. "
            "Abra o Flashpoint uma vez para que ele termine a instalação.")
    try:
        version = (root / "version.txt").read_text(encoding="utf-8-sig").strip()
    except OSError:
        version = ""
    prefs = _read_json(root / "preferences.json")

    def pref_dir(key: str, default: str) -> Path:
        value = prefs.get(key) or default
        p = Path(value)
        return p if p.is_absolute() else root / p

    return FlashpointInstall(
        root=root,
        version=version or "Flashpoint",
        show_extreme=bool(prefs.get("browsePageShowExtreme", False)),
        images_dir=pref_dir("imageFolderPath", "Data/Images"),
        playlists_dir=pref_dir("playlistFolderPath", "Data/Playlists"),
        protocol_command=command if command is not None else protocol_command(),
    )


def candidate_roots(command: str | None = None) -> list[Path]:
    """Lugares onde o Flashpoint costuma ficar, do mais provável ao menos."""
    found: list[Path] = []
    from_protocol = _root_from_command(command if command is not None else protocol_command())
    if from_protocol is not None:
        found.append(from_protocol)
    home = Path.home()
    found += [home / "Flashpoint", home / "Downloads" / "Flashpoint", home / "Desktop" / "Flashpoint"]
    if os.name == "nt":
        for letter in string.ascii_uppercase[2:]:
            drive = Path(f"{letter}:\\")
            if drive.exists():
                found += [drive / "Flashpoint", drive / "Games" / "Flashpoint", drive / "Jogos" / "Flashpoint"]
    unique: list[Path] = []
    seen: set[str] = set()
    for p in found:
        key = str(p).casefold()
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def detect(configured: str | None = None, command: str | None = None) -> FlashpointInstall | None:
    """Pasta configurada pelo usuário; senão, a registrada para ``flashpoint://``
    e locais comuns."""
    command = command if command is not None else protocol_command()
    if configured:
        try:
            return load_install(configured, command)
        except FlashpointError as exc:
            log.warning("Pasta do Flashpoint configurada inválida: %s", exc)
            return None
    for root in candidate_roots(command):
        try:
            if (root / LAUNCHER_RELATIVE).is_file():
                return load_install(root, command)
        except (FlashpointError, OSError):
            continue
    return None


# -------------------------------------------------------------------- catálogo
@dataclass
class FPGame:
    id: str
    title: str
    library: str = "arcade"
    platform: str = ""
    developer: str = ""
    publisher: str = ""
    release_date: str = ""
    description: str = ""
    series: str = ""
    tags: list[str] = field(default_factory=list)
    extreme: bool = False
    broken: bool = False
    play_mode: str = ""
    playtime: int = 0            # segundos, registrados pelo próprio Flashpoint
    play_count: int = 0
    last_played: str | None = None

    @property
    def library_label(self) -> str:
        return LIBRARY_SINGULAR.get(self.library, self.library.capitalize())

    @property
    def year(self) -> str:
        m = re.match(r"(\d{4})", self.release_date or "")
        return m.group(1) if m else ""


@dataclass
class Playlist:
    id: str
    title: str
    description: str
    author: str
    library: str
    extreme: bool
    game_ids: list[str]


class FlashpointCatalog:
    """Leitura do catálogo do Flashpoint, sempre em modo somente leitura."""

    def __init__(self, install: FlashpointInstall) -> None:
        self.install = install
        self._lock = threading.Lock()
        self._conn: sqlite3.Connection | None = None
        self._columns: set[str] = set()

    # ------------------------------------------------------------ conexão
    def open(self) -> "FlashpointCatalog":
        uri = self.install.database.resolve().as_uri() + "?mode=ro"
        try:
            conn = sqlite3.connect(uri, uri=True, check_same_thread=False, timeout=5)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only = ON")
            columns = {r[1] for r in conn.execute("PRAGMA table_info(game)")}
        except sqlite3.Error as exc:
            raise FlashpointError(f"Não foi possível ler o catálogo do Flashpoint: {exc}") from exc
        missing = _REQUIRED_COLUMNS - columns
        if missing:
            conn.close()
            raise FlashpointError(
                "Esta versão do Flashpoint usa um catálogo em formato diferente do esperado "
                f"(faltam: {', '.join(sorted(missing))}). Atualize o Flashpoint ou o Nexus Play.")
        self._conn, self._columns = conn, columns
        return self

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def _query(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        if self._conn is None:
            self.open()
        with self._lock:
            try:
                return self._conn.execute(sql, params).fetchall()  # type: ignore[union-attr]
            except sqlite3.Error as exc:
                raise FlashpointError(f"Erro ao ler o catálogo do Flashpoint: {exc}") from exc

    def _select(self) -> str:
        optional = [c for c in ("platformName", "series", "playMode", "playtime", "playCounter", "lastPlayed")
                    if c in self._columns]
        cols = ["id", "title", "library", "developer", "publisher", "releaseDate", "originalDescription",
                "tagsStr", "extreme", "broken", *optional]
        return "SELECT " + ", ".join(cols) + " FROM game"

    @staticmethod
    def _to_game(row: sqlite3.Row) -> FPGame:
        keys = row.keys()

        def get(name, default=None):
            return row[name] if name in keys and row[name] is not None else default

        tags = [t.strip() for t in (get("tagsStr", "") or "").split(";") if t.strip()]
        return FPGame(
            id=row["id"], title=(row["title"] or "").strip() or row["id"],
            library=get("library", "arcade"), platform=get("platformName", "") or "",
            developer=get("developer", ""), publisher=get("publisher", ""),
            release_date=get("releaseDate", ""), description=get("originalDescription", ""),
            series=get("series", ""), tags=tags, extreme=bool(get("extreme", 0)),
            broken=bool(get("broken", 0)), play_mode=get("playMode", ""),
            playtime=int(get("playtime", 0) or 0), play_count=int(get("playCounter", 0) or 0),
            last_played=get("lastPlayed"),
        )

    def _extreme_clause(self, include_extreme: bool | None) -> str:
        include = self.install.show_extreme if include_extreme is None else include_extreme
        return "" if include else " AND extreme = 0"

    # ------------------------------------------------------------- consultas
    def count(self) -> int:
        return int(self._query("SELECT COUNT(*) FROM game")[0][0])

    def library_counts(self) -> dict[str, int]:
        return {r[0]: int(r[1]) for r in self._query("SELECT library, COUNT(*) FROM game GROUP BY library")}

    def platforms(self) -> list[tuple[str, int]]:
        if "platformName" not in self._columns:
            return []
        rows = self._query(
            "SELECT platformName, COUNT(*) FROM game WHERE platformName IS NOT NULL AND platformName <> '' "
            "GROUP BY platformName ORDER BY COUNT(*) DESC")
        return [(r[0], int(r[1])) for r in rows]

    def search(self, text: str = "", *, library: str | None = None, platform: str | None = None,
               limit: int = 200, include_extreme: bool | None = None) -> list[FPGame]:
        """Busca por título (inclui títulos alternativos), desenvolvedora ou série."""
        if self._conn is None:
            self.open()
        sql = self._select() + " WHERE 1=1" + self._extreme_clause(include_extreme)
        params: list = []
        words = text.split()
        for word in words[:6]:
            like = f"%{word.replace('%', '').replace('_', '')}%"
            sql += " AND (title LIKE ? OR alternateTitles LIKE ? OR developer LIKE ? OR series LIKE ?)"
            params += [like, like, like, like]
        if library:
            sql += " AND library = ?"
            params.append(library)
        if platform and "platformName" in self._columns:
            sql += " AND platformName = ?"
            params.append(platform)
        phrase = " ".join(words).replace("%", "").replace("_", "")
        if phrase:
            # Primeiro os títulos que começam com o texto, depois os que o contêm.
            sql += " ORDER BY (title LIKE ?) DESC, (title LIKE ?) DESC, title COLLATE NOCASE LIMIT ?"
            params += [f"{phrase}%", f"%{phrase}%"]
        else:
            sql += " ORDER BY title COLLATE NOCASE LIMIT ?"
        params.append(max(1, int(limit)))
        return [self._to_game(r) for r in self._query(sql, tuple(params))]

    def get_many(self, ids: list[str], include_extreme: bool | None = True) -> list[FPGame]:
        """Jogos pelos IDs, na mesma ordem (IDs inexistentes são ignorados)."""
        if self._conn is None:
            self.open()
        found: dict[str, FPGame] = {}
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            marks = ",".join("?" * len(chunk))
            sql = self._select() + f" WHERE id IN ({marks})" + self._extreme_clause(include_extreme)
            for row in self._query(sql, tuple(chunk)):
                found[row["id"]] = self._to_game(row)
        return [found[i] for i in ids if i in found]

    def get(self, game_id: str) -> FPGame | None:
        result = self.get_many([game_id])
        return result[0] if result else None

    def recently_played(self, limit: int = 100) -> list[FPGame]:
        if "lastPlayed" not in self._columns:
            return []
        if self._conn is None:
            self.open()
        sql = (self._select() + " WHERE lastPlayed IS NOT NULL" + self._extreme_clause(None)
               + " ORDER BY lastPlayed DESC LIMIT ?")
        return [self._to_game(r) for r in self._query(sql, (limit,))]

    # -------------------------------------------------------------- playlists
    def playlists(self) -> list[Playlist]:
        folder = self.install.playlists_dir
        if folder is None or not folder.is_dir():
            return []
        result: list[Playlist] = []
        for path in sorted(folder.glob("*.json")):
            data = _read_json(path)
            games = data.get("games")
            if not data.get("id") or not isinstance(games, list):
                continue
            entries = sorted((g for g in games if isinstance(g, dict) and g.get("gameId")),
                             key=lambda g: g.get("order", 0))
            extreme = bool(data.get("extreme", False))
            if extreme and not self.install.show_extreme:
                continue
            result.append(Playlist(
                id=str(data["id"]), title=str(data.get("title") or path.stem).strip() or path.stem,
                description=str(data.get("description") or "").strip(), author=str(data.get("author") or "").strip(),
                library=str(data.get("library") or ""), extreme=extreme,
                game_ids=[str(g["gameId"]) for g in entries],
            ))
        # Favoritos primeiro, depois em ordem alfabética.
        result.sort(key=lambda p: (p.title.casefold() != "favorites", p.title.casefold()))
        return result

    # ---------------------------------------------------------------- imagens
    def image_paths(self, game_id: str) -> tuple[str | None, str | None]:
        """Capa (logo) e imagem de fundo (screenshot) já baixadas pelo Flashpoint.
        O Nexus Play não baixa imagens: usa só as que existem no computador."""
        base = self.install.images_dir
        if base is None or len(game_id) < 4:
            return None, None

        def find(kind: str) -> str | None:
            folder = base / kind / game_id[:2] / game_id[2:4]
            for ext in (".png", ".jpg", ".jpeg", ".webp"):
                p = folder / f"{game_id}{ext}"
                if p.is_file() and p.stat().st_size > 0:
                    return str(p)
            return None

        try:
            return find("Logos"), find("Screenshots")
        except OSError:
            return None, None
