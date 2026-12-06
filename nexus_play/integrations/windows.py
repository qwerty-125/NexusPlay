"""Integrações com o Windows: iniciar com o Windows, atalhos na área de trabalho,
linha de comando do próprio Nexus Play e reinício do aplicativo.

Iniciar com o Windows usa o lugar padrão por usuário
(``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run``), sem permissões de
administrador. O Windows também guarda se o usuário desativou o item no
Gerenciador de Tarefas (``StartupApproved``); isso é lido e informado.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from nexus_play.paths import PACKAGE_DIR, is_frozen

log = logging.getLogger("nexus.windows")

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
VALUE_NAME = "NexusPlay"
PROJECT_ROOT = PACKAGE_DIR.parent
DEV_LAUNCHER = PROJECT_ROOT / "scripts" / "nexusplay.pyw"
CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008


class WindowsIntegrationError(Exception):
    """Erro com mensagem pronta para o usuário."""


# ------------------------------------------------------------ linha de comando
def launch_command(*args: str) -> list[str]:
    """Comando que abre o Nexus Play sem janela de console.

    No executável compilado é o próprio .exe; no código-fonte, o ``pythonw.exe``
    do ambiente atual com ``scripts\\nexusplay.pyw``."""
    if is_frozen():
        return [sys.executable, *args]
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    return [str(pythonw if pythonw.is_file() else exe), str(DEV_LAUNCHER), *args]


def command_line(parts: list[str]) -> str:
    return subprocess.list2cmdline(parts)


def relaunch(extra_args: list[str] | None = None) -> bool:
    """Abre uma nova instância do Nexus Play (usado para reiniciar). Deve ser
    chamado depois que a instância atual liberou o banco e a instância única."""
    command = launch_command(*(extra_args or []))
    try:
        subprocess.Popen(command, cwd=str(PROJECT_ROOT if not is_frozen() else Path(sys.executable).parent),
                         creationflags=(DETACHED_PROCESS | CREATE_NO_WINDOW) if sys.platform == "win32" else 0,
                         close_fds=True)
    except OSError:
        log.exception("Não foi possível reiniciar o Nexus Play")
        return False
    return True


# --------------------------------------------------------- iniciar com Windows
@dataclass(frozen=True)
class StartupStatus:
    state: str            # off | on | other | disabled
    command: str | None

    @property
    def enabled(self) -> bool:
        return self.state in ("on", "other")


class StartupRegistry:
    """Valor do Nexus Play na chave Run do usuário. As chaves são parâmetros
    para que os testes usem uma chave própria, sem afetar o Windows."""

    def __init__(self, run_key: str = RUN_KEY, approved_key: str = APPROVED_KEY,
                 value_name: str = VALUE_NAME) -> None:
        self.run_key = run_key
        self.approved_key = approved_key
        self.value_name = value_name

    @staticmethod
    def _winreg():
        if sys.platform != "win32":
            raise WindowsIntegrationError("Disponível apenas no Windows.")
        import winreg

        return winreg

    def read(self) -> str | None:
        winreg = self._winreg()
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.run_key) as key:
                value, _kind = winreg.QueryValueEx(key, self.value_name)
                return str(value)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise WindowsIntegrationError(f"Não foi possível ler a inicialização do Windows: {exc}") from exc

    def disabled_by_windows(self) -> bool:
        """True se o item foi desativado no Gerenciador de Tarefas (byte inicial ímpar)."""
        winreg = self._winreg()
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.approved_key) as key:
                value, _kind = winreg.QueryValueEx(key, self.value_name)
        except OSError:
            return False
        return isinstance(value, (bytes, bytearray)) and len(value) > 0 and value[0] % 2 == 1

    def status(self, expected: str) -> StartupStatus:
        command = self.read()
        if command is None:
            return StartupStatus("off", None)
        if self.disabled_by_windows():
            return StartupStatus("disabled", command)
        same = os.path.normcase(command.strip()) == os.path.normcase(expected.strip())
        return StartupStatus("on" if same else "other", command)

    def enable(self, command: str) -> None:
        winreg = self._winreg()
        try:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, self.run_key, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, self.value_name, 0, winreg.REG_SZ, command)
        except OSError as exc:
            raise WindowsIntegrationError(f"Não foi possível ativar a inicialização com o Windows: {exc}") from exc
        # O usuário pediu para ativar: remove a marca de "desativado" do Gerenciador de Tarefas.
        if self.disabled_by_windows():
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.approved_key, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, self.value_name)
            except OSError as exc:
                log.warning("Não foi possível limpar StartupApproved: %s", exc)
        log.info("Iniciar com o Windows ativado: %s", command)

    def disable(self) -> None:
        winreg = self._winreg()
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.run_key, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, self.value_name)
        except FileNotFoundError:
            return
        except OSError as exc:
            raise WindowsIntegrationError(f"Não foi possível desativar a inicialização: {exc}") from exc
        log.info("Iniciar com o Windows desativado")


def startup_command(minimized: bool = True) -> str:
    return command_line(launch_command(*(["--minimized"] if minimized else [])))


# ------------------------------------------------------- atalhos (.lnk)
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

_SHORTCUT_SCRIPT = (
    "$ErrorActionPreference='Stop';"
    "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:NX_LNK);"
    "$s.TargetPath=$env:NX_TARGET;$s.Arguments=$env:NX_ARGS;$s.WorkingDirectory=$env:NX_WD;"
    "if($env:NX_ICON){$s.IconLocation=$env:NX_ICON};$s.Description=$env:NX_DESC;$s.Save()"
)


def safe_file_name(title: str) -> str:
    name = _BAD_NAME.sub(" ", title).strip(" .")
    name = " ".join(name.split())[:80]
    return name or "Jogo"


def unique_path(folder: Path, name: str, suffix: str) -> Path:
    candidate = folder / f"{name}{suffix}"
    counter = 2
    while candidate.exists():
        candidate = folder / f"{name} ({counter}){suffix}"
        counter += 1
    return candidate


def create_shortcut(link: Path, target: str, arguments: str = "", working_dir: str = "",
                    icon: str = "", description: str = "") -> Path:
    """Cria um atalho .lnk pelo componente padrão do Windows (WScript.Shell).
    Os valores vão por variáveis de ambiente, nunca dentro do script."""
    if sys.platform != "win32":
        raise WindowsIntegrationError("Disponível apenas no Windows.")
    env = dict(os.environ, NX_LNK=str(link), NX_TARGET=target, NX_ARGS=arguments, NX_WD=working_dir,
               NX_ICON=icon, NX_DESC=description[:250])
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-Command", _SHORTCUT_SCRIPT],
            env=env, capture_output=True, text=True, timeout=30, creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise WindowsIntegrationError(f"Não foi possível criar o atalho: {exc}") from exc
    if result.returncode != 0 or not Path(link).is_file():
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        raise WindowsIntegrationError("Não foi possível criar o atalho." + (f" ({detail[-1]})" if detail else ""))
    log.info("Atalho criado: %s", link)
    return Path(link)


def desktop_folder() -> Path:
    from PySide6.QtCore import QStandardPaths

    location = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation)
    return Path(location) if location else Path.home() / "Desktop"


def create_game_shortcut(game_id: int, title: str, folder: Path, icon: str = "") -> Path:
    """Atalho que abre o jogo pelo Nexus Play (``--launch <id>``), contando o
    tempo de jogo. Se o Nexus Play já estiver aberto, a instância aberta joga."""
    command = launch_command("--launch", str(int(game_id)))
    link = unique_path(Path(folder), safe_file_name(title), ".lnk")
    working_dir = str(PROJECT_ROOT if not is_frozen() else Path(sys.executable).parent)
    return create_shortcut(link, command[0], command_line(command[1:]), working_dir, icon,
                           f"Jogar {title} pelo Nexus Play")


def parse_launch_args(argv: list[str]) -> tuple[int | None, bool]:
    """Retorna (id do jogo de ``--launch``, ``--minimized``)."""
    game_id = None
    minimized = "--minimized" in argv
    if "--launch" in argv:
        index = argv.index("--launch")
        if index + 1 < len(argv):
            try:
                game_id = int(argv[index + 1])
            except ValueError:
                game_id = None
    return game_id, minimized
