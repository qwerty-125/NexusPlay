"""Localização dos dados do usuário e dos recursos do aplicativo.

Os dados do usuário ficam fora da pasta do programa para sobreviver a
atualizações e reinstalações, separados por usuário do Windows:

    %LOCALAPPDATA%\\Nexus Play\\
        nexus.db (biblioteca e configurações), backups\\, logs\\,
        assets\\{covers,backgrounds,icons}\\ (imagens), assets\\thumbs\\ (cache)

Versões anteriores guardavam os dados em ``%APPDATA%\\NexusPlay``: se o banco
já existe lá e ainda não existe no local novo, o app continua usando a pasta
antiga, sem mover nem copiar nada.

A variável de ambiente ``NEXUS_PLAY_HOME`` substitui esse local (usada nos
testes). Um arquivo ``portable.txt`` ao lado do executável compilado ativa o
modo portátil, com os dados em ``dados\\`` na própria pasta do programa.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

APP_DIR_NAME = "Nexus Play"          # %LOCALAPPDATA%\Nexus Play
LEGACY_DIR_NAME = "NexusPlay"        # %APPDATA%\NexusPlay (versões anteriores)
DATABASE_NAME = "nexus.db"
PACKAGE_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class AppPaths:
    root: Path

    @property
    def database(self) -> Path:
        return self.root / DATABASE_NAME

    @property
    def backups(self) -> Path:
        return self.root / "backups"

    @property
    def assets(self) -> Path:
        return self.root / "assets"

    @property
    def covers(self) -> Path:
        return self.assets / "covers"

    @property
    def backgrounds(self) -> Path:
        return self.assets / "backgrounds"

    @property
    def icons(self) -> Path:
        return self.assets / "icons"

    @property
    def thumbs(self) -> Path:
        return self.assets / "thumbs"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    def ensure(self) -> "AppPaths":
        for folder in (self.root, self.backups, self.covers, self.backgrounds,
                       self.icons, self.thumbs, self.logs):
            folder.mkdir(parents=True, exist_ok=True)
        return self


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def default_root() -> Path:
    override = os.environ.get("NEXUS_PLAY_HOME")
    if override:
        return Path(override).expanduser()
    if is_frozen():
        exe_dir = Path(sys.executable).resolve().parent
        if (exe_dir / "portable.txt").exists():
            return exe_dir / "dados"
    current = _env_dir("LOCALAPPDATA", "Local") / APP_DIR_NAME
    legacy = _env_dir("APPDATA", "Roaming") / LEGACY_DIR_NAME
    if not (current / DATABASE_NAME).exists() and (legacy / DATABASE_NAME).exists():
        return legacy
    return current


def _env_dir(variable: str, fallback: str) -> Path:
    value = os.environ.get(variable)
    return Path(value) if value else Path.home() / "AppData" / fallback


def resource(*parts: str) -> Path:
    """Caminho de um recurso empacotado (ícones, migrações, imagens)."""
    return PACKAGE_DIR.joinpath(*parts)
