"""Minecraft: Launcher oficial (Java), Bedrock, CurseForge e Modrinth App.

Tudo aqui é **somente leitura**, com uma única exceção opcional e autorizada
pelo usuário (``select_java_installation``). Os arquivos das plataformas
nunca são criados, apagados ou reescritos por este módulo.

Onde cada plataforma guarda os dados (conferido nas versões atuais):

* **Minecraft Launcher** (Microsoft Store/Xbox, pacote
  ``Microsoft.4297127D64EC6_8wekyb3d8bbwe``, ou o instalador antigo
  ``MinecraftLauncher.exe``): as instalações ficam em
  ``%APPDATA%\\.minecraft\\launcher_profiles.json`` (chave ``profiles``) e as
  versões em ``versions\\<id>\\<id>.json``. O launcher não tem um comando
  documentado para iniciar uma instalação: ele é aberto e mostra
  selecionada a instalação usada mais recentemente (``lastUsed``).
* **Minecraft Bedrock** (pacote ``Microsoft.MinecraftUWP_8wekyb3d8bbwe``),
  aberto pelo Windows com ``shell:AppsFolder\\<pacote>!<aplicativo>``. O
  Minecraft Preview (``Microsoft.MinecraftWindowsBeta_...``) nunca é usado.
* **CurseForge**: cada instância é uma pasta em ``<raiz>\\Instances`` com um
  ``minecraftinstance.json`` (campo ``guid``). A raiz vem da configuração
  do app (``%APPDATA%\\CurseForge\\storage.json`` → ``minecraft-settings``).
  O app abre a instância pelo mesmo link que ele grava nos atalhos da área
  de trabalho: ``curseforge://launch-game?instanceId=<guid>&gameId=432``.
* **Modrinth App**: as instâncias ficam no banco SQLite
  ``%APPDATA%\\ModrinthApp\\app.db`` (tabelas ``instances`` e
  ``instance_content_sets``), aberto só para leitura, e as pastas em
  ``profiles\\<path>``. O app abre a instância pelo link dos atalhos dele:
  ``modrinth://launch/instance/<id>``.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

log = logging.getLogger("nexus.minecraft")

# Origens (campo ``source`` dos jogos) — identificam o mecanismo de abertura.
JAVA = "minecraft_java"
BEDROCK = "minecraft_bedrock"
CURSEFORGE = "curseforge"
MODRINTH = "modrinth"
SOURCES = (JAVA, BEDROCK, CURSEFORGE, MODRINTH)

SOURCE_LABELS = {
    JAVA: "Minecraft Java Edition",
    BEDROCK: "Minecraft Bedrock Edition",
    CURSEFORGE: "CurseForge",
    MODRINTH: "Modrinth",
}

LAUNCHER_PACKAGE = ("Microsoft.4297127D64EC6", "8wekyb3d8bbwe")
BEDROCK_PACKAGE = ("Microsoft.MinecraftUWP", "8wekyb3d8bbwe")
BEDROCK_PROCESS = "Minecraft.Windows.exe"
LAUNCHER_PROCESSES = ("minecraft.exe", "minecraftlauncher.exe")
CURSEFORGE_GAME_ID = 432
JAVA_PROCESS_NAMES = ("javaw.exe", "java.exe")
BEDROCK_KEY = "bedrock"

MAX_INSTANCES = 500
MAX_JSON_BYTES = 64 * 1024 * 1024
MAX_VERSION_JSON_BYTES = 8 * 1024 * 1024
MAX_ICON_BYTES = 4 * 1024 * 1024

LATEST_NAMES = {"latest-release": "Última versão", "latest-snapshot": "Último snapshot"}


class MinecraftError(Exception):
    """Falha com mensagem pronta para o usuário."""


@dataclass
class Instance:
    """Instalação (Java), aplicativo (Bedrock) ou instância (CurseForge/Modrinth)."""

    source: str
    key: str                              # identificador estável na plataforma
    name: str
    game_version: str | None = None       # versão do Minecraft (None = não identificada)
    loader: str | None = None             # Fabric, Forge, NeoForge, Quilt, OptiFine, Vanilla...
    loader_version: str | None = None
    path: str | None = None               # pasta do jogo (gameDir)
    icon_file: str | None = None          # imagem local da plataforma
    icon_data: bytes | None = None        # imagem embutida (PNG)
    last_played: str | None = None        # ISO-8601 UTC
    problem: str | None = None            # motivo de não poder iniciar (None = disponível)
    version_id: str | None = None         # Java: versão usada pelo launcher
    profile_type: str | None = None       # Java: custom | latest-release | latest-snapshot

    @property
    def available(self) -> bool:
        return self.problem is None

    def icon_ref(self) -> str | None:
        """Identifica a imagem atual (para não importar a mesma de novo)."""
        if self.icon_file:
            try:
                stat = Path(self.icon_file).stat()
                return f"file:{self.icon_file}|{stat.st_size}|{int(stat.st_mtime)}"
            except OSError:
                return None
        if self.icon_data:
            import hashlib

            return "data:" + hashlib.sha1(self.icon_data).hexdigest()
        return None


@dataclass
class PlatformScan:
    source: str
    installed: bool
    instances: list[Instance] = field(default_factory=list)
    location: str | None = None           # pasta de dados ou do programa
    version: str | None = None            # versão do programa/pacote, se conhecida
    error: str | None = None              # falha de leitura (não significa que algo foi removido)
    notes: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ utilidades
def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _iso_from_epoch(value) -> str | None:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    if seconds <= 0:
        return None
    if seconds > 10_000_000_000:          # milissegundos
        seconds /= 1000
    try:
        return datetime.fromtimestamp(seconds, timezone.utc).replace(microsecond=0).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _iso_from_text(value) -> str | None:
    if not isinstance(value, str) or not value.strip() or value.startswith(("0001-", "1970-01-01")):
        return None
    text = value.strip().replace("Z", "+00:00")
    match = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(\.\d+)?(.*)$", text)
    if match:
        text = match.group(1) + (match.group(3) or "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _read_json(path: Path, limit: int = MAX_JSON_BYTES):
    """Lê um JSON (aceita BOM). Levanta OSError/ValueError."""
    size = path.stat().st_size
    if size > limit:
        raise ValueError(f"arquivo grande demais ({size} bytes)")
    with open(path, "rb") as fh:
        raw = fh.read()
    return json.loads(raw.decode("utf-8-sig"))


def _env_path(name: str, *parts: str) -> Path | None:
    base = os.environ.get(name)
    return Path(base, *parts) if base else None


def normalize_arg(value: str) -> str:
    """Forma comparável de um argumento de linha de comando (pastas sem
    diferença de maiúsculas, barras ou barra final)."""
    text = str(value).strip().strip('"')
    if not text:
        return ""
    if re.match(r"^[A-Za-z]:[\\/]|^\\\\", text):
        text = os.path.normpath(text.replace("/", "\\")).rstrip("\\")
    return text.casefold()


# --------------------------------------------------------- Windows: pacotes e links
@dataclass(frozen=True)
class Package:
    family: str              # Nome_Editor (ex.: Microsoft.MinecraftUWP_8wekyb3d8bbwe)
    full_name: str
    version: str
    root: Path

    def app_id(self) -> str:
        """Id do aplicativo no manifesto (ex.: "Game"); "App" se não for possível ler."""
        try:
            text = (self.root / "AppxManifest.xml").read_text("utf-8", errors="replace")
        except OSError:
            return "App"
        match = re.search(r"<Application\b[^>]*\bId=\"([^\"]+)\"", text)
        return match.group(1) if match else "App"

    def logo(self) -> Path | None:
        """Logotipo quadrado declarado no manifesto (a maior variante encontrada)."""
        try:
            text = (self.root / "AppxManifest.xml").read_text("utf-8", errors="replace")
        except OSError:
            return None
        names = re.findall(r'(?:Square150x150Logo|Square310x310Logo|Logo)="([^"]+\.png)"', text)
        for rel in names:
            candidate = self.root / rel.replace("/", "\\")
            stem, suffix = candidate.stem, candidate.suffix
            try:
                variants = sorted(candidate.parent.glob(f"{stem}*{suffix}"),
                                  key=lambda p: p.stat().st_size, reverse=True)
            except OSError:
                variants = []
            for path in variants + [candidate]:
                if path.is_file():
                    return path
        return None

    def aumid(self) -> str:
        return f"{self.family}!{self.app_id()}"


def _version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(x) if x.isdigit() else 0 for x in text.split("."))


def find_package(name: str, publisher: str) -> Package | None:
    """Pacote da Microsoft Store/Xbox instalado para o usuário (registro do
    Windows, sem abrir o PowerShell). Usa a versão mais nova."""
    try:
        import winreg
    except ImportError:
        return None
    key_path = (r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion"
                r"\AppModel\Repository\Packages")
    found: list[Package] = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as root:
            index = 0
            while True:
                try:
                    full = winreg.EnumKey(root, index)
                except OSError:
                    break
                index += 1
                parts = full.split("_")
                if len(parts) < 5 or parts[0].casefold() != name.casefold() or parts[-1].casefold() != publisher:
                    continue
                try:
                    with winreg.OpenKey(root, full) as sub:
                        folder, _ = winreg.QueryValueEx(sub, "PackageRootFolder")
                except OSError:
                    continue
                path = Path(str(folder))
                if path.is_dir():
                    found.append(Package(f"{parts[0]}_{parts[-1]}", full, parts[1], path))
    except OSError:
        return None
    if not found:
        return None
    return max(found, key=lambda p: _version_tuple(p.version))


def protocol_command(scheme: str) -> str | None:
    """Comando registrado para abrir links ``scheme:`` (None se ninguém abre)."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, scheme) as key:
            winreg.QueryValueEx(key, "URL Protocol")
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{scheme}\shell\open\command") as key:
            value, _ = winreg.QueryValueEx(key, "")
        return str(value)
    except (ImportError, OSError):
        return None


def program_from_command(command: str | None) -> Path | None:
    if not command:
        return None
    match = re.match(r'^\s*"([^"]+)"|^\s*(\S+)', command)
    if not match:
        return None
    path = Path(match.group(1) or match.group(2))
    return path if path.is_file() else None


def _uninstall_location(display_name: str) -> Path | None:
    try:
        import winreg
    except ImportError:
        return None
    roots = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    )
    for hive, path in roots:
        try:
            with winreg.OpenKey(hive, path) as root:
                index = 0
                while True:
                    try:
                        sub_name = winreg.EnumKey(root, index)
                    except OSError:
                        break
                    index += 1
                    try:
                        with winreg.OpenKey(root, sub_name) as sub:
                            name, _ = winreg.QueryValueEx(sub, "DisplayName")
                            if str(name).strip().casefold() != display_name.casefold():
                                continue
                            location, _ = winreg.QueryValueEx(sub, "InstallLocation")
                            if location and Path(location).is_dir():
                                return Path(location)
                    except OSError:
                        continue
        except OSError:
            continue
    return None


# ================================================================ Java (launcher)
@dataclass(frozen=True)
class JavaLauncher:
    kind: str               # store | legacy
    target: str             # shell:AppsFolder\... ou caminho do MinecraftLauncher.exe
    work_dir: Path          # pasta .minecraft
    version: str | None = None

    @property
    def profiles_file(self) -> Path:
        return self.work_dir / "launcher_profiles.json"


def default_work_dir() -> Path:
    return _env_path("APPDATA", ".minecraft") or Path.home() / "AppData" / "Roaming" / ".minecraft"


def detect_java_launcher(work_dir: Path | None = None) -> JavaLauncher | None:
    work = Path(work_dir) if work_dir else default_work_dir()
    package = find_package(*LAUNCHER_PACKAGE)
    if package is not None:
        return JavaLauncher("store", f"shell:AppsFolder\\{package.aumid()}", work, package.version)
    candidates = []
    location = _uninstall_location("Minecraft Launcher")
    if location:
        candidates.append(location / "MinecraftLauncher.exe")
    for env in ("ProgramFiles(x86)", "ProgramFiles"):
        base = _env_path(env, "Minecraft Launcher", "MinecraftLauncher.exe")
        if base:
            candidates.append(base)
    for exe in candidates:
        if exe.is_file():
            return JavaLauncher("legacy", str(exe), work)
    return None


_LOADER_LIBS = (
    ("NeoForge", "net.neoforged:"),
    ("Quilt", "org.quiltmc:quilt-loader:"),
    ("Fabric", "net.fabricmc:fabric-loader:"),
    ("Forge", "net.minecraftforge:"),
)


def _loader_from_id(version_id: str) -> tuple[str | None, str | None, str | None]:
    """(loader, versão do loader, versão do Minecraft) pelo nome da versão."""
    vid = version_id.strip()
    low = vid.casefold()
    m = re.match(r"^(?:.*-)?(fabric|quilt)-loader-([^-]+)-(.+)$", low)
    if m:
        return m.group(1).capitalize(), vid[m.start(2):m.end(2)], vid[m.start(3):]
    m = re.match(r"^neoforge-(.+)$", low)
    if m:
        return "NeoForge", vid[m.start(1):], None
    m = re.match(r"^(.+?)-forge-?(.+)$", low)
    if m:
        return "Forge", vid[m.start(2):], vid[: m.end(1)]
    m = re.match(r"^(.+?)-optifine_(.+)$", low)
    if m:
        return "OptiFine", vid[m.start(2):], vid[: m.end(1)]
    return None, None, None


def java_version_info(work_dir: Path, version_id: str) -> tuple[str | None, str | None, str | None]:
    """(versão do Minecraft, loader, versão do loader) de uma versão do launcher,
    lendo ``versions\\<id>\\<id>.json`` quando existe."""
    loader, loader_version, mc_version = _loader_from_id(version_id)
    data = None
    if re.fullmatch(r"[\w.\- +]+", version_id or ""):
        path = work_dir / "versions" / version_id / f"{version_id}.json"
        try:
            data = _read_json(path, MAX_VERSION_JSON_BYTES)
        except (OSError, ValueError):
            data = None
    if isinstance(data, dict):
        inherits = data.get("inheritsFrom")
        if isinstance(inherits, str) and inherits.strip():
            mc_version = inherits.strip()
        names = [lib.get("name", "") for lib in data.get("libraries", []) if isinstance(lib, dict)]
        for label, prefix in _LOADER_LIBS:
            lib = next((n for n in names if isinstance(n, str) and n.startswith(prefix)), None)
            if lib:
                if loader is None or loader == label:
                    loader = label
                    if label in ("Fabric", "Quilt") and lib.count(":") >= 2:
                        loader_version = loader_version or lib.split(":")[2]
                break
        if loader is None and not inherits:
            # Versão sem loader (lançamento ou snapshot do próprio Minecraft).
            mc_version = mc_version or (data.get("id") if isinstance(data.get("id"), str) else None)
            loader = "Vanilla"
    if loader is None and mc_version is None and version_id and re.fullmatch(r"[\w.\-]+", version_id):
        # Sem loader: o nome da versão é a própria versão do Minecraft (ex.: 1.21.11, 26.1).
        mc_version = version_id
        loader = "Vanilla"
    if loader is not None and mc_version is None and loader in ("Fabric", "Quilt"):
        mc_version = version_id.rsplit("-", 1)[-1]
    return mc_version, loader, loader_version


def _data_uri_png(value) -> bytes | None:
    if not isinstance(value, str) or not value.startswith("data:image/"):
        return None
    try:
        header, payload = value.split(",", 1)
        if ";base64" not in header:
            return None
        data = base64.b64decode(payload, validate=False)
    except (ValueError, base64.binascii.Error):
        return None
    return data if 0 < len(data) <= MAX_ICON_BYTES else None


def read_java_profiles(work_dir: Path) -> dict[str, dict]:
    """Instalações do ``launcher_profiles.json`` (chave -> dados). Levanta
    ``MinecraftError`` se o arquivo existir mas não puder ser lido."""
    path = Path(work_dir) / "launcher_profiles.json"
    if not path.is_file():
        return {}
    try:
        data = _read_json(path)
    except (OSError, ValueError) as exc:
        raise MinecraftError(f"Não foi possível ler {path.name}: {exc}") from exc
    profiles = data.get("profiles") if isinstance(data, dict) else None
    if not isinstance(profiles, dict):
        return {}
    return {str(k): v for k, v in profiles.items() if isinstance(v, dict)}


def java_instance(key: str, profile: dict, work_dir: Path) -> Instance:
    kind = str(profile.get("type") or "custom")
    version_id = str(profile.get("lastVersionId") or "").strip() or None
    name = str(profile.get("name") or "").strip()
    if not name:
        name = LATEST_NAMES.get(kind, version_id or key)
    game_dir = str(profile.get("gameDir") or "").strip() or str(work_dir)
    inst = Instance(JAVA, key, name[:200], path=game_dir, version_id=version_id, profile_type=kind,
                    last_played=_iso_from_text(profile.get("lastUsed")),
                    icon_data=_data_uri_png(profile.get("icon")))
    if kind in LATEST_NAMES or version_id in LATEST_NAMES:
        inst.game_version = "Mais recente" if kind == "latest-release" else "Snapshot mais recente"
        inst.loader = "Vanilla"
        inst.version_id = None          # o launcher decide a versão na hora
    elif version_id:
        inst.game_version, inst.loader, inst.loader_version = java_version_info(work_dir, version_id)
    return inst


def scan_java(work_dir: Path | None = None) -> PlatformScan:
    launcher = detect_java_launcher(work_dir)
    work = Path(work_dir) if work_dir else default_work_dir()
    if launcher is None:
        return PlatformScan(JAVA, False, location=str(work))
    scan = PlatformScan(JAVA, True, location=str(launcher.work_dir), version=launcher.version)
    try:
        profiles = read_java_profiles(launcher.work_dir)
    except MinecraftError as exc:
        scan.error = str(exc)
        return scan
    for key, profile in list(profiles.items())[:MAX_INSTANCES]:
        try:
            scan.instances.append(java_instance(key, profile, launcher.work_dir))
        except Exception as exc:  # noqa: BLE001 - uma instalação estranha não derruba as outras
            log.warning("Instalação ignorada (%s): %s", key, exc)
    if not profiles:
        scan.notes.append("O Minecraft Launcher ainda não tem instalações (abra-o uma vez).")
    return scan


def java_launcher_running() -> bool:
    import psutil

    for proc in psutil.process_iter(["name"]):
        name = (proc.info.get("name") or "").casefold()
        if name in LAUNCHER_PROCESSES:
            if name == "minecraft.exe":
                try:
                    exe = (proc.exe() or "").casefold()
                except (psutil.Error, OSError):
                    exe = ""
                if LAUNCHER_PACKAGE[0].casefold() not in exe:
                    continue
            return True
    return False


def select_java_installation(work_dir: Path, key: str, backup_dir: Path) -> None:
    """Marca a instalação como a usada por último (campo ``lastUsed``), para
    o launcher abri-la já selecionada. Só é chamada com autorização do
    usuário. Nada além desse campo muda; antes, uma cópia do arquivo
    original é guardada em ``backup_dir``. Levanta ``MinecraftError``."""
    path = Path(work_dir) / "launcher_profiles.json"
    try:
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise MinecraftError(f"Não foi possível ler {path}: {exc}") from exc
    profiles = data.get("profiles") if isinstance(data, dict) else None
    if not isinstance(profiles, dict) or not isinstance(profiles.get(key), dict):
        raise MinecraftError("A instalação não existe mais no Minecraft Launcher.")
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + \
        f"{datetime.now(timezone.utc).microsecond // 1000:03d}Z"
    profiles[key]["lastUsed"] = stamp
    text = json.dumps(data, indent=2, ensure_ascii=False)
    json.loads(text)        # confere antes de gravar
    try:
        backup_dir.mkdir(parents=True, exist_ok=True)
        (backup_dir / "launcher_profiles.json.bak").write_bytes(raw)
        tmp = path.with_name(path.name + ".nexusplay-tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except OSError as exc:
        try:
            path.with_name(path.name + ".nexusplay-tmp").unlink(missing_ok=True)
        except OSError:
            pass
        raise MinecraftError(f"Não foi possível pré-selecionar a instalação: {exc}") from exc
    log.info("Instalação %s marcada como a mais recente no Minecraft Launcher", key)


# ===================================================================== Bedrock
def detect_bedrock() -> Package | None:
    return find_package(*BEDROCK_PACKAGE)


def bedrock_target(package: Package) -> str:
    return f"shell:AppsFolder\\{package.aumid()}"


def scan_bedrock() -> PlatformScan:
    package = detect_bedrock()
    if package is None:
        return PlatformScan(BEDROCK, False)
    logo = package.logo()
    inst = Instance(BEDROCK, BEDROCK_KEY, "Minecraft Bedrock Edition", path=None,
                    icon_file=str(logo) if logo else None)
    return PlatformScan(BEDROCK, True, [inst], location=str(package.root), version=package.version)


# ================================================================== CurseForge
CF_LOADER_TYPES = {1: "Forge", 4: "Fabric", 5: "Quilt", 6: "NeoForge"}


def curseforge_launch_url(guid: str) -> str:
    return f"curseforge://launch-game?instanceId={quote(guid, safe='-')}&gameId={CURSEFORGE_GAME_ID}"


def curseforge_root() -> Path:
    """Pasta de Minecraft do CurseForge (configurável no app)."""
    storage = _env_path("APPDATA", "CurseForge", "storage.json")
    if storage and storage.is_file():
        try:
            data = _read_json(storage, 32 * 1024 * 1024)
            settings = data.get("minecraft-settings") if isinstance(data, dict) else None
            if isinstance(settings, str):
                settings = json.loads(settings)
            root = settings.get("minecraftRoot") if isinstance(settings, dict) else None
            if isinstance(root, str) and root.strip():
                return Path(root.strip())
        except (OSError, ValueError, AttributeError):
            log.warning("Configuração do CurseForge ilegível; usando a pasta padrão")
    return Path.home() / "curseforge" / "minecraft"


def _cf_loader(data: dict) -> tuple[str | None, str | None]:
    base = data.get("baseModLoader")
    if not isinstance(base, dict):
        return ("Vanilla", None) if data.get("isVanilla") or data.get("baseModLoader") is None else (None, None)
    name = str(base.get("name") or "")
    loader = CF_LOADER_TYPES.get(base.get("type"))
    if loader is None:
        prefix = name.split("-", 1)[0].casefold()
        loader = {"forge": "Forge", "fabric": "Fabric", "quilt": "Quilt", "neoforge": "NeoForge"}.get(prefix)
    version = base.get("forgeVersion") or (name.split("-", 1)[1] if "-" in name else None)
    if loader == "Fabric" and isinstance(version, str) and version.count("-") >= 1 and name.count("-") >= 2:
        version = name.split("-")[1]
    return loader, (str(version) if version else None)


_cf_cache: dict[str, tuple[int, int, Instance | None]] = {}
_cf_lock = threading.Lock()


def read_curseforge_instance(folder: Path) -> Instance | None:
    """Instância de uma pasta (None se a pasta não for uma instância de Minecraft)."""
    meta = folder / "minecraftinstance.json"
    try:
        stat = meta.stat()
    except OSError:
        return None
    cache_key = str(meta).casefold()
    with _cf_lock:
        cached = _cf_cache.get(cache_key)
    if cached and cached[0] == stat.st_mtime_ns and cached[1] == stat.st_size:
        return cached[2]
    try:
        data = _read_json(meta)
    except (OSError, ValueError) as exc:
        log.warning("minecraftinstance.json ilegível em %s: %s", folder, exc)
        with _cf_lock:
            _cf_cache[cache_key] = (stat.st_mtime_ns, stat.st_size, None)
        return None
    result: Instance | None = None
    if isinstance(data, dict) and str(data.get("gameTypeID", CURSEFORGE_GAME_ID)) == str(CURSEFORGE_GAME_ID):
        guid = str(data.get("guid") or "").strip()
        if re.fullmatch(r"[0-9a-fA-F-]{16,64}", guid):
            loader, loader_version = _cf_loader(data)
            image = data.get("profileImagePath")
            result = Instance(
                CURSEFORGE, guid.lower(), str(data.get("name") or folder.name).strip()[:200] or folder.name,
                game_version=str(data.get("gameVersion") or "").strip() or None,
                loader=loader, loader_version=loader_version, path=str(folder),
                icon_file=image if isinstance(image, str) and image and Path(image).is_file() else None,
                last_played=_iso_from_text(data.get("lastPlayed")),
            )
    with _cf_lock:
        _cf_cache[cache_key] = (stat.st_mtime_ns, stat.st_size, result)
    return result


def detect_curseforge() -> Path | None:
    """Programa do CurseForge (pelo link ``curseforge:`` registrado)."""
    return program_from_command(protocol_command("curseforge"))


def scan_curseforge(root: Path | None = None) -> PlatformScan:
    program = detect_curseforge()
    base = Path(root) if root else curseforge_root()
    scan = PlatformScan(CURSEFORGE, program is not None, location=str(base))
    if program is None:
        return scan
    instances_dir = base / "Instances"
    if not instances_dir.is_dir():
        scan.notes.append(f"A pasta de instâncias não existe: {instances_dir}")
        return scan
    try:
        folders = sorted((p for p in instances_dir.iterdir() if p.is_dir()), key=lambda p: p.name.casefold())
    except OSError as exc:
        scan.error = f"Não foi possível ler {instances_dir}: {exc}"
        return scan
    seen: set[str] = set()
    for folder in folders[:MAX_INSTANCES]:
        inst = read_curseforge_instance(folder)
        if inst is None or inst.key in seen:
            continue
        seen.add(inst.key)
        scan.instances.append(inst)
    return scan


def curseforge_instance_matches(folder: str | None, guid: str) -> bool:
    if not folder:
        return False
    inst = read_curseforge_instance(Path(folder))
    return inst is not None and inst.key == guid.lower()


# ===================================================================== Modrinth
MODRINTH_LOADERS = {"forge": "Forge", "neoforge": "NeoForge", "fabric": "Fabric", "quilt": "Quilt",
                    "vanilla": "Vanilla"}
MODRINTH_STAGES = {
    "installing": "instalando", "pack_installing": "instalando o modpack",
    "not_installed": "não instalada", "minecraft_installing": "instalando o Minecraft",
}


def modrinth_launch_url(instance_id: str) -> str:
    return "modrinth://launch/instance/" + quote(instance_id, safe="")


def modrinth_data_dir() -> Path | None:
    for parts in (("ModrinthApp",), ("com.modrinth.theseus",)):
        path = _env_path("APPDATA", *parts)
        if path and (path / "app.db").is_file():
            return path
    return None


def detect_modrinth() -> Path | None:
    return program_from_command(protocol_command("modrinth"))


def _open_readonly(db_path: Path) -> sqlite3.Connection:
    uri = "file:" + quote(str(db_path).replace("\\", "/"), safe="/:") + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=3)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = 1")
    return conn


def read_modrinth(data_dir: Path) -> tuple[list[Instance], Path]:
    """Instâncias do banco do Modrinth App (aberto só para leitura).
    Levanta ``MinecraftError``."""
    db_path = data_dir / "app.db"
    try:
        conn = _open_readonly(db_path)
    except sqlite3.Error as exc:
        raise MinecraftError(f"Não foi possível abrir o banco do Modrinth App: {exc}") from exc
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"instances", "instance_content_sets"} <= tables:
            raise MinecraftError("Esta versão do Modrinth App usa um formato que o Nexus Play não reconhece. "
                                 "Atualize o Modrinth App.")
        custom = None
        if "settings" in tables:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(settings)")}
            if "custom_dir" in cols:
                row = conn.execute("SELECT custom_dir FROM settings LIMIT 1").fetchone()
                custom = row[0] if row else None
        base = Path(custom) if custom and Path(custom).is_dir() else data_dir
        rows = conn.execute(
            "SELECT i.id, i.path, i.name, i.icon_path, i.install_stage, i.last_played, "
            "c.game_version, c.loader, c.loader_version "
            "FROM instances i LEFT JOIN instance_content_sets c ON c.id = i.applied_content_set_id "
            "ORDER BY i.name COLLATE NOCASE LIMIT ?", (MAX_INSTANCES,)).fetchall()
    except sqlite3.Error as exc:
        raise MinecraftError(f"Não foi possível ler o banco do Modrinth App: {exc}") from exc
    finally:
        conn.close()
    profiles = base / "profiles"
    result = []
    for r in rows:
        key = str(r["id"] or "").strip()
        rel = str(r["path"] or "").strip()
        if not key or not rel or "/" in rel or "\\" in rel or rel in (".", ".."):
            continue
        folder = profiles / rel
        loader_raw = str(r["loader"] or "").strip().casefold()
        icon = r["icon_path"]
        inst = Instance(
            MODRINTH, key, str(r["name"] or rel).strip()[:200] or rel,
            game_version=str(r["game_version"] or "").strip() or None,
            loader=MODRINTH_LOADERS.get(loader_raw, loader_raw.capitalize() or None) if loader_raw else None,
            loader_version=str(r["loader_version"] or "").strip() or None,
            path=str(folder),
            icon_file=icon if isinstance(icon, str) and icon and Path(icon).is_file() else None,
            last_played=_iso_from_epoch(r["last_played"]),
        )
        stage = str(r["install_stage"] or "")
        if stage != "installed":
            inst.problem = ("A instalação desta instância não terminou no Modrinth App"
                            f" ({MODRINTH_STAGES.get(stage, stage or 'situação desconhecida')}).")
        elif not folder.is_dir():
            inst.problem = "A pasta da instância não foi encontrada."
        result.append(inst)
    return result, base


def scan_modrinth(data_dir: Path | None = None) -> PlatformScan:
    program = detect_modrinth()
    data = Path(data_dir) if data_dir else modrinth_data_dir()
    scan = PlatformScan(MODRINTH, program is not None, location=str(data) if data else None)
    if program is None:
        return scan
    if data is None:
        scan.notes.append("O Modrinth App ainda não criou a pasta de dados (abra-o uma vez).")
        return scan
    try:
        scan.instances, base = read_modrinth(data)
        scan.location = str(base)
    except MinecraftError as exc:
        scan.error = str(exc)
    return scan


# ================================================================== situação
def scan(source: str) -> PlatformScan:
    """Lê a plataforma (pode rodar fora da thread principal)."""
    if source == JAVA:
        return scan_java()
    if source == BEDROCK:
        return scan_bedrock()
    if source == CURSEFORGE:
        return scan_curseforge()
    if source == MODRINTH:
        return scan_modrinth()
    raise ValueError(f"Origem desconhecida: {source}")


_profiles_cache: dict[str, tuple[int, int, frozenset[str]]] = {}


def java_profile_exists(key: str, work_dir: Path | None = None) -> bool:
    path = (Path(work_dir) if work_dir else default_work_dir()) / "launcher_profiles.json"
    try:
        stat = path.stat()
    except OSError:
        return False
    cache_key = str(path).casefold()
    cached = _profiles_cache.get(cache_key)
    if not cached or cached[0] != stat.st_mtime_ns or cached[1] != stat.st_size:
        try:
            keys = frozenset(read_java_profiles(path.parent))
        except MinecraftError:
            return True     # ilegível agora: não conclui que foi removida
        cached = (stat.st_mtime_ns, stat.st_size, keys)
        _profiles_cache[cache_key] = cached
    return key in cached[2]


def install_status(source: str, external_id: str | None, install_dir: str | None) -> str:
    """installed / not_installed de um jogo do Minecraft (verificação rápida)."""
    key = external_id or ""
    try:
        if source == JAVA:
            return "installed" if key and java_profile_exists(key) else "not_installed"
        if source == BEDROCK:
            return "installed" if detect_bedrock() is not None else "not_installed"
        if source == CURSEFORGE:
            return "installed" if curseforge_instance_matches(install_dir, key) else "not_installed"
        if source == MODRINTH:
            return "installed" if install_dir and Path(install_dir).is_dir() else "not_installed"
    except OSError:
        return "not_installed"
    return "unknown"
