"""Jogos instalados pela Epic Games Store (manifestos locais, somente leitura).

Manifestos: ``%ProgramData%\\Epic\\EpicGamesLauncher\\Data\\Manifests\\*.item``
(JSON). Início pelo protocolo oficial do launcher, que cuida de login,
atualizações e DRM.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from urllib.parse import quote

from nexus_play.integrations.stores import StoreGame, StoreScan, found_message

log = logging.getLogger("nexus.stores.epic")


def default_manifest_dir() -> Path:
    program_data = os.environ.get("ProgramData", r"C:\ProgramData")
    return Path(program_data) / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"


def launch_uri(namespace: str, item_id: str, app_name: str) -> str:
    ident = quote(f"{namespace}:{item_id}:{app_name}", safe="")
    return f"com.epicgames.launcher://apps/{ident}?action=launch&silent=true"


def scan(manifest_dir: Path | None = None) -> StoreScan:
    result = StoreScan("epic", "Epic Games")
    folder = manifest_dir or default_manifest_dir()
    if not folder.is_dir():
        result.message = "A Epic Games Store não foi encontrada neste computador."
        return result
    result.found = True
    seen: set[str] = set()
    for item in sorted(folder.glob("*.item")):
        try:
            data = json.loads(item.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            result.errors.append(f"Manifesto ilegível: {item.name}")
            log.info("Manifesto Epic ilegível %s: %s", item, exc)
            continue
        if not isinstance(data, dict):
            continue
        categories = [str(c).casefold() for c in data.get("AppCategories") or []]
        app_name = str(data.get("AppName") or "").strip()
        title = str(data.get("DisplayName") or "").strip()
        if not app_name or not title or app_name in seen:
            continue
        if categories and "games" not in categories:
            continue  # motores, plugins e ferramentas
        if data.get("bIsIncompleteInstall"):
            continue
        # DLCs aparecem como itens com o mesmo AppName principal.
        main = str(data.get("MainGameAppName") or app_name)
        if main != app_name:
            continue
        namespace = str(data.get("CatalogNamespace") or "")
        item_id = str(data.get("CatalogItemId") or "")
        if not namespace or not item_id:
            result.errors.append(f"Manifesto sem identificação: {title}")
            continue
        seen.add(app_name)
        location = str(data.get("InstallLocation") or "").strip() or None
        result.games.append(StoreGame(
            store="epic", external_id=app_name, title=title,
            launch_type="protocol", launch_target=launch_uri(namespace, item_id, app_name),
            install_dir=location,
        ))
    result.games.sort(key=lambda g: g.title.casefold())
    result.message = found_message(len(result.games))
    return result
