"""Validação das informações de jogos digitadas pelo usuário.

Erros impedem o salvamento; avisos pedem confirmação (ex.: arquivo que não
existe agora, mas pode estar num HD externo desconectado).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from nexus_play.core.models import LAUNCH_TYPES, Game

MAX_TITLE = 200
MAX_SHORT = 200
MAX_LONG = 20_000
EXECUTABLE_EXTENSIONS = {".exe", ".bat", ".cmd", ".lnk", ".url", ".com"}

_URL_RE = re.compile(r"^https?://[^\s/$.?#][^\s]*$", re.IGNORECASE)
_PROTOCOL_RE = re.compile(r"^[a-z][a-z0-9+.\-]*:(//)?\S+$", re.IGNORECASE)
_DATE_PATTERNS = [
    (re.compile(r"^(\d{4})$"), "y"),
    (re.compile(r"^(\d{4})-(\d{1,2})$"), "ym"),
    (re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$"), "ymd"),
    (re.compile(r"^(\d{1,2})/(\d{4})$"), "my"),
    (re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$"), "dmy"),
]


@dataclass
class ValidationResult:
    errors: dict[str, str] = field(default_factory=dict)
    warnings: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors


def normalize_release_date(text: str | None) -> str | None:
    """Aceita AAAA, MM/AAAA, DD/MM/AAAA, AAAA-MM e AAAA-MM-DD.

    Retorna a forma ISO parcial ('2004', '2004-05', '2004-05-17').
    Levanta ValueError se a data for inválida.
    """
    if text is None or not text.strip():
        return None
    text = text.strip()
    for pattern, kind in _DATE_PATTERNS:
        m = pattern.match(text)
        if not m:
            continue
        g = [int(x) for x in m.groups()]
        if kind == "y":
            year, month, day = g[0], None, None
        elif kind == "ym":
            year, month, day = g[0], g[1], None
        elif kind == "ymd":
            year, month, day = g
        elif kind == "my":
            month, year, day = g[0], g[1], None
        else:
            day, month, year = g
        if not 1950 <= year <= date.today().year + 10:
            raise ValueError("Ano fora do intervalo aceito.")
        if month is not None and not 1 <= month <= 12:
            raise ValueError("Mês inválido.")
        if day is not None:
            date(year, month, day)  # levanta ValueError se não existir
            return f"{year:04d}-{month:02d}-{day:02d}"
        if month is not None:
            return f"{year:04d}-{month:02d}"
        return f"{year:04d}"
    raise ValueError("Use AAAA, MM/AAAA ou DD/MM/AAAA.")


def parse_genres(text: str | None) -> list[str]:
    seen: dict[str, str] = {}
    for part in re.split(r"[,;]", text or ""):
        name = " ".join(part.split())
        if name and name.casefold() not in seen:
            seen[name.casefold()] = name[:60]
    return list(seen.values())


def validate_game(game: Game, check_files: bool = True) -> ValidationResult:
    result = ValidationResult()
    title = (game.title or "").strip()
    if not title:
        result.errors["title"] = "Informe o nome do jogo."
    elif len(title) > MAX_TITLE:
        result.errors["title"] = f"O nome pode ter no máximo {MAX_TITLE} caracteres."

    if game.launch_type not in LAUNCH_TYPES:
        result.errors["launch_type"] = "Tipo de inicialização inválido."
        return result

    target = (game.launch_target or "").strip()
    if not target:
        result.errors["launch_target"] = {
            "url": "Informe o endereço do jogo.",
            "protocol": "Informe o link de inicialização.",
            "flashpoint": "Informe o identificador (UUID) do jogo no Flashpoint.",
            "emulator": "Informe o arquivo do jogo (ROM, SWF, HTML…).",
        }.get(game.launch_type, "Informe o arquivo de inicialização.")
    elif game.launch_type == "url":
        if not _URL_RE.match(target):
            result.errors["launch_target"] = "Endereço inválido. Use um link começando com http:// ou https://."
    elif game.launch_type == "protocol":
        if not _PROTOCOL_RE.match(target) or target.lower().startswith(("http:", "https:", "file:")):
            result.errors["launch_target"] = "Link inválido. Exemplo: steam://rungameid/440"
    elif game.launch_type == "flashpoint" and game.source == "flashpoint_curation":
        from nexus_play.integrations.flashpoint_curations import is_curation_key

        if not is_curation_key(target):
            result.errors["launch_target"] = "Informe o nome da pasta da curation (em Curations\\Working)."
    elif game.launch_type == "flashpoint":
        from nexus_play.integrations.flashpoint import is_game_id

        if not is_game_id(target):
            result.errors["launch_target"] = (
                "Identificador inválido. No Flashpoint, use “Copiar UUID do jogo” no menu do jogo.")
    elif game.launch_type in ("executable", "file", "emulator"):
        path = Path(target)
        if not path.is_absolute():
            result.errors["launch_target"] = "Informe o caminho completo do arquivo (ex.: C:\\Jogos\\jogo.exe)."
        elif game.launch_type == "executable" and path.suffix.lower() not in EXECUTABLE_EXTENSIONS:
            result.errors["launch_target"] = "Escolha um programa (.exe, .bat, .cmd, .lnk ou .url)."
        elif game.launch_type == "emulator" and path.suffix.lower() in EXECUTABLE_EXTENSIONS:
            result.errors["launch_target"] = (
                "Escolha o arquivo do jogo (ROM, SWF, HTML…), não o programa do emulador.")
        elif check_files and not path.is_file():
            result.warnings["launch_target"] = "O arquivo não foi encontrado neste momento."

    if game.working_dir and game.working_dir.strip():
        wd = Path(game.working_dir.strip())
        if not wd.is_absolute():
            result.errors["working_dir"] = "A pasta de trabalho deve ser um caminho completo."
        elif check_files and not wd.is_dir():
            result.warnings["working_dir"] = "A pasta de trabalho não foi encontrada."

    for field_name in ("developer", "publisher"):
        value = getattr(game, field_name)
        if value and len(value) > MAX_SHORT:
            result.errors[field_name] = f"Máximo de {MAX_SHORT} caracteres."
    if game.install_dir and game.install_dir.strip():
        idir = Path(game.install_dir.strip())
        if not idir.is_absolute():
            result.errors["install_dir"] = "A pasta do jogo deve ser um caminho completo."
        elif check_files and not idir.is_dir():
            result.warnings["install_dir"] = "A pasta do jogo não foi encontrada."
    if game.monitor_process and game.monitor_process.strip():
        name = game.monitor_process.strip().strip('"')
        if any(ch in name for ch in r'<>:"/\|?*') or len(name) > 255:
            result.errors["monitor_process"] = "Informe só o nome do programa, sem pasta. Ex.: Jogo.exe"
    if game.launch_args and len(game.launch_args) > 2000:
        result.errors["launch_args"] = "Argumentos muito longos."
    for field_name in ("description", "notes"):
        value = getattr(game, field_name)
        if value and len(value) > MAX_LONG:
            result.errors[field_name] = "Texto muito longo."
    if game.rating is not None and not 0 <= game.rating <= 5:
        result.errors["rating"] = "A nota deve ser de 0 a 5."
    if game.release_date:
        try:
            normalize_release_date(game.release_date)
        except ValueError as exc:
            result.errors["release_date"] = str(exc)
    return result


def compute_install_status(game: Game) -> str:
    """installed/missing para jogos com arquivo; para links de loja com pasta
    conhecida, installed/not_installed (desinstalado na loja)."""
    from nexus_play.integrations import minecraft

    if game.source in minecraft.SOURCES:
        # Instalações e instâncias do Minecraft: conferidas na própria plataforma.
        return minecraft.install_status(game.source, game.external_id, game.install_dir)
    try:
        if game.launch_type in ("executable", "file", "emulator"):
            return "installed" if Path(game.launch_target).is_file() else "missing"
        if game.install_dir:
            return "installed" if Path(game.install_dir).is_dir() else "not_installed"
    except OSError:
        return "missing"
    return "unknown"
