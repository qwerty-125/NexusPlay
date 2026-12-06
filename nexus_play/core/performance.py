"""Preferências de desempenho: prioridade do Nexus Play durante os jogos,
limite do cache de miniaturas no disco e uso de memória."""

from __future__ import annotations

import logging
import os
from pathlib import Path

import psutil

log = logging.getLogger("nexus.performance")

# Quantas miniaturas cada lista de capas guarda na memória.
COVER_MEMORY = {"baixo": 150, "normal": 500, "alto": 1500}
COVER_MEMORY_LABELS = {"baixo": "Baixo (menos memória)", "normal": "Normal", "alto": "Alto (rolagem mais fluida)"}
THUMB_CACHE_CHOICES = (100, 300, 1000)     # MB


class PriorityController:
    """Baixa a prioridade do próprio Nexus Play enquanto há jogo aberto, para o
    jogo ter mais processador. Só mexe no processo do Nexus Play."""

    def __init__(self, process: psutil.Process | None = None) -> None:
        self._process = process or psutil.Process(os.getpid())
        self.lowered = False
        self._original: int | None = None

    def lower(self) -> bool:
        if self.lowered:
            return True
        try:
            self._original = self._process.nice()
            self._process.nice(getattr(psutil, "BELOW_NORMAL_PRIORITY_CLASS", 10))
        except (psutil.Error, OSError) as exc:
            log.warning("Não foi possível baixar a prioridade: %s", exc)
            return False
        self.lowered = True
        log.info("Prioridade do Nexus Play reduzida durante o jogo")
        return True

    def restore(self) -> None:
        if not self.lowered:
            return
        try:
            self._process.nice(self._original if self._original is not None
                               else getattr(psutil, "NORMAL_PRIORITY_CLASS", 0))
        except (psutil.Error, OSError) as exc:
            log.warning("Não foi possível restaurar a prioridade: %s", exc)
        self.lowered = False
        log.info("Prioridade do Nexus Play restaurada")


def folder_size(folder: Path) -> int:
    total = 0
    if not folder.is_dir():
        return 0
    for entry in os.scandir(folder):
        try:
            if entry.is_file():
                total += entry.stat().st_size
        except OSError:
            continue
    return total


def prune_thumbnails(folder: Path, limit_bytes: int) -> tuple[int, int]:
    """Apaga as miniaturas usadas há mais tempo até caber no limite (elas são
    regeneradas quando necessário). Retorna (arquivos apagados, bytes liberados)."""
    if not folder.is_dir():
        return 0, 0
    files = []
    for entry in os.scandir(folder):
        try:
            if entry.is_file():
                stat = entry.stat()
                files.append((max(stat.st_atime, stat.st_mtime), stat.st_size, Path(entry.path)))
        except OSError:
            continue
    total = sum(size for _t, size, _p in files)
    removed = freed = 0
    for _time, size, path in sorted(files):
        if total <= limit_bytes:
            break
        try:
            path.unlink()
        except OSError:
            continue
        total -= size
        removed += 1
        freed += size
    if removed:
        log.info("Cache de miniaturas: %d arquivos apagados (%d KB)", removed, freed // 1024)
    return removed, freed


def memory_usage() -> int:
    """Memória em uso pelo Nexus Play (bytes, conjunto de trabalho)."""
    try:
        return psutil.Process(os.getpid()).memory_info().rss
    except (psutil.Error, OSError):
        return 0
