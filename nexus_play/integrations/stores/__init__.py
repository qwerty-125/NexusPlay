"""Leitura (somente leitura) dos jogos instalados por lojas: Steam, Epic e GOG.

Nada é gravado nas pastas ou no registro das lojas. Cada leitor devolve
``StoreScan`` com os jogos encontrados e uma mensagem de situação.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class StoreGame:
    store: str               # steam | epic | gog
    external_id: str
    title: str
    launch_type: str         # protocol | executable
    launch_target: str
    install_dir: str | None = None
    launch_args: str | None = None
    working_dir: str | None = None
    cover: str | None = None        # imagem local da loja (se houver)
    background: str | None = None


@dataclass
class StoreScan:
    store: str
    name: str
    found: bool = False             # a loja está instalada neste computador
    games: list[StoreGame] = field(default_factory=list)
    message: str = ""
    errors: list[str] = field(default_factory=list)


def found_message(count: int) -> str:
    if count == 0:
        return "Nenhum jogo instalado encontrado."
    return "1 jogo instalado encontrado." if count == 1 else f"{count} jogos instalados encontrados."


STORE_NAMES = {"steam": "Steam", "epic": "Epic Games", "gog": "GOG"}
