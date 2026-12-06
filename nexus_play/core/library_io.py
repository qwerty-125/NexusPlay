"""Exportação e importação da lista de jogos (JSON e CSV).

* **JSON** (formato do Nexus Play): jogos com todas as informações, categorias,
  emuladores/players usados e, opcionalmente, o histórico de sessões — com ele o
  tempo de jogo é levado junto.
* **CSV** (separado por ponto e vírgula, UTF-8 com BOM, abre direto no Excel):
  uma linha por jogo. Serve para planilhas e para trazer listas feitas à mão;
  como não tem o histórico de sessões, o tempo de jogo de um CSV não é importado.

Imagens não fazem parte da lista (para levá-las, use o backup completo).

A importação é feita em duas etapas: ``read_import`` lê e confere o arquivo sem
alterar nada (novos, já existentes, inválidos com o motivo); ``apply_import``
grava o que foi aprovado.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

from nexus_play.core.models import LAUNCH_TYPE_SHORT, LAUNCH_TYPES, PLATFORM_KINDS, Game, Platform
from nexus_play.core.text import normalize, parse_iso
from nexus_play.core.validation import EXECUTABLE_EXTENSIONS, normalize_release_date, parse_genres, validate_game
from nexus_play.data.database import utc_now_iso

log = logging.getLogger("nexus.library_io")

FORMAT = "nexus-play-library"
FORMAT_VERSION = 1
MAX_IMPORT_BYTES = 50 * 1024 * 1024
SESSION_REASONS = {"normal", "crash", "app_closed", "recovered", "too_short"}
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")

# Colunas do CSV: chave interna -> cabeçalho gravado.
CSV_COLUMNS: list[tuple[str, str]] = [
    ("title", "Nome"),
    ("launch_type", "Tipo"),
    ("launch_target", "Destino"),
    ("launch_args", "Argumentos"),
    ("working_dir", "Pasta de trabalho"),
    ("install_dir", "Pasta do jogo"),
    ("monitor_process", "Processo do jogo"),
    ("run_as_admin", "Administrador"),
    ("platform", "Plataforma"),
    ("developer", "Desenvolvedora"),
    ("publisher", "Publicadora"),
    ("release_date", "Lançamento"),
    ("genres", "Gêneros"),
    ("categories", "Categorias"),
    ("is_favorite", "Favorito"),
    ("is_hidden", "Oculto"),
    ("rating", "Nota"),
    ("playtime_seconds", "Tempo de jogo (segundos)"),
    ("playtime_text", "Tempo de jogo"),
    ("play_count", "Vezes jogado"),
    ("last_played_at", "Última vez"),
    ("added_at", "Adicionado em"),
    ("source", "Origem"),
    ("external_id", "ID na origem"),
    ("description", "Descrição"),
    ("notes", "Notas"),
]

# Cabeçalhos aceitos na importação (sem acento, minúsculas) -> chave interna.
_HEADER_ALIASES: dict[str, str] = {}
for _key, _header in CSV_COLUMNS:
    _HEADER_ALIASES[normalize(_header)] = _key
    _HEADER_ALIASES[_key] = _key
_HEADER_ALIASES.update({
    "titulo": "title", "jogo": "title", "name": "title",
    "tipo de inicializacao": "launch_type", "type": "launch_type",
    "caminho": "launch_target", "arquivo": "launch_target", "endereco": "launch_target", "link": "launch_target",
    "target": "launch_target", "path": "launch_target",
    "args": "launch_args", "desenvolvedor": "developer", "editora": "publisher",
    "data de lancamento": "release_date", "ano": "release_date",
    "genero": "genres", "categoria": "categories", "observacoes": "notes", "descricao": "description",
    "tempo de jogo": "playtime_text", "platform": "platform",
})

_TYPE_ALIASES: dict[str, str] = {}
for _key in LAUNCH_TYPES:
    _TYPE_ALIASES[_key] = _key
    _TYPE_ALIASES[normalize(LAUNCH_TYPES[_key])] = _key
    _TYPE_ALIASES[normalize(LAUNCH_TYPE_SHORT[_key])] = _key
_TYPE_ALIASES.update({"programa": "executable", "exe": "executable", "url": "url", "site": "url",
                      "navegador": "url", "loja": "protocol", "protocolo": "protocol", "emulador": "emulator",
                      "rom": "emulator"})

_TRUE = {"1", "sim", "s", "x", "true", "yes", "verdadeiro", "y"}
_FALSE = {"", "0", "nao", "n", "false", "no", "falso"}


class LibraryIOError(Exception):
    """Erro com mensagem pronta para o usuário."""


@dataclass
class ExportSummary:
    path: Path
    games: int
    sessions: int


@dataclass
class ImportRow:
    line: int                       # linha do CSV ou posição no JSON (a partir de 1)
    title: str
    game: Game | None
    platform_name: str | None = None
    category_names: list[str] = field(default_factory=list)
    sessions: list[dict] = field(default_factory=list)
    status: str = "new"             # new | duplicate | invalid
    message: str = ""
    existing_id: int | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class ImportPlan:
    path: Path
    format: str                     # json | csv
    rows: list[ImportRow]
    platforms: dict[str, dict] = field(default_factory=dict)     # nome (casefold) -> definição do JSON
    categories: dict[str, dict] = field(default_factory=dict)    # nome (casefold) -> {name, color}
    notes: list[str] = field(default_factory=list)

    def count(self, status: str) -> int:
        return sum(1 for r in self.rows if r.status == status)

    @property
    def sessions(self) -> int:
        return sum(len(r.sessions) for r in self.rows if r.status == "new")


@dataclass
class ImportSummary:
    added: int = 0
    updated: int = 0
    skipped: int = 0
    invalid: int = 0
    sessions: int = 0
    errors: list[str] = field(default_factory=list)


# ================================================================== exportação
def _game_dict(game: Game, categories: dict[int, str], sessions) -> dict:
    data = {
        "title": game.title, "launch_type": game.launch_type, "launch_target": game.launch_target,
        "launch_args": game.launch_args, "working_dir": game.working_dir, "install_dir": game.install_dir,
        "monitor_process": game.monitor_process, "run_as_admin": bool(game.run_as_admin),
        "platform": game.platform_name, "developer": game.developer, "publisher": game.publisher,
        "release_date": game.release_date, "genres": list(game.genres),
        "categories": [categories[c] for c in game.category_ids if c in categories],
        "is_favorite": bool(game.is_favorite), "is_hidden": bool(game.is_hidden), "rating": game.rating,
        "description": game.description, "notes": game.notes, "source": game.source,
        "external_id": game.external_id, "playtime_seconds": game.playtime_seconds,
        "play_count": game.play_count, "last_played_at": game.last_played_at, "added_at": game.added_at,
    }
    if sessions is not None:
        data["sessions"] = [
            {"started_at": s.started_at, "ended_at": s.ended_at, "duration_seconds": s.duration_seconds,
             "exit_code": s.exit_code, "ended_reason": s.ended_reason}
            for s in sessions
        ]
    return data


def _csv_safe(value) -> str:
    """Texto para célula CSV. Valores que o Excel trataria como fórmula ganham
    um apóstrofo na frente (retirado de novo na importação)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Sim" if value else "Não"
    text = str(value)
    if text.startswith(_FORMULA_START):
        return "'" + text
    return text


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".parcial")
    try:
        temp.write_bytes(data)
        os.replace(temp, path)
    except OSError as exc:
        temp.unlink(missing_ok=True)
        raise LibraryIOError(f"Não foi possível gravar o arquivo: {exc}") from exc


def export_library(library, sessions_repo, path: Path, game_ids: list[int] | None = None, *,
                   include_history: bool = True, app_version: str = "") -> ExportSummary:
    """Grava a lista em ``path`` (.json ou .csv). ``game_ids`` limita aos jogos
    escolhidos; sem ele, exporta todos (inclusive ocultos)."""
    from nexus_play.core.text import format_duration

    path = Path(path)
    kind = path.suffix.casefold()
    if kind not in (".json", ".csv"):
        raise LibraryIOError("Escolha um arquivo .json ou .csv.")
    games = library.games.get_many(game_ids) if game_ids is not None else library.query_all_for_import()
    games.sort(key=lambda g: (g.sort_title or g.title.casefold(), g.id or 0))
    categories = {c.id: c.name for c in library.list_categories()}
    history = (sessions_repo.closed_by_game([g.id for g in games])
               if include_history and kind == ".json" else {})
    sessions_total = 0
    if kind == ".json":
        used_platforms = {g.platform_name.casefold() for g in games if g.platform_name}
        platforms = [
            {"name": p.name, "kind": p.kind, "executable": p.executable, "args_template": p.args_template,
             "working_dir": p.working_dir, "extensions": p.extensions, "preset": p.preset}
            for p in library.list_platforms() if not p.is_builtin and p.name.casefold() in used_platforms
        ]
        used_categories = {name for g in games for name in (categories.get(c) for c in g.category_ids) if name}
        cats = [{"name": c.name, "color": c.color} for c in library.list_categories() if c.name in used_categories]
        items = []
        for game in games:
            game_sessions = history.get(game.id, []) if include_history else None
            sessions_total += len(game_sessions or [])
            items.append(_game_dict(game, categories, game_sessions))
        document = {"format": FORMAT, "format_version": FORMAT_VERSION, "app_version": app_version,
                    "exported_at": utc_now_iso(), "includes_history": include_history,
                    "platforms": platforms, "categories": cats, "games": items}
        _write_atomic(path, json.dumps(document, ensure_ascii=False, indent=2).encode("utf-8"))
    else:
        buffer = io.StringIO()
        writer = csv.writer(buffer, delimiter=";", quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
        writer.writerow([header for _key, header in CSV_COLUMNS])
        for game in games:
            data = _game_dict(game, categories, None)
            data["genres"] = "; ".join(game.genres)
            data["categories"] = "; ".join(data["categories"])
            data["playtime_text"] = format_duration(game.playtime_seconds) if game.playtime_seconds else ""
            writer.writerow([_csv_safe(data.get(key)) for key, _header in CSV_COLUMNS])
        _write_atomic(path, buffer.getvalue().encode("utf-8-sig"))
    log.info("Lista exportada: %s (%d jogos, %d sessões)", path, len(games), sessions_total)
    return ExportSummary(path, len(games), sessions_total)


# ================================================================== importação
def _text(value, limit: int | None = None) -> str | None:
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        return None
    value = value.strip()
    if len(value) > 1 and value[0] == "'" and value[1:].startswith(_FORMULA_START):
        value = value[1:]
    if limit is not None:
        value = value[:limit]
    return value or None


def _bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = normalize(str(value or ""))
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise ValueError(f"valor “{value}” não é sim/não")


def _int(value) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("número inválido")
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip().replace(".", "").replace(",", ".")
    return int(float(text)) if text else None


def _list(value) -> list[str]:
    if isinstance(value, list):
        return [" ".join(str(v).split())[:60] for v in value if isinstance(v, (str, int)) and str(v).strip()]
    return parse_genres(_text(value))


def guess_launch_type(target: str) -> str:
    lower = target.strip().casefold()
    if lower.startswith(("http://", "https://")):
        return "url"
    if "://" in lower or (":" in lower and not (len(lower) > 1 and lower[1] == ":")):
        return "protocol"
    return "executable" if Path(lower).suffix in EXECUTABLE_EXTENSIONS else "file"


def _build_row(index: int, data: dict, *, with_sessions: bool) -> ImportRow:
    title = _text(data.get("title"), 300) or ""
    row = ImportRow(line=index, title=title or "(sem nome)", game=None)
    try:
        target = _text(data.get("launch_target"), 4000) or ""
        raw_type = _text(data.get("launch_type"))
        if raw_type:
            launch_type = _TYPE_ALIASES.get(normalize(raw_type))
            if launch_type is None:
                raise ValueError(f"tipo de inicialização desconhecido (“{raw_type}”)")
        else:
            launch_type = guess_launch_type(target) if target else "executable"
        rating = _int(data.get("rating"))
        game = Game(
            title=title, launch_type=launch_type, launch_target=target,
            launch_args=_text(data.get("launch_args"), 2000), working_dir=_text(data.get("working_dir")),
            install_dir=_text(data.get("install_dir")), monitor_process=_text(data.get("monitor_process"), 255),
            run_as_admin=_bool(data.get("run_as_admin") or False),
            developer=_text(data.get("developer")), publisher=_text(data.get("publisher")),
            description=_text(data.get("description")), notes=_text(data.get("notes")),
            is_favorite=_bool(data.get("is_favorite") or False), is_hidden=_bool(data.get("is_hidden") or False),
            rating=rating, source=_text(data.get("source"), 40) or "import",
            external_id=_text(data.get("external_id"), 200),
            genres=_list(data.get("genres")),
            play_count=max(0, _int(data.get("play_count")) or 0),
        )
    except (ValueError, TypeError) as exc:
        row.status, row.message = "invalid", f"Dado inválido: {exc}."
        return row
    if game.external_id is None and game.source not in ("manual", "scan", "import"):
        game.source = "import"          # origem de loja sem ID não teria como evitar duplicatas
    release = _text(data.get("release_date"))
    if release:
        try:
            game.release_date = normalize_release_date(release.split("T")[0])
        except ValueError:
            row.warnings.append(f"Data de lançamento “{release}” ignorada (formato não reconhecido).")
    last = _text(data.get("last_played_at"))
    if last and parse_iso(last):
        game.last_played_at = parse_iso(last).replace(microsecond=0).isoformat()
    result = validate_game(game, check_files=False)
    if not result.ok:
        row.status = "invalid"
        row.message = next(iter(result.errors.values()))
        return row
    row.game = game
    row.platform_name = _text(data.get("platform"), 80)
    row.category_names = _list(data.get("categories"))
    if with_sessions:
        sessions = data.get("sessions")
        if isinstance(sessions, list):
            for s in sessions:
                try:
                    started = parse_iso(s.get("started_at"))
                    reason = s.get("ended_reason")
                    duration = int(s.get("duration_seconds"))
                    if started is None or reason not in SESSION_REASONS or duration < 0:
                        raise ValueError
                    ended = parse_iso(s.get("ended_at"))
                    row.sessions.append({
                        "started_at": started.isoformat(), "ended_at": ended.isoformat() if ended else None,
                        "duration_seconds": duration, "ended_reason": reason,
                        "exit_code": s.get("exit_code") if isinstance(s.get("exit_code"), int) else None})
                except (AttributeError, TypeError, ValueError):
                    row.warnings.append("Uma sessão do histórico com dados inválidos foi ignorada.")
    return row


def _read_bytes(path: Path) -> bytes:
    if not path.is_file():
        raise LibraryIOError(f"Arquivo não encontrado: {path}")
    try:
        if path.stat().st_size > MAX_IMPORT_BYTES:
            raise LibraryIOError("O arquivo é grande demais para uma lista de jogos (limite de 50 MB).")
        return path.read_bytes()
    except OSError as exc:
        raise LibraryIOError(f"Não foi possível ler o arquivo: {exc}") from exc


def _parse_json(path: Path, raw: bytes) -> ImportPlan:
    try:
        document = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LibraryIOError(f"O arquivo JSON é inválido ({exc}).") from exc
    if not isinstance(document, dict) or document.get("format") != FORMAT:
        raise LibraryIOError("Este JSON não é uma lista exportada pelo Nexus Play.")
    version = document.get("format_version")
    if not isinstance(version, int) or version > FORMAT_VERSION:
        raise LibraryIOError("Esta lista foi exportada por uma versão mais nova do Nexus Play.")
    games = document.get("games")
    if not isinstance(games, list):
        raise LibraryIOError("A lista não contém jogos.")
    plan = ImportPlan(path, "json", [])
    for p in document.get("platforms") or []:
        if isinstance(p, dict) and _text(p.get("name")):
            plan.platforms[_text(p["name"]).casefold()] = p
    for c in document.get("categories") or []:
        if isinstance(c, dict) and _text(c.get("name")):
            plan.categories[_text(c["name"]).casefold()] = c
    for i, item in enumerate(games, start=1):
        if not isinstance(item, dict):
            plan.rows.append(ImportRow(i, "(item inválido)", None, status="invalid", message="Item ilegível."))
            continue
        plan.rows.append(_build_row(i, item, with_sessions=True))
    if not document.get("includes_history", True):
        plan.notes.append("Esta lista foi exportada sem o histórico de sessões: o tempo de jogo não vem junto.")
    return plan


def _parse_csv(path: Path, raw: bytes) -> ImportPlan:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - cp1252 decodifica quase tudo
        raise LibraryIOError("Não foi possível ler o texto do arquivo.")
    sample = text[:20000]
    try:
        dialect = csv.Sniffer().sniff(sample.splitlines()[0] if sample else "", delimiters=";,\t")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ";"
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    try:
        header = next(reader)
    except StopIteration as exc:
        raise LibraryIOError("O arquivo CSV está vazio.") from exc
    keys = [_HEADER_ALIASES.get(normalize(h)) for h in header]
    if "title" not in keys or "launch_target" not in keys:
        raise LibraryIOError("O CSV precisa ter pelo menos as colunas “Nome” e “Destino” (caminho, link ou "
                             "endereço do jogo) na primeira linha.")
    plan = ImportPlan(path, "csv", [])
    playtime_seen = False
    for line_no, values in enumerate(reader, start=2):
        if not any(v.strip() for v in values):
            continue
        data = {key: values[i] for i, key in enumerate(keys) if key and i < len(values)}
        if (data.get("playtime_seconds") or "").strip() not in ("", "0"):
            playtime_seen = True
        plan.rows.append(_build_row(line_no, data, with_sessions=False))
    ignored = [h for h, k in zip(header, keys) if not k and h.strip()]
    if ignored:
        plan.notes.append("Colunas não reconhecidas (ignoradas): " + ", ".join(ignored[:8]) + ".")
    if playtime_seen:
        plan.notes.append("O tempo de jogo do CSV não é importado, porque o CSV não traz o histórico de "
                          "sessões. Para levar o tempo de jogo, exporte e importe em JSON.")
    return plan


def read_import(path: Path, library) -> ImportPlan:
    """Lê o arquivo e classifica cada jogo (novo, já na biblioteca, inválido)
    sem alterar nada."""
    path = Path(path)
    raw = _read_bytes(path)
    if path.suffix.casefold() == ".json":
        plan = _parse_json(path, raw)
    elif path.suffix.casefold() in (".csv", ".txt"):
        plan = _parse_csv(path, raw)
    else:
        raise LibraryIOError("Escolha um arquivo .json ou .csv.")
    by_external: dict[tuple[str, str], int] = {}
    by_target: dict[tuple[str, str], int] = {}
    for game in library.query_all_for_import():
        if game.external_id:
            by_external[(game.source, game.external_id)] = game.id
        by_target[(game.launch_type, game.launch_target.strip().casefold())] = game.id
    seen: set[tuple[str, str]] = set()
    for row in plan.rows:
        if row.game is None:
            continue
        key = (row.game.launch_type, row.game.launch_target.strip().casefold())
        existing = by_target.get(key)
        if existing is None and row.game.external_id:
            existing = by_external.get((row.game.source, row.game.external_id))
        if existing is not None:
            row.status, row.existing_id = "duplicate", existing
            row.message = "Já está na biblioteca."
        elif key in seen:
            row.status, row.message = "invalid", "Repetido no próprio arquivo."
        seen.add(key)
    if not plan.rows:
        raise LibraryIOError("O arquivo não tem nenhum jogo.")
    return plan


def _ensure_platform(library, name: str, definition: dict | None, summary: ImportSummary) -> str:
    """Garante a plataforma pelo nome. Emuladores do JSON são criados com o
    programa informado (sem exigir que exista neste computador); os que já
    existem aqui não são alterados."""
    from nexus_play.core.emulators import EmulatorError, format_extensions, parse_extensions, validate_platform

    existing = library.platforms.get_by_name(name)
    if existing is not None:
        return existing.name
    if definition and _text(definition.get("executable")):
        kind = definition.get("kind") if definition.get("kind") in PLATFORM_KINDS else "emulator"
        platform = Platform(name=name, kind=kind, executable=_text(definition.get("executable")),
                            args_template=_text(definition.get("args_template")),
                            working_dir=_text(definition.get("working_dir")),
                            extensions=_text(definition.get("extensions")), preset=_text(definition.get("preset")))
        try:
            validate_platform(platform, check_files=False)
            platform.extensions = format_extensions(parse_extensions(platform.extensions)) or None
            library.platforms.save_player(platform)
            return name
        except (EmulatorError, ValueError) as exc:
            summary.errors.append(f"Emulador “{name}” criado sem programa: {exc}")
    kind = (definition or {}).get("kind")
    library.platforms.get_or_create(name, kind if kind in PLATFORM_KINDS else "other")
    return name


def apply_import(plan: ImportPlan, library, sessions_repo, *, update_existing: bool = False) -> ImportSummary:
    """Grava os jogos novos (e atualiza os existentes, se pedido). Um jogo com
    erro não impede os demais."""
    from nexus_play.core.library import LibraryError
    from nexus_play.data.repositories.categories import CategoryError

    summary = ImportSummary(invalid=plan.count("invalid"))
    category_ids = {c.name.casefold(): c.id for c in library.list_categories()}

    def resolve_categories(names: list[str]) -> list[int]:
        ids = []
        for name in names:
            key = name.casefold()
            if key not in category_ids:
                color = (plan.categories.get(key) or {}).get("color")
                try:
                    category_ids[key] = library.categories.add(name, color if isinstance(color, str) else None).id
                except CategoryError:
                    try:
                        category_ids[key] = library.categories.add(name).id
                    except CategoryError as exc:
                        summary.errors.append(f"Categoria “{name}” não criada: {exc}")
                        continue
            ids.append(category_ids[key])
        return ids

    with library.batch():
        for row in plan.rows:
            if row.game is None or row.status == "invalid":
                continue
            try:
                if row.status == "duplicate":
                    if not update_existing:
                        summary.skipped += 1
                        continue
                    current = library.get(row.existing_id)
                    if current is None:
                        summary.skipped += 1
                        continue
                    for attr in ("title", "description", "developer", "publisher", "release_date", "notes"):
                        value = getattr(row.game, attr)
                        if value:
                            setattr(current, attr, value)
                    if row.game.genres:
                        current.genres = row.game.genres
                    if row.game.rating is not None:
                        current.rating = row.game.rating
                    current.is_favorite = current.is_favorite or row.game.is_favorite
                    current.category_ids = sorted(set(current.category_ids) | set(
                        resolve_categories(row.category_names)))
                    library.save_game(current, extract_icon=False)
                    summary.updated += 1
                    continue
                game = row.game
                if row.platform_name:
                    _ensure_platform(library, row.platform_name, plan.platforms.get(row.platform_name.casefold()),
                                     summary)
                game.category_ids = resolve_categories(row.category_names)
                counted = sum(s["duration_seconds"] for s in row.sessions
                              if s["ended_reason"] in ("normal", "crash", "app_closed", "recovered"))
                game.playtime_seconds = counted
                game.play_count = max(game.play_count, len(row.sessions))
                if row.sessions and not game.last_played_at:
                    game.last_played_at = max(s["started_at"] for s in row.sessions)
                saved = library.save_game(game, platform_name=row.platform_name or None, extract_icon=False)
                if row.sessions:
                    summary.sessions += sessions_repo.import_sessions(saved.id, row.sessions)
                summary.added += 1
            except (LibraryError, ValueError, LookupError) as exc:
                summary.errors.append(f"“{row.title}”: {exc}")
            except Exception as exc:  # noqa: BLE001 - um jogo com problema não interrompe os demais
                log.exception("Falha ao importar %s", row.title)
                summary.errors.append(f"“{row.title}”: {exc}")
    log.info("Importação de lista: %d novos, %d atualizados, %d ignorados, %d inválidos, %d sessões",
             summary.added, summary.updated, summary.skipped, summary.invalid, summary.sessions)
    return summary
