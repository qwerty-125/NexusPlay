"""Procura jogos em pastas do computador.

Regras (heurísticas — o resultado sempre passa por uma tela de revisão):

* Se a pasta escolhida tem um programa "de jogo" diretamente nela, ela é
  tratada como **um único jogo** (ex.: ``D:\\Jogos\\Hollow Knight``).
* Senão, **cada subpasta é um jogo** (ex.: ``D:\\Jogos`` com uma pasta por jogo).
* Dentro de cada jogo, o programa principal é o de nome mais parecido com o da
  pasta, maior e mais próximo da raiz. Instaladores, desinstaladores,
  redistribuíveis, relatórios de erro e atualizadores são descartados;
  iniciadores ("launcher"), servidores e editores ficam com prioridade menor.
  Os demais programas viram alternativas na revisão.
* Pastas sem programa mas com ``index.html`` viram jogos HTML5; arquivos
  ``.swf`` viram jogos Flash (abertos pelo programa associado).
* Atalhos (``.lnk``/``.url``) diretamente na pasta escolhida viram jogos.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable

from nexus_play.core.text import normalize

log = logging.getLogger("nexus.scanner")

MAX_DEPTH = 6
MAX_EXES_PER_GAME = 60

EXCLUDED_DIRS = {
    "$recycle.bin", "system volume information", "windows", "windowsapps", "$windows.~bt",
    "_commonredist", "commonredist", "redist", "redists", "_redist", "redistributables",
    "directx", "dotnet", "dotnetfx", "vcredist", "vc_redist", "prerequisites", "prereqs",
    "__installer", "installer", "installers", "_installer", "support", "crashreporter",
    "crashpad", "easyanticheat", "battleye", "node_modules", ".git", "__pycache__",
    "monobleedingedge", "steamworks shared", "jre", "jdk", "java", "mono", "uninstall",
}

_JUNK = re.compile(
    r"^(unins\d*|uninst.*|uninstall.*|setup.*|.*install(er)?|vc_?redist.*|vcredist.*|dxsetup|dxwebsetup|"
    r"directx.*|dotnet.*|ndp\d.*|oalinst|physx.*|.*prereq.*|.*crash.*|.*bugreport.*|.*errorreport.*|"
    r".*updater|update|patch(er)?|easyanticheat.*|battleye.*|be_service|.*redist.*|notification_helper|"
    r"cefsharp.*|qtwebengineprocess|.*webhelper|7z.*|7za|python\d*w?|pythonw|java\w?|javaw|"
    r"busybox\d*|dxwebsetup|ue\d?prereqsetup.*|steamerrorreporter.*|activation|regsvr.*|vulkan.*|dxdiag)$"
)
_PENALTY = re.compile(r"(server|editor|config|settings?|benchmark|debug|dedicated|tool|sdk)")

GAME_FILE_TYPES = {".exe"}
SHORTCUT_TYPES = {".lnk", ".url"}

_TAGS = re.compile(r"[\[(][^\])]*[\])]")
_VERSION = re.compile(r"\s+v?\d+(\.\d+)+[a-z]?$", re.IGNORECASE)


@dataclass
class FoundGame:
    title: str
    launch_type: str              # executable | file
    target: str
    alternatives: list[str] = field(default_factory=list)
    folder: str | None = None     # pasta do jogo (quando agrupado por pasta)


@dataclass
class ScanResult:
    games: list[FoundGame] = field(default_factory=list)
    folders_visited: int = 0
    cancelled: bool = False
    errors: list[str] = field(default_factory=list)


def is_junk(stem: str) -> bool:
    return bool(_JUNK.match(stem.casefold()))


def clean_title(name: str) -> str:
    """'Hollow_Knight v1.5.78 [GOG]' -> 'Hollow Knight'."""
    text = _TAGS.sub(" ", name)
    if " " not in text.strip():
        text = text.replace("_", " ").replace(".", " ")
    text = text.replace("_", " ")
    if " " not in text.strip():
        text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)   # MinecraftDungeons -> Minecraft Dungeons
    text = " ".join(text.split())
    text = _VERSION.sub("", text).strip(" -")
    return text or name.strip()


def score_exe(path: Path, group_dir: Path, size: int) -> float:
    stem = path.stem
    norm_stem = normalize(re.sub(r"[_\-.]+", " ", stem))
    norm_group = normalize(re.sub(r"[_\-.]+", " ", group_dir.name))
    compact_stem, compact_group = norm_stem.replace(" ", ""), norm_group.replace(" ", "")
    score = 40 * SequenceMatcher(None, compact_stem, compact_group).ratio()
    if compact_stem and compact_group and (compact_stem in compact_group or compact_group in compact_stem):
        score += 20
    score += min(size / (1024 * 1024), 200) / 10
    try:
        depth = len(path.parent.relative_to(group_dir).parts)
    except ValueError:
        depth = 0
    score -= 6 * depth
    lowered = stem.casefold()
    if "launcher" in lowered:
        score -= 15
    if _PENALTY.search(lowered):
        score -= 25
    if "shipping" in lowered or "win64" in lowered:
        score += 6
    return score


class _Walker:
    def __init__(self, cancel: threading.Event | None, progress: Callable[[int, str], None] | None) -> None:
        self.cancel = cancel
        self.progress = progress
        self.visited = 0
        self.errors: list[str] = []

    def cancelled(self) -> bool:
        return bool(self.cancel and self.cancel.is_set())

    def entries(self, folder: Path) -> list[os.DirEntry]:
        try:
            with os.scandir(folder) as it:
                return list(it)
        except OSError as exc:
            self.errors.append(f"{folder}: {exc.strerror or exc}")
            return []

    def walk(self, top: Path, max_depth: int):
        """Gera (pasta, profundidade, entradas) sem seguir junções/atalhos de pasta."""
        stack = [(top, 0)]
        while stack:
            if self.cancelled():
                return
            folder, depth = stack.pop()
            entries = self.entries(folder)
            self.visited += 1
            if self.progress and self.visited % 25 == 1:
                self.progress(self.visited, str(folder))
            yield folder, depth, entries
            if depth >= max_depth:
                continue
            for entry in entries:
                try:
                    if not entry.is_dir(follow_symlinks=False) or entry.is_junction():
                        continue
                except OSError:
                    continue
                name = entry.name.casefold()
                if name in EXCLUDED_DIRS or name.startswith("$") or name.endswith("_data"):
                    continue
                stack.append((Path(entry.path), depth + 1))


def _file_size(entry: os.DirEntry) -> int:
    try:
        return entry.stat().st_size
    except OSError:
        return 0


def _collect(walker: _Walker, folder: Path, max_depth: int) -> tuple[list[tuple[Path, int]], Path | None, list[Path]]:
    """Programas (caminho, tamanho), um index.html e arquivos .swf de uma pasta de jogo."""
    exes: list[tuple[Path, int]] = []
    index_html: Path | None = None
    swfs: list[Path] = []
    for current, depth, entries in walker.walk(folder, max_depth):
        for entry in entries:
            try:
                if not entry.is_file():
                    continue
            except OSError:
                continue
            path = Path(entry.path)
            suffix = path.suffix.casefold()
            if suffix in GAME_FILE_TYPES and not is_junk(path.stem):
                if len(exes) < MAX_EXES_PER_GAME * 4:
                    exes.append((path, _file_size(entry)))
            elif suffix in (".html", ".htm") and path.stem.casefold() == "index" and depth <= 2:
                if index_html is None or len(path.parts) < len(index_html.parts):
                    index_html = path
            elif suffix == ".swf" and depth <= 2:
                swfs.append(path)
    return exes, index_html, swfs


def _best(exes: list[tuple[Path, int]], group_dir: Path) -> list[str]:
    ranked = sorted(exes, key=lambda item: score_exe(item[0], group_dir, item[1]), reverse=True)
    return [str(p) for p, _ in ranked[:MAX_EXES_PER_GAME]]


def _game_for_folder(walker: _Walker, folder: Path, max_depth: int) -> list[FoundGame]:
    exes, index_html, swfs = _collect(walker, folder, max_depth)
    title = clean_title(folder.name)
    if exes:
        ranked = _best(exes, folder)
        return [FoundGame(title, "executable", ranked[0], ranked[1:], str(folder))]
    if index_html is not None:
        return [FoundGame(title, "file", str(index_html), [], str(folder))]
    if len(swfs) == 1:
        return [FoundGame(title, "file", str(swfs[0]), [], str(folder))]
    return [FoundGame(clean_title(s.stem), "file", str(s), [], str(folder)) for s in swfs]


def scan_folder(root: Path | str, *, cancel: threading.Event | None = None,
                progress: Callable[[int, str], None] | None = None,
                max_depth: int = MAX_DEPTH) -> ScanResult:
    """Procura jogos em ``root`` (pasta ou arquivo)."""
    root = Path(root)
    walker = _Walker(cancel, progress)
    result = ScanResult()
    if root.is_file():
        result.games = scan_files([root])
        return result
    if not root.is_dir():
        result.errors.append(f"A pasta não foi encontrada: {root}")
        return result

    entries = walker.entries(root)
    walker.visited += 1
    root_exes = [Path(e.path) for e in entries
                 if e.is_file() and Path(e.name).suffix.casefold() in GAME_FILE_TYPES and not is_junk(Path(e.name).stem)]
    shortcuts = [Path(e.path) for e in entries
                 if e.is_file() and Path(e.name).suffix.casefold() in SHORTCUT_TYPES and not is_junk(Path(e.name).stem)]

    if root_exes:
        # A própria pasta é um jogo.
        result.games.extend(_game_for_folder(walker, root, max_depth))
    else:
        for entry in sorted(entries, key=lambda e: e.name.casefold()):
            if walker.cancelled():
                break
            try:
                is_dir = entry.is_dir(follow_symlinks=False) and not entry.is_junction()
            except OSError:
                continue
            name = entry.name.casefold()
            if not is_dir or name in EXCLUDED_DIRS or name.startswith("$"):
                continue
            result.games.extend(_game_for_folder(walker, Path(entry.path), max_depth - 1))
        for swf in (Path(e.path) for e in entries if e.is_file() and e.name.casefold().endswith(".swf")):
            result.games.append(FoundGame(clean_title(swf.stem), "file", str(swf)))
    for shortcut in shortcuts:
        result.games.append(FoundGame(clean_title(shortcut.stem), "executable", str(shortcut)))

    result.folders_visited = walker.visited
    result.cancelled = walker.cancelled()
    result.errors = walker.errors[:50]
    return result


def scan_files(paths: list[Path]) -> list[FoundGame]:
    """Arquivos escolhidos um a um (seleção múltipla ou arrastar e soltar)."""
    from nexus_play.integrations.exe_info import read_version_info, suggest_title

    games: list[FoundGame] = []
    for path in paths:
        suffix = path.suffix.casefold()
        if suffix in GAME_FILE_TYPES | SHORTCUT_TYPES | {".bat", ".cmd"}:
            info = read_version_info(path) if suffix == ".exe" else {}
            games.append(FoundGame(suggest_title(path, info), "executable", str(path)))
        elif suffix in (".html", ".htm", ".swf"):
            title = path.parent.name if path.stem.casefold() == "index" else path.stem
            games.append(FoundGame(clean_title(title), "file", str(path)))
    return games
