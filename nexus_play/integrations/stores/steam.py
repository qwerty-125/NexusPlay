"""Jogos instalados pela Steam (arquivos locais, somente leitura).

* Pasta da Steam: registro (``SteamPath``/``InstallPath``) ou local padrão.
* Bibliotecas: ``steamapps/libraryfolders.vdf``.
* Jogos: ``steamapps/appmanifest_<id>.acf`` totalmente instalados.
* Capas: cache local da própria Steam (``appcache/librarycache``), se existir.
* Início: ``steam://rungameid/<id>`` (a Steam cuida de atualizações e DRM).
"""

from __future__ import annotations

import logging
from pathlib import Path

from nexus_play.integrations.stores import StoreGame, StoreScan, found_message
from nexus_play.integrations.stores.vdf import VdfError, find, loads

log = logging.getLogger("nexus.stores.steam")

# Ferramentas que a Steam instala como "apps" mas não são jogos.
TOOL_APP_IDS = {
    "228980",   # Steamworks Common Redistributables
    "1070560", "1391110", "1628350", "1493710", "2180100", "2805730",  # Steam Linux Runtime
    "250820",   # SteamVR
    "1826330",  # Proton EasyAntiCheat Runtime
    "1161040", "1580130", "1887720", "2348590", "2230260",  # Proton
}
TOOL_NAME_PREFIXES = ("proton ", "steam linux runtime", "steamworks", "steamvr")
STATE_FULLY_INSTALLED = 4

COVER_NAMES = ("library_600x900.jpg", "library_600x900_2x.jpg", "library_capsule.jpg")
HERO_NAMES = ("library_hero.jpg", "library_hero_2x.jpg")


def default_steam_paths() -> list[Path]:
    paths: list[Path] = []
    try:
        import winreg

        for hive, key, value in (
            # HKLM primeiro: guarda o caminho com maiúsculas corretas.
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        ):
            try:
                with winreg.OpenKey(hive, key) as handle:
                    paths.append(Path(str(winreg.QueryValueEx(handle, value)[0])))
            except OSError:
                continue
    except ImportError:  # pragma: no cover
        pass
    paths.append(Path(r"C:\Program Files (x86)\Steam"))
    unique: list[Path] = []
    for p in paths:
        if str(p).casefold() not in {str(u).casefold() for u in unique}:
            unique.append(p)
    return unique


def library_folders(steam_root: Path) -> list[Path]:
    folders = [steam_root]
    vdf_path = steam_root / "steamapps" / "libraryfolders.vdf"
    try:
        data = loads(vdf_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, VdfError) as exc:
        log.info("libraryfolders.vdf ilegível: %s", exc)
        return folders
    root = find(data, "libraryfolders")
    if isinstance(root, dict):
        for entry in root.values():
            path = find(entry, "path") if isinstance(entry, dict) else entry
            if isinstance(path, str) and path.strip():
                p = Path(path)
                if p not in folders:
                    folders.append(p)
    return folders


def _find_image(cache: Path, app_id: str, names: tuple[str, ...]) -> str | None:
    folder = cache / app_id
    for name in names:
        flat = cache / f"{app_id}_{name}"     # formato antigo
        if flat.is_file():
            return str(flat)
        direct = folder / name
        if direct.is_file():
            return str(direct)
    if folder.is_dir():                        # formato novo: subpastas por hash
        for name in names:
            for candidate in folder.glob(f"*/{name}"):
                if candidate.is_file():
                    return str(candidate)
    return None


def parse_manifest(path: Path) -> dict | None:
    try:
        data = loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, VdfError) as exc:
        log.info("Manifesto ilegível %s: %s", path, exc)
        return None
    state = find(data, "AppState")
    return state if isinstance(state, dict) else None


def is_tool(app_id: str, name: str) -> bool:
    return app_id in TOOL_APP_IDS or name.casefold().startswith(TOOL_NAME_PREFIXES)


def scan(steam_roots: list[Path] | None = None) -> StoreScan:
    result = StoreScan("steam", "Steam")
    roots = [p for p in (steam_roots or default_steam_paths()) if (p / "steamapps").is_dir()]
    if not roots:
        result.message = "A Steam não foi encontrada neste computador."
        return result
    result.found = True
    steam_root = roots[0]
    cache = steam_root / "appcache" / "librarycache"
    seen: set[str] = set()
    for library in library_folders(steam_root):
        steamapps = library / "steamapps"
        if not steamapps.is_dir():
            result.errors.append(f"Biblioteca da Steam indisponível: {library}")
            continue
        for manifest in sorted(steamapps.glob("appmanifest_*.acf")):
            state = parse_manifest(manifest)
            if not state:
                result.errors.append(f"Manifesto ilegível: {manifest.name}")
                continue
            app_id = str(find(state, "appid") or "").strip()
            name = str(find(state, "name") or "").strip()
            installdir = str(find(state, "installdir") or "").strip()
            try:
                flags = int(str(find(state, "StateFlags") or "0"))
            except ValueError:
                flags = 0
            if not app_id or not name or app_id in seen or is_tool(app_id, name):
                continue
            if not flags & STATE_FULLY_INSTALLED:
                continue  # baixando ou incompleto
            seen.add(app_id)
            result.games.append(StoreGame(
                store="steam", external_id=app_id, title=name,
                launch_type="protocol", launch_target=f"steam://rungameid/{app_id}",
                install_dir=str(steamapps / "common" / installdir) if installdir else None,
                cover=_find_image(cache, app_id, COVER_NAMES),
                background=_find_image(cache, app_id, HERO_NAMES),
            ))
    result.games.sort(key=lambda g: g.title.casefold())
    result.message = found_message(len(result.games))
    return result
