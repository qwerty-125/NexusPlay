"""Leitura dos arquivos de log para o visualizador.

Cada registro começa com ``AAAA-MM-DD HH:MM:SS,mmm [NIVEL] origem: mensagem``;
linhas seguintes sem esse começo (ex.: rastros de erro) pertencem ao registro
anterior. Só o final de arquivos grandes é lido.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from nexus_play.logging_setup import LOG_FILE_NAME

MAX_READ_BYTES = 4 * 1024 * 1024
_LINE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d{3} \[(\w+)\] ([^:]+): ?(.*)$")
LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}
LEVEL_LABELS = {"DEBUG": "Depuração", "INFO": "Informação", "WARNING": "Aviso", "ERROR": "Erro",
                "CRITICAL": "Crítico"}


@dataclass
class LogEntry:
    timestamp: str
    level: str
    source: str
    message: str            # pode ter várias linhas (rastro de erro)

    @property
    def severity(self) -> int:
        return LEVELS.get(self.level, 20)

    def text(self) -> str:
        return f"{self.timestamp} [{self.level}] {self.source}: {self.message}"


def log_files(folder: Path) -> list[Path]:
    """nexus.log e as cópias da rotação (nexus.log.1 …), do mais novo ao mais antigo."""
    files = []
    main = folder / LOG_FILE_NAME
    if main.is_file():
        files.append(main)
    rotated = []
    for path in folder.glob(f"{LOG_FILE_NAME}.*"):
        suffix = path.name[len(LOG_FILE_NAME) + 1:]
        if suffix.isdigit() and path.is_file():
            rotated.append((int(suffix), path))
    files.extend(p for _n, p in sorted(rotated))
    return files


def read_tail(path: Path, max_bytes: int = MAX_READ_BYTES) -> tuple[str, bool]:
    """Texto do final do arquivo. Retorna (texto, foi_cortado)."""
    size = path.stat().st_size
    with path.open("rb") as fh:
        truncated = size > max_bytes
        if truncated:
            fh.seek(size - max_bytes)
        data = fh.read()
    text = data.decode("utf-8", errors="replace")
    if truncated:   # descarta a primeira linha, provavelmente incompleta
        text = text.split("\n", 1)[1] if "\n" in text else ""
    return text, truncated


def parse(text: str) -> list[LogEntry]:
    entries: list[LogEntry] = []
    for line in text.splitlines():
        match = _LINE_RE.match(line)
        if match:
            entries.append(LogEntry(match.group(1), match.group(2).upper(), match.group(3), match.group(4)))
        elif entries:
            entries[-1].message += "\n" + line
        elif line.strip():
            entries.append(LogEntry("", "INFO", "", line))
    return entries


def filter_entries(entries: list[LogEntry], min_level: str = "DEBUG", text: str = "") -> list[LogEntry]:
    threshold = LEVELS.get(min_level, 10)
    needle = text.casefold().strip()
    return [e for e in entries
            if e.severity >= threshold and (not needle or needle in e.text().casefold())]


def count_by_level(entries: list[LogEntry]) -> dict[str, int]:
    counts = {"WARNING": 0, "ERROR": 0}
    for entry in entries:
        if entry.severity >= 40:
            counts["ERROR"] += 1
        elif entry.severity >= 30:
            counts["WARNING"] += 1
    return counts
