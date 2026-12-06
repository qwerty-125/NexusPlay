"""Jogos instalados pelo GOG (registro do Windows, somente leitura).

Os instaladores do GOG (com ou sem o GOG Galaxy) registram cada jogo em
``HKLM\\SOFTWARE\\WOW6432Node\\GOG.com\\Games\\<id>`` com o executável,
os parâmetros e a pasta de trabalho. Os jogos do GOG não têm DRM, então são
iniciados diretamente pelo executável, o que permite medir o tempo de jogo.
"""

from __future__ import annotations

import logging
from pathlib import Path

from nexus_play.integrations.stores import StoreGame, StoreScan, found_message

log = logging.getLogger("nexus.stores.gog")

REGISTRY_KEYS = (r"SOFTWARE\WOW6432Node\GOG.com\Games", r"SOFTWARE\GOG.com\Games")


def _read_registry() -> tuple[bool, list[dict[str, str]]]:
    try:
        import winreg
    except ImportError:  # pragma: no cover
        return False, []
    found = False
    entries: list[dict[str, str]] = []
    for key_path in REGISTRY_KEYS:
        try:
            root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path)
        except OSError:
            continue
        found = True
        with root:
            index = 0
            while True:
                try:
                    sub_name = winreg.EnumKey(root, index)
                except OSError:
                    break
                index += 1
                entry = {"_key": sub_name}
                try:
                    with winreg.OpenKey(root, sub_name) as sub:
                        i = 0
                        while True:
                            try:
                                name, value, _ = winreg.EnumValue(sub, i)
                            except OSError:
                                break
                            i += 1
                            if isinstance(value, str):
                                entry[name] = value
                except OSError:
                    continue
                entries.append(entry)
    return found, entries


def games_from_entries(entries: list[dict[str, str]]) -> tuple[list[StoreGame], list[str]]:
    games: list[StoreGame] = []
    errors: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        game_id = (entry.get("gameID") or entry.get("_key") or "").strip()
        title = (entry.get("gameName") or entry.get("GAMENAME") or "").strip()
        exe = (entry.get("exe") or entry.get("EXE") or "").strip().strip('"')
        path = (entry.get("path") or entry.get("PATH") or "").strip() or None
        if not game_id or not title or game_id in seen:
            continue
        # Entradas de DLC apontam para o jogo principal.
        depends = (entry.get("dependsOn") or "").strip()
        if depends and depends != game_id:
            continue
        if not exe:
            errors.append(f"Sem executável registrado: {title}")
            continue
        if not Path(exe).is_absolute() and path:
            exe = str(Path(path) / exe)
        seen.add(game_id)
        games.append(StoreGame(
            store="gog", external_id=game_id, title=title,
            launch_type="executable", launch_target=exe,
            launch_args=(entry.get("launchParam") or "").strip() or None,
            working_dir=(entry.get("workingDir") or "").strip() or None,
            install_dir=path,
        ))
    games.sort(key=lambda g: g.title.casefold())
    return games, errors


def scan(entries: list[dict[str, str]] | None = None) -> StoreScan:
    result = StoreScan("gog", "GOG")
    if entries is None:
        found, entries = _read_registry()
    else:
        found = True
    if not found:
        result.message = "Nenhum jogo do GOG foi encontrado neste computador."
        return result
    result.found = True
    result.games, result.errors = games_from_entries(entries)
    result.message = found_message(len(result.games))
    return result
