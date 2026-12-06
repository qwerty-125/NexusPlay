"""Emuladores e players: predefinições, modelos de argumentos, montagem da
linha de comando e procura de ROMs.

Uma plataforma com programa configurado (``Platform.executable``) abre os
jogos do tipo ``emulator``. O arquivo do jogo entra no comando pelo modelo de
argumentos (``Platform.args_template``), com estes marcadores:

* ``{rom}``      caminho completo do arquivo do jogo (obrigatório);
* ``{rom_dir}``  pasta do arquivo;
* ``{rom_name}`` nome do arquivo sem a extensão;
* ``{emu_dir}``  pasta do programa do emulador.

Os argumentos das predefinições seguem a linha de comando documentada de cada
programa; podem ser ajustados pelo usuário.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from nexus_play.core.models import Platform

PLACEHOLDERS = ("rom", "rom_dir", "rom_name", "emu_dir")
_PLACEHOLDER_RE = re.compile(r"\{([a-z_]*)\}")
MAX_TEMPLATE = 1000
MAX_EXTENSIONS = 40
PLAYER_KINDS = ("emulator", "flash", "browser")
PLAYER_KIND_LABELS = {"emulator": "Emulador", "flash": "Player de Flash", "browser": "Navegador"}


class EmulatorError(Exception):
    """Configuração inválida, com mensagem para o usuário."""


@dataclass(frozen=True)
class Preset:
    key: str
    label: str                       # nome do programa
    kind: str                        # emulator | flash | browser
    args: str                        # modelo de argumentos
    name: str                        # nome sugerido para a plataforma
    extensions: tuple[str, ...] = ()
    exe_names: tuple[str, ...] = ()  # nomes do programa (procura e filtro)
    install_dirs: tuple[str, ...] = ()   # pastas de instalação conhecidas
    note: str = ""


def _pf(*parts: str) -> tuple[str, ...]:
    """Caminhos em Arquivos de Programas (64 e 32 bits) e na pasta local do usuário."""
    bases = [os.environ.get("ProgramFiles", r"C:\Program Files"),
             os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
             os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")]
    return tuple(os.path.join(b, *parts) for b in bases if b)


PRESETS: tuple[Preset, ...] = (
    Preset("retroarch", "RetroArch", "emulator", '-L "{core}" "{rom}"', "RetroArch",
           (), ("retroarch.exe",), (r"C:\RetroArch-Win64", r"C:\RetroArch", *_pf("RetroArch")),
           note="Escolha o núcleo (core) que roda os jogos desta plataforma. Crie uma plataforma para cada "
                "sistema (ex.: “Super Nintendo (RetroArch)”) com o núcleo e as extensões dele."),
    Preset("dolphin", "Dolphin", "emulator", '-b -e "{rom}"', "GameCube / Wii (Dolphin)",
           (".iso", ".gcm", ".gcz", ".rvz", ".wbfs", ".ciso", ".wia", ".wad", ".dol", ".elf"),
           ("dolphin.exe",), _pf("Dolphin") + _pf("Dolphin-x64")),
    Preset("pcsx2", "PCSX2", "emulator", '-batch -- "{rom}"', "PlayStation 2 (PCSX2)",
           (".iso", ".chd", ".cso", ".zso", ".gz", ".bin", ".elf"),
           ("pcsx2-qt.exe", "pcsx2-qtx64-avx2.exe", "pcsx2-qtx64.exe"), _pf("PCSX2")),
    Preset("duckstation", "DuckStation", "emulator", '-batch -- "{rom}"', "PlayStation (DuckStation)",
           (".cue", ".chd", ".pbp", ".m3u", ".iso", ".img", ".bin", ".ecm", ".mds"),
           ("duckstation-qt-x64-releaseltcg.exe", "duckstation-qt.exe"), _pf("DuckStation")),
    Preset("ppsspp", "PPSSPP", "emulator", '"{rom}"', "PSP (PPSSPP)",
           (".iso", ".cso", ".chd", ".pbp", ".elf"),
           ("ppssppwindows64.exe", "ppssppwindows.exe"), _pf("PPSSPP")),
    Preset("cemu", "Cemu", "emulator", '-g "{rom}"', "Wii U (Cemu)",
           (".wud", ".wux", ".wua", ".rpx"), ("cemu.exe",), _pf("Cemu")),
    Preset("mgba", "mGBA", "emulator", '"{rom}"', "Game Boy Advance (mGBA)",
           (".gba", ".gb", ".gbc", ".zip", ".7z"), ("mgba.exe",), _pf("mGBA")),
    Preset("snes9x", "Snes9x", "emulator", '"{rom}"', "Super Nintendo (Snes9x)",
           (".sfc", ".smc", ".fig", ".swc", ".zip"), ("snes9x-x64.exe", "snes9x.exe"), ()),
    Preset("project64", "Project64", "emulator", '"{rom}"', "Nintendo 64 (Project64)",
           (".z64", ".n64", ".v64", ".zip"), ("project64.exe",), _pf("Project64 3.0") + _pf("Project64 2.4")),
    Preset("melonds", "melonDS", "emulator", '"{rom}"', "Nintendo DS (melonDS)",
           (".nds", ".dsi", ".zip", ".7z"), ("melonds.exe",), ()),
    Preset("desmume", "DeSmuME", "emulator", '"{rom}"', "Nintendo DS (DeSmuME)",
           (".nds", ".zip"), ("desmume.exe", "desmume-vs2019-x64-release.exe"), ()),
    Preset("ruffle", "Ruffle (programa)", "flash", '"{rom}"', "Flash (Ruffle)",
           (".swf",), ("ruffle.exe",), _pf("Ruffle"),
           note="O Ruffle ainda não roda todos os jogos em Flash, principalmente os de ActionScript 3."),
    Preset("flashprojector", "Flash Player Projector", "flash", '"{rom}"', "Flash (Projector)",
           (".swf",), ("flashplayer_32_sa.exe", "flashplayer_sa.exe"), (),
           note="Jogos que dependem de arquivos em sites que não existem mais podem não funcionar fora "
                "do Flashpoint."),
    Preset("chrome", "Google Chrome", "browser", '--new-window "{rom}"', "HTML5 (Google Chrome)",
           (".html", ".htm"), ("chrome.exe",), _pf("Google", "Chrome", "Application")),
    Preset("edge", "Microsoft Edge", "browser", '--new-window "{rom}"', "HTML5 (Microsoft Edge)",
           (".html", ".htm"), ("msedge.exe",), _pf("Microsoft", "Edge", "Application")),
    Preset("firefox", "Mozilla Firefox", "browser", '-new-window "{rom}"', "HTML5 (Firefox)",
           (".html", ".htm"), ("firefox.exe",), _pf("Mozilla Firefox")),
    Preset("custom", "Outro programa", "emulator", '"{rom}"', "", (), (), ()),
)
PRESETS_BY_KEY = {p.key: p for p in PRESETS}

BROWSER_NOTE = ("Se o navegador já estiver aberto, o Windows entrega a página a ele e o tempo de jogo "
                "não é medido.")


def preset(key: str | None) -> Preset:
    return PRESETS_BY_KEY.get(key or "", PRESETS_BY_KEY["custom"])


# ------------------------------------------------------------------ extensões
_FORBIDDEN_EXTENSIONS = (".exe", ".bat", ".cmd", ".com", ".lnk", ".url", ".dll", ".ps1", ".vbs")


def normalize_extension(text: str) -> str:
    """'SMC', '.smc' e '*.smc' -> '.smc'. Levanta ``EmulatorError``."""
    ext = (text or "").strip().casefold().lstrip("*")
    if not ext or ext == ".":
        raise EmulatorError("Informe a extensão (ex.: .sfc).")
    if not ext.startswith("."):
        ext = "." + ext
    if not re.fullmatch(r"\.[a-z0-9_\-]{1,10}", ext):
        raise EmulatorError(f"Extensão inválida: {(text or '').strip()}. Use letras e números (ex.: .sfc).")
    if ext in _FORBIDDEN_EXTENSIONS:
        raise EmulatorError(f"A extensão {ext} é de programas do Windows, não de jogos de emulador.")
    return ext


def parse_extensions(text: str | Iterable[str] | None) -> list[str]:
    """Lista de extensões padronizadas (com ponto, minúsculas, sem repetição).
    Aceita o formato antigo (um texto com várias extensões separadas por
    espaço, vírgula ou ponto e vírgula) ou uma lista. Levanta ``EmulatorError``."""
    if text is None:
        return []
    parts = re.split(r"[\s,;]+", text) if isinstance(text, str) else list(text)
    result: list[str] = []
    for part in parts:
        if not str(part).strip():
            continue
        ext = normalize_extension(part)
        if ext not in result:
            result.append(ext)
    if len(result) > MAX_EXTENSIONS:
        raise EmulatorError(f"Use no máximo {MAX_EXTENSIONS} extensões.")
    return result


def extensions_of(platform: Platform) -> list[str]:
    """Extensões da plataforma (vazia se não houver ou se o cadastro estiver ilegível)."""
    try:
        return parse_extensions(platform.extensions or "")
    except EmulatorError:
        return []


def platform_accepts(platform: Platform, path: str | Path) -> bool:
    """O arquivo tem uma das extensões cadastradas nesta plataforma?"""
    return Path(str(path)).suffix.casefold() in extensions_of(platform)


def players_for_file(platforms: Iterable[Platform], path: str | Path) -> list[Platform]:
    """Emuladores/players que aceitam o arquivo, em ordem de nome."""
    found = [p for p in platforms if p.executable and platform_accepts(p, path)]
    return sorted(found, key=lambda p: p.name.casefold())


def validate_extension_fields(values: Iterable[str]) -> list[str | None]:
    """Erro de cada campo de extensão (None = válido): vazio, inválido ou repetido."""
    errors: list[str | None] = []
    seen: set[str] = set()
    for value in values:
        if not value.strip():
            errors.append("Preencha ou remova este campo.")
            continue
        try:
            ext = normalize_extension(value)
        except EmulatorError as exc:
            errors.append(str(exc))
            continue
        if ext in seen:
            errors.append(f"A extensão {ext} já foi adicionada.")
        else:
            seen.add(ext)
            errors.append(None)
    return errors


def format_extensions(exts: Iterable[str]) -> str:
    return " ".join(exts)


# ------------------------------------------------------- modelo de argumentos
def validate_template(template: str) -> None:
    """Levanta ``EmulatorError`` se o modelo for inválido."""
    template = template or ""
    if len(template) > MAX_TEMPLATE:
        raise EmulatorError("Argumentos muito longos.")
    if "\n" in template or "\r" in template:
        raise EmulatorError("Os argumentos devem ficar numa única linha.")
    names = _PLACEHOLDER_RE.findall(template)
    unknown = sorted({n for n in names if n not in PLACEHOLDERS})
    if unknown:
        if "core" in unknown:
            raise EmulatorError("Escolha o núcleo (core) do RetroArch.")
        raise EmulatorError("Marcador desconhecido: " + ", ".join("{" + n + "}" for n in unknown)
                            + ". Use {rom}, {rom_dir}, {rom_name} ou {emu_dir}.")
    if "rom" not in names:
        raise EmulatorError("Os argumentos precisam ter {rom}, que é trocado pelo arquivo do jogo.")
    rest = _PLACEHOLDER_RE.sub("", template)
    if "{" in rest or "}" in rest:
        raise EmulatorError("Há chaves { } sobrando nos argumentos.")
    if template.count('"') % 2:
        raise EmulatorError("Há aspas sem fechar nos argumentos.")
    for match in _PLACEHOLDER_RE.finditer(template):
        if match.group(1) in ("rom", "rom_dir", "emu_dir") and not _quoted(template, match.start()):
            raise EmulatorError(f"Coloque {{{match.group(1)}}} entre aspas (\"{{{match.group(1)}}}\"): "
                                "caminhos com espaços quebrariam o comando.")


def _quoted(text: str, pos: int) -> bool:
    return text.count('"', 0, pos) % 2 == 1


def fill_template(template: str, rom: str | Path, emu_dir: str | Path) -> str:
    rom = Path(rom)
    values = {"rom": str(rom), "rom_dir": str(rom.parent), "rom_name": rom.stem, "emu_dir": str(emu_dir)}
    for key, value in values.items():
        if '"' in value:
            raise EmulatorError("O caminho do jogo contém aspas, que o Windows não aceita.")
        # Uma barra invertida antes das aspas de fechamento as escaparia
        # (ex.: "C:\\"): ela é dobrada, como manda a regra do Windows.
        if value.endswith("\\") and key in ("rom_dir", "emu_dir"):
            values[key] = value + "\\"
    return _PLACEHOLDER_RE.sub(lambda m: values[m.group(1)], template)


@dataclass
class Command:
    line: str           # linha de comando completa (CreateProcess)
    cwd: str
    executable: str


def build_command(platform: Platform, rom: str | Path) -> Command:
    """Monta o comando que abre ``rom`` com o programa da plataforma.
    Levanta ``EmulatorError`` com a explicação do problema."""
    if not platform.executable:
        raise EmulatorError(f"A plataforma “{platform.name}” não tem um emulador ou player configurado. "
                            "Configure-a em Plataformas → Emuladores e players.")
    exe = Path(platform.executable)
    if not exe.is_absolute() or not exe.is_file():
        raise EmulatorError(f"O programa de “{platform.name}” não foi encontrado:\n{platform.executable}\n\n"
                            "Ele pode ter sido movido ou desinstalado. Corrija em Plataformas → "
                            "Emuladores e players.")
    template = platform.args_template or '"{rom}"'
    validate_template(template)
    args = fill_template(template, rom, exe.parent)
    cwd = Path(platform.working_dir) if platform.working_dir else exe.parent
    if not cwd.is_dir():
        raise EmulatorError(f"A pasta de trabalho de “{platform.name}” não existe:\n{cwd}")
    return Command(line=subprocess.list2cmdline([str(exe)]) + " " + args, cwd=str(cwd), executable=str(exe))


def preview_command(executable: str, template: str, sample_rom: str = r"C:\Jogos\Exemplo do jogo.rom") -> str:
    """Comando de exemplo, para mostrar enquanto o usuário configura."""
    validate_template(template)
    exe = Path(executable) if executable else Path("emulador.exe")
    return subprocess.list2cmdline([str(exe)]) + " " + fill_template(template, sample_rom, exe.parent)


def validate_platform(platform: Platform, check_files: bool = True) -> None:
    """Valida a configuração de um emulador/player. Levanta ``EmulatorError``."""
    name = " ".join((platform.name or "").split())
    if not name:
        raise EmulatorError("Informe o nome da plataforma.")
    if len(name) > 80:
        raise EmulatorError("Nome de plataforma muito longo.")
    if platform.kind not in PLAYER_KINDS:
        raise EmulatorError("Tipo de plataforma inválido para um emulador ou player.")
    exe = (platform.executable or "").strip()
    if not exe:
        raise EmulatorError("Escolha o programa do emulador ou player.")
    path = Path(exe)
    if not path.is_absolute():
        raise EmulatorError("Informe o caminho completo do programa (ex.: C:\\Emuladores\\emulador.exe).")
    if path.suffix.casefold() not in (".exe", ".com"):
        raise EmulatorError("Escolha um programa .exe.")
    if check_files and not path.is_file():
        raise EmulatorError(f"O programa não foi encontrado:\n{exe}")
    validate_template(platform.args_template or "")
    if platform.working_dir:
        wd = Path(platform.working_dir)
        if not wd.is_absolute():
            raise EmulatorError("A pasta de trabalho deve ser um caminho completo.")
        if check_files and not wd.is_dir():
            raise EmulatorError(f"A pasta de trabalho não existe:\n{platform.working_dir}")
    parse_extensions(platform.extensions or "")


# --------------------------------------------------------------- RetroArch
def retroarch_cores(executable: str | Path) -> list[Path]:
    """Núcleos instalados na pasta ``cores`` ao lado do retroarch.exe."""
    folder = Path(executable).parent / "cores"
    try:
        return sorted((p for p in folder.glob("*_libretro.dll") if p.is_file()), key=lambda p: p.name.casefold())
    except OSError:
        return []


def core_label(core: Path) -> str:
    return core.name[: -len("_libretro.dll")]


# ---------------------------------------------------------- procurar programa
def _app_path(exe_name: str) -> str | None:
    """Caminho registrado pelo instalador em ``App Paths`` (mecanismo do Windows)."""
    try:
        import winreg
    except ImportError:  # pragma: no cover - só Windows
        return None
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}") as key:
                value, _ = winreg.QueryValueEx(key, "")
        except OSError:
            continue
        value = os.path.expandvars(str(value)).strip().strip('"')
        if value and Path(value).is_file():
            return value
    return None


def find_installed(p: Preset) -> str | None:
    """Procura o programa da predefinição nos locais de instalação conhecidos."""
    for exe_name in p.exe_names:
        found = _app_path(exe_name)
        if found:
            return found
    for folder in p.install_dirs:
        for exe_name in p.exe_names:
            candidate = Path(folder) / exe_name
            try:
                if candidate.is_file():
                    return str(candidate)
            except OSError:
                continue
    return None


def detect_installed() -> dict[str, str]:
    """Predefinição -> programa encontrado neste computador."""
    result = {}
    for p in PRESETS:
        found = find_installed(p)
        if found:
            result[p.key] = found
    return result


def guess_preset(executable: str | Path) -> Preset | None:
    name = Path(executable).name.casefold()
    for p in PRESETS:
        if name in p.exe_names:
            return p
    return None


# ------------------------------------------------------------- procurar ROMs
MAX_ROM_DEPTH = 6
MAX_ROMS = 20_000
# Arquivos que listam outros (discos de várias partes): os listados não viram jogos.
_CUE_FILE_RE = re.compile(r'^\s*FILE\s+"([^"]+)"', re.IGNORECASE | re.MULTILINE)
_CUE_FILE_BARE_RE = re.compile(r"^\s*FILE\s+(\S+)\s+\w+\s*$", re.IGNORECASE | re.MULTILINE)


@dataclass
class RomScan:
    roms: list[Path] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    truncated: bool = False


def _referenced_files(index: Path) -> set[str]:
    """Arquivos citados por um .cue/.gdi/.m3u (nomes em minúsculas)."""
    try:
        if index.stat().st_size > 1_000_000:
            return set()
        text = index.read_text("utf-8", errors="replace")
    except OSError:
        return set()
    suffix = index.suffix.casefold()
    names: set[str] = set()
    if suffix == ".cue":
        names.update(m.group(1) for m in _CUE_FILE_RE.finditer(text))
        names.update(m.group(1) for m in _CUE_FILE_BARE_RE.finditer(text))
    elif suffix == ".m3u":
        names.update(line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#"))
    elif suffix == ".gdi":
        for line in text.splitlines()[1:]:
            parts = re.findall(r'"[^"]+"|\S+', line)
            if len(parts) >= 5:
                names.add(parts[4].strip('"'))
    return {(index.parent / n).resolve().as_posix().casefold() for n in names if n}


def scan_roms(folder: str | Path, extensions: Iterable[str], *, cancel: threading.Event | None = None,
              progress: Callable[[int, str], None] | None = None) -> RomScan:
    """Arquivos da pasta (e subpastas) com as extensões da plataforma. Partes
    de jogos com vários arquivos (.bin de um .cue, discos de um .m3u) ficam de fora."""
    exts = {e.casefold() for e in extensions}
    result = RomScan()
    root = Path(folder)
    if not exts:
        result.errors.append("A plataforma não tem extensões de arquivo configuradas.")
        return result
    if not root.is_dir():
        result.errors.append(f"A pasta não existe: {root}")
        return result
    from nexus_play.core.scanner import _Walker

    walker = _Walker(cancel, progress)
    found: list[Path] = []
    referenced: set[str] = set()
    for current, _depth, entries in walker.walk(root, MAX_ROM_DEPTH):
        for entry in entries:
            try:
                if not entry.is_file():
                    continue
            except OSError:
                continue
            suffix = os.path.splitext(entry.name)[1].casefold()
            if suffix in (".cue", ".m3u", ".gdi"):
                referenced |= _referenced_files(Path(entry.path))
            if suffix in exts:
                found.append(Path(entry.path))
                if len(found) >= MAX_ROMS:
                    result.truncated = True
                    break
        if result.truncated:
            result.errors.append(f"A procura parou em {MAX_ROMS} arquivos. Escolha uma pasta menor.")
            break
    result.errors.extend(walker.errors)
    result.roms = sorted((p for p in found if p.resolve().as_posix().casefold() not in referenced),
                         key=lambda p: str(p).casefold())
    return result
