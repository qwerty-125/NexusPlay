"""Curations do Flashpoint (aba “Curar” do Flashpoint Launcher).

Como o Flashpoint guarda as curations (verificado na instalação e no código
do Launcher 14):

- Cada curation é uma pasta em ``Curations/Working/<pasta>`` com
  ``meta.yaml`` (metadados), ``content/`` (arquivos do jogo, organizados por
  domínio), ``logo.png`` e ``ss.png``. A pasta é o identificador da curation
  no Launcher; o ``UUID`` do ``meta.yaml`` só vira ID de jogo quando a
  curation é publicada na biblioteca principal.
- Curations importadas (.7z) ou criadas na aba Curar também ficam em
  ``Working``; ``Exported`` guarda os pacotes exportados.

Como o Launcher abre uma curation: o botão “Executar” da aba Curar envia ao
backend local do Launcher a mensagem ``LAUNCH_CURATION`` com a curation
carregada (``CURATE_GET_LIST``). O backend vincula ``content/`` ao htdocs,
instala a plataforma se preciso, inicia os servidores e o player. Não existe
URL ``flashpoint://`` para curations, então o Nexus Play usa exatamente esse
canal: WebSocket em ``localhost`` (portas de ``Launcher/config.json``),
autenticado com o ``secret.dat`` da própria instalação. Os números das
mensagens são lidos do código do Launcher instalado, para acompanhar a versão.

O Nexus Play nunca altera ``meta.yaml`` nem os arquivos das curations.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from nexus_play.integrations.flashpoint import FlashpointError, FlashpointInstall

log = logging.getLogger("nexus.flashpoint.curations")

WORKING = Path("Curations") / "Working"
EXPORTED = Path("Curations") / "Exported"
ASAR = Path("Launcher") / "resources" / "app.asar"
SPECIAL_APP_PATHS = (":browser-mode:", ":message:", ":extras:")

_SAFE_FOLDER = re.compile(r"^[^\\/:*?\"<>|]+$")


def is_curation_key(value: str | None) -> bool:
    return bool(value and value.strip() and _SAFE_FOLDER.match(value.strip()) and value.strip() not in (".", ".."))


# ---------------------------------------------------------------- leitura
@dataclass
class Curation:
    folder: str
    path: Path
    title: str
    uuid: str = ""
    library: str = "arcade"
    platforms: list[str] = field(default_factory=list)
    primary_platform: str = ""
    developer: str = ""
    publisher: str = ""
    release_date: str = ""
    description: str = ""
    notes: str = ""
    series: str = ""
    play_mode: str = ""
    status: str = ""
    tags: list[str] = field(default_factory=list)
    application_path: str = ""
    launch_command: str = ""
    additional_apps: int = 0
    logo: str | None = None
    screenshot: str | None = None
    problems: list[str] = field(default_factory=list)

    @property
    def platform(self) -> str:
        return self.primary_platform or (self.platforms[0] if self.platforms else "")

    @property
    def year(self) -> str:
        m = re.match(r"(\d{4})", self.release_date or "")
        return m.group(1) if m else ""

    @property
    def launchable(self) -> bool:
        """Tem o mínimo para o Launcher abrir (metadados, comando e conteúdo)."""
        return not self.problems


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "; ".join(_text(v) for v in value)
    return str(value).strip()


def _split(value) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [_text(v) for v in value if _text(v)]
    return [p.strip() for p in _text(value).split(";") if p.strip()]


def _image(folder: Path, name: str) -> str | None:
    p = folder / name
    try:
        return str(p) if p.is_file() and p.stat().st_size > 0 else None
    except OSError:
        return None


def read_curation(folder: Path, fp_root: Path | None = None) -> Curation:
    """Lê uma pasta de curation (sem alterar nada). Problemas viram avisos."""
    import yaml

    cur = Curation(folder=folder.name, path=folder, title=folder.name)
    cur.logo = _image(folder, "logo.png")
    cur.screenshot = _image(folder, "ss.png")
    meta_path = folder / "meta.yaml"
    if not meta_path.is_file():
        alt = folder / "meta.yml"
        meta_path = alt if alt.is_file() else meta_path
    if not meta_path.is_file():
        cur.problems.append("Sem arquivo de metadados (meta.yaml).")
        return cur
    try:
        with open(meta_path, encoding="utf-8-sig") as fh:
            meta = yaml.safe_load(fh) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        cur.problems.append(f"Não foi possível ler o meta.yaml: {exc}")
        return cur
    if not isinstance(meta, dict):
        cur.problems.append("O meta.yaml não está no formato esperado.")
        return cur

    def get(*keys: str):
        for key in keys:
            if key in meta and meta[key] is not None:
                return meta[key]
        return None

    cur.title = _text(get("Title")) or folder.name
    cur.uuid = _text(get("UUID"))
    cur.library = (_text(get("Library")) or "arcade").casefold()
    cur.platforms = _split(get("Platforms", "Platform"))
    cur.primary_platform = _text(get("Primary Platform"))
    cur.developer = _text(get("Developer"))
    cur.publisher = _text(get("Publisher"))
    cur.release_date = _text(get("Release Date"))
    cur.description = _text(get("Original Description"))
    cur.notes = _text(get("Game Notes", "Notes"))
    cur.series = _text(get("Series"))
    cur.play_mode = _text(get("Play Mode"))
    cur.status = _text(get("Status"))
    cur.tags = _split(get("Tags"))
    cur.application_path = _text(get("Application Path"))
    cur.launch_command = _text(get("Launch Command"))
    apps = get("Additional Applications")
    cur.additional_apps = len(apps) if isinstance(apps, (dict, list)) else 0

    if not cur.launch_command and cur.application_path not in SPECIAL_APP_PATHS:
        cur.problems.append("Sem comando de inicialização (Launch Command).")
    if not cur.application_path:
        cur.problems.append("Sem programa de inicialização (Application Path).")
    elif Path(cur.application_path).is_absolute() and not Path(cur.application_path).exists():
        # Caminhos dentro do Flashpoint (FPSoftware…) são instalados pelo
        # próprio Launcher quando necessário; só caminhos externos são conferidos.
        cur.problems.append(f"Programa não encontrado: {cur.application_path}")
    content = folder / "content"
    try:
        has_content = content.is_dir() and any(content.iterdir())
    except OSError:
        has_content = False
    if not has_content and cur.application_path not in SPECIAL_APP_PATHS:
        cur.problems.append("A pasta content está vazia ou não existe.")
    return cur


def working_dir(install: FlashpointInstall) -> Path:
    return install.root / WORKING


def list_curations(install: FlashpointInstall) -> list[Curation]:
    base = working_dir(install)
    if not base.is_dir():
        return []
    result = []
    try:
        entries = sorted((p for p in base.iterdir() if p.is_dir() and not p.name.startswith(".")),
                         key=lambda p: p.name.casefold())
    except OSError as exc:
        raise FlashpointError(f"Não foi possível ler a pasta de curations: {exc}") from exc
    for folder in entries:
        try:
            result.append(read_curation(folder, install.root))
        except OSError as exc:
            cur = Curation(folder=folder.name, path=folder, title=folder.name)
            cur.problems.append(str(exc))
            result.append(cur)
    result.sort(key=lambda c: c.title.casefold())
    return result


def exported_count(install: FlashpointInstall) -> int:
    folder = install.root / EXPORTED
    try:
        return sum(1 for p in folder.iterdir() if p.suffix.casefold() in (".7z", ".zip")) if folder.is_dir() else 0
    except OSError:
        return 0


def get_curation(install: FlashpointInstall, key: str) -> Curation | None:
    if not is_curation_key(key):
        return None
    folder = working_dir(install) / key
    return read_curation(folder, install.root) if folder.is_dir() else None


# ------------------------------------------------- canal do Launcher (abrir)
@dataclass(frozen=True)
class BackProtocol:
    launch_curation: int
    get_list: int
    scan_new: int | None


_protocol_cache: dict[tuple[str, int, int], BackProtocol] = {}


def read_protocol(install: FlashpointInstall) -> BackProtocol:
    """Números das mensagens, lidos do código do Launcher instalado."""
    asar = install.root / ASAR
    try:
        st = asar.stat()
    except OSError as exc:
        raise FlashpointError("Os arquivos do Flashpoint Launcher não foram encontrados "
                              f"({asar}).") from exc
    key = (str(asar).casefold(), int(st.st_mtime), st.st_size)
    if key in _protocol_cache:
        return _protocol_cache[key]
    data = asar.read_bytes()

    def number(name: str) -> int | None:
        m = re.search(rb'BackIn\["' + name.encode() + rb'"\] = (\d+)\]', data)
        return int(m.group(1)) if m else None

    launch, get_list, scan = number("LAUNCH_CURATION"), number("CURATE_GET_LIST"), number("CURATE_SCAN_NEW_CURATIONS")
    if launch is None or get_list is None:
        raise FlashpointError(
            "Esta versão do Flashpoint Launcher não oferece a abertura de curations da forma esperada. "
            "Abra a curation pela aba Curar do Flashpoint.")
    proto = BackProtocol(launch, get_list, scan)
    _protocol_cache[key] = proto
    return proto


def back_ports(install: FlashpointInstall) -> range:
    try:
        cfg = json.loads((install.root / "Launcher" / "config.json").read_text(encoding="utf-8-sig"))
        lo, hi = int(cfg.get("backPortMin", 12001)), int(cfg.get("backPortMax", 12100))
    except (OSError, ValueError, TypeError):
        lo, hi = 12001, 12100
    if not (0 < lo <= hi < 65536):
        lo, hi = 12001, 12100
    return range(lo, hi + 1)


def read_secret(install: FlashpointInstall) -> str:
    path = install.root / "Launcher" / "secret.dat"
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise FlashpointError("O Flashpoint Launcher ainda não foi aberto nesta instalação "
                              "(arquivo secret.dat ausente). Abra o Flashpoint uma vez.") from exc


def symlink_preference(install: FlashpointInstall) -> bool:
    try:
        prefs = json.loads((install.root / "preferences.json").read_text(encoding="utf-8-sig"))
        return bool(prefs.get("symlinkCurationContent", True))
    except (OSError, ValueError):
        return True


class BackConnection:
    """Conexão com o backend do Flashpoint Launcher (somente em localhost)."""

    def __init__(self, ws) -> None:
        self.ws = ws
        self._next_id = 1

    @classmethod
    def connect(cls, port: int, secret: str, timeout: float = 2.0) -> "BackConnection | None":
        import websocket

        try:
            ws = websocket.create_connection(f"ws://127.0.0.1:{port}", timeout=timeout)
        except (OSError, websocket.WebSocketException):
            return None
        try:
            ws.send(secret)
            reply = ws.recv()
        except (OSError, websocket.WebSocketException):
            ws.close()
            return None
        if reply != "auth successful":
            ws.close()
            return None
        return cls(ws)

    def request(self, msg_type: int, *args, timeout: float = 30.0):
        import websocket

        msg_id = self._next_id
        self._next_id += 1
        self.ws.send(json.dumps({"id": msg_id, "type": msg_type, "args": list(args)}))
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            self.ws.settimeout(remaining)
            try:
                raw = self.ws.recv()
            except websocket.WebSocketTimeoutException as exc:
                raise TimeoutError from exc
            try:
                msg = json.loads(raw)
            except (TypeError, ValueError):
                continue
            # Avisos enviados a todos os clientes têm "type"; respostas, o mesmo "id".
            if isinstance(msg, dict) and msg.get("id") == msg_id and "type" not in msg:
                if msg.get("error"):
                    raise FlashpointError(f"O Flashpoint informou um erro: {msg['error']}")
                return msg.get("result")

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:  # noqa: BLE001
            pass


def listening_ports(ports: range) -> list[int] | None:
    """Portas da faixa com algum programa escutando neste computador, ou None
    se o Windows não deixar listar. É instantâneo: tentar conectar em portas
    fechadas custa cerca de 1 s por porta no Windows (100 portas = 100 s)."""
    try:
        import psutil

        found = {c.laddr.port for c in psutil.net_connections(kind="tcp")
                 if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port in ports}
    except Exception:  # noqa: BLE001 - sem permissão ou sem psutil: usa a sondagem em paralelo
        return None
    return sorted(found)


def find_backend(install: FlashpointInstall, secret: str) -> BackConnection | None:
    """Conecta ao backend do Launcher, se ele estiver aberto. Só tenta as
    portas que estão escutando; se elas não puderem ser listadas, sonda todas
    em paralelo (e não uma a uma)."""
    ports = back_ports(install)
    candidates = listening_ports(ports)
    if candidates is not None:
        for port in candidates:
            conn = BackConnection.connect(port, secret, timeout=2.0)
            if conn is not None:
                return conn
        return None
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=min(len(ports), 50)) as pool:
        for conn in pool.map(lambda port: BackConnection.connect(port, secret, timeout=1.5), ports):
            if conn is not None:
                return conn   # as demais conexões abertas são descartadas ao coletar o lixo
    return None


POLL_INTERVAL = 0.2   # espera entre tentativas enquanto o Launcher abre


def launch_curation(install: FlashpointInstall, key: str, *, start_timeout: float = 120.0,
                    start_launcher=None) -> None:
    """Pede ao Flashpoint Launcher para abrir a curation (como “Executar” na
    aba Curar). Abre o Launcher se ele estiver fechado. Levanta ``FlashpointError``."""
    import websocket

    if not is_curation_key(key):
        raise FlashpointError("Identificador de curation inválido.")
    folder = working_dir(install) / key
    if not folder.is_dir():
        raise FlashpointError(
            f"A curation “{key}” não está mais na aba Curar do Flashpoint (pasta Curations\\Working).")
    proto = read_protocol(install)
    secret = read_secret(install)

    conn = find_backend(install, secret)
    if conn is None:
        if not install.launcher.is_file():
            raise FlashpointError(f"O Flashpoint Launcher não foi encontrado em:\n{install.launcher}")
        log.info("Abrindo o Flashpoint Launcher para executar a curation %s", key)
        if start_launcher is not None:
            start_launcher()
        else:
            subprocess.Popen([str(install.launcher)], cwd=str(install.launcher.parent),  # noqa: S603
                             close_fds=True)
        deadline = time.monotonic() + start_timeout
        while conn is None and time.monotonic() < deadline:
            time.sleep(POLL_INTERVAL)
            secret = read_secret(install)   # o Launcher pode gerar um novo ao abrir
            conn = find_backend(install, secret)
        if conn is None:
            raise FlashpointError("O Flashpoint Launcher não respondeu. Verifique se ele abriu corretamente "
                                  "e tente de novo.")
    try:
        curation = None
        deadline = time.monotonic() + 60.0
        scanned = False
        while curation is None:
            curations = conn.request(proto.get_list, timeout=30.0) or []
            curation = next((c for c in curations if isinstance(c, dict) and c.get("folder") == key), None)
            if curation is not None:
                break
            if curations and not scanned and proto.scan_new is not None:
                conn.request(proto.scan_new, timeout=30.0)   # carrega pastas novas em Working
                scanned = True
                continue
            if curations or time.monotonic() > deadline:
                raise FlashpointError(
                    "O Flashpoint não carregou esta curation. Abra a aba Curar do Flashpoint para conferir.")
            time.sleep(POLL_INTERVAL)   # o Launcher acabou de abrir e ainda está carregando as curations
        try:
            conn.request(proto.launch_curation, {
                "curation": curation, "mad4fp": False,
                "symlinkCurationContent": symlink_preference(install), "override": None,
            }, timeout=45.0)
        except TimeoutError:
            # O Launcher pode demorar a responder enquanto instala a plataforma; o pedido foi entregue.
            log.info("O Launcher não confirmou a execução da curation %s a tempo", key)
    except TimeoutError as exc:
        raise FlashpointError("O Flashpoint Launcher demorou demais para responder.") from exc
    except (OSError, websocket.WebSocketException) as exc:
        raise FlashpointError(f"A comunicação com o Flashpoint Launcher falhou: {exc}") from exc
    finally:
        conn.close()
