"""Início dos jogos, um tratamento por tipo de inicialização.

``start_game`` abre o jogo e devolve um ``LaunchHandle`` com o processo
criado (quando o Windows o informa), usado depois para medir o tempo de jogo.
Erros viram ``LaunchError`` com mensagem pronta para o usuário.
"""

from __future__ import annotations

import logging
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from nexus_play.core.models import Game, Platform
from nexus_play.integrations import flashpoint as fp
from nexus_play.integrations.shell import ShellError, friendly_error, shell_execute

log = logging.getLogger("nexus.launcher")

DIRECT_EXTENSIONS = {".exe", ".com"}
SCRIPT_EXTENSIONS = {".bat", ".cmd"}
SHELL_EXTENSIONS = {".lnk", ".url"}


class LaunchError(Exception):
    """Falha ao iniciar, com mensagem para o usuário."""

    def __init__(self, message: str, *, missing_file: bool = False) -> None:
        super().__init__(message)
        self.missing_file = missing_file


@dataclass
class LaunchHandle:
    pid: int | None = None
    popen: subprocess.Popen | None = None
    # Pastas cujos programas contam como o jogo aberto (ex.: players do Flashpoint).
    watch_dirs: tuple[str, ...] = ()
    appear_timeout: float | None = None   # quanto esperar o jogo aparecer (s)
    # Parte demorada da abertura, executada em segundo plano por quem iniciou
    # o jogo. Recebe uma função para relatar erro (mensagem pronta).
    background: "Callable[[Callable[[str], None]], None] | None" = None
    # Opções de linha de comando que identificam o processo do jogo (ex.: java
    # do Minecraft com ``--gameDir`` da instância).
    cmdline_match: "dict[str, str] | None" = None
    notice: str | None = None     # aviso mostrado ao usuário depois de abrir


def _require_file(game: Game) -> Path:
    path = Path(game.launch_target)
    if not path.is_absolute() or not path.is_file():
        raise LaunchError(
            f"O arquivo do jogo não foi encontrado:\n{game.launch_target}\n\n"
            "Ele pode ter sido movido, apagado ou estar num disco desconectado. "
            "Edite o jogo para corrigir o caminho.",
            missing_file=True,
        )
    return path


def _working_dir(game: Game, path: Path) -> str:
    if game.working_dir:
        wd = Path(game.working_dir)
        if not wd.is_dir():
            raise LaunchError(
                f"A pasta de trabalho configurada não existe:\n{game.working_dir}\n\n"
                "Edite o jogo e corrija ou apague a pasta de trabalho."
            )
        return str(wd)
    return str(path.parent)


def _shell(target: str, parameters: str | None = None, directory: str | None = None,
           verb: str | None = None) -> LaunchHandle:
    try:
        return LaunchHandle(pid=shell_execute(target, parameters, directory, verb))
    except ShellError as exc:
        if exc.winerror == 1223 and verb == "runas":
            raise LaunchError("A execução como administrador foi cancelada.") from exc
        raise LaunchError(exc.message) from exc


def _popen(command: str, cwd: str) -> LaunchHandle:
    try:
        proc = subprocess.Popen(  # noqa: S603 - comando montado a partir do cadastro do usuário
            command,
            cwd=cwd,
            # Console próprio para jogos de console; programas gráficos o ignoram.
            creationflags=subprocess.CREATE_NEW_CONSOLE,
            close_fds=True,
        )
    except OSError as exc:
        code = getattr(exc, "winerror", None)
        if code == 740:  # requer elevação
            raise LaunchError(friendly_error(740)) from exc
        raise LaunchError(friendly_error(code, f"Não foi possível iniciar o programa: {exc.strerror or exc}")) from exc
    return LaunchHandle(pid=proc.pid, popen=proc)


def _start_executable(game: Game) -> LaunchHandle:
    path = _require_file(game)
    suffix = path.suffix.lower()
    args = (game.launch_args or "").strip()
    cwd = _working_dir(game, path)
    if suffix in SHELL_EXTENSIONS:
        # Atalhos levam seus próprios argumentos e pasta; os do cadastro são extras.
        return _shell(str(path), args or None, game.working_dir or None,
                      "runas" if game.run_as_admin else None)
    if game.run_as_admin:
        return _shell(str(path), args or None, cwd, "runas")
    if suffix in SCRIPT_EXTENSIONS:
        comspec = os.environ.get("ComSpec", "cmd.exe")
        command = f'"{comspec}" /c "{subprocess.list2cmdline([str(path)])}{(" " + args) if args else ""}"'
        return _popen(command, cwd)
    if suffix in DIRECT_EXTENSIONS:
        command = subprocess.list2cmdline([str(path)]) + (f" {args}" if args else "")
        return _popen(command, cwd)
    return _shell(str(path), args or None, cwd)


def _start_file(game: Game) -> LaunchHandle:
    path = _require_file(game)
    return _shell(str(path), None, str(path.parent))


def protocol_registered(scheme: str) -> bool:
    """Verifica no registro se algum programa abre links ``scheme://``.
    (Sem isso, o Windows mostraria a janela "Procurar um app na Store".)"""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, scheme) as key:
            winreg.QueryValueEx(key, "URL Protocol")
        return True
    except OSError:
        return False


def _start_link(game: Game) -> LaunchHandle:
    target = game.launch_target.strip()
    if game.launch_type == "protocol":
        scheme = target.split(":", 1)[0]
        if not protocol_registered(scheme):
            raise LaunchError(
                f"Nenhum programa está registrado para abrir links “{scheme}://”.\n\n"
                "Verifique se a loja ou o programa correspondente está instalado."
            )
    return _shell(target)


# O Flashpoint Infinity pode baixar os dados do jogo antes de abri-lo.
FLASHPOINT_APPEAR_TIMEOUT = 300.0


def _start_flashpoint(game: Game, install: "fp.FlashpointInstall | None") -> LaunchHandle:
    """Abre pelo Flashpoint Launcher com a URL oficial ``flashpoint://run/<id>``.
    O Launcher baixa os dados, inicia os servidores e escolhe o player."""
    if game.source == CURATION_SOURCE:
        return _start_flashpoint_curation(game, install)
    game_id = game.launch_target.strip()
    if not fp.is_game_id(game_id):
        raise LaunchError("O identificador deste jogo no Flashpoint é inválido. Adicione-o de novo pelo Flashpoint.")
    if install is None:
        raise LaunchError(
            "O Flashpoint não foi encontrado neste computador.\n\n"
            "Instale o Flashpoint ou indique a pasta dele em Plataformas → Flashpoint.")
    launcher = install.launcher
    if not launcher.is_file():
        raise LaunchError(f"O Flashpoint Launcher não foi encontrado em:\n{launcher}", missing_file=True)
    _shell(str(launcher), subprocess.list2cmdline([fp.run_url(game_id)]), str(launcher.parent))
    # Não acompanhamos o processo do Launcher (ele continua aberto depois do
    # jogo): o tempo é medido pelos players que ele abre.
    return LaunchHandle(pid=None, watch_dirs=_player_dirs(install), appear_timeout=FLASHPOINT_APPEAR_TIMEOUT)


CURATION_SOURCE = "flashpoint_curation"


def _player_dirs(install: "fp.FlashpointInstall", extra: str | None = None) -> tuple[str, ...]:
    dirs = [install.players_dir, install.root / "Data" / "Ruffle"]
    if extra:
        dirs.append(Path(extra))
    return tuple(str(d) for d in dirs if d.is_dir())


def _start_flashpoint_curation(game: Game, install: "fp.FlashpointInstall | None") -> LaunchHandle:
    """Curation da aba Curar: o Launcher a executa como o botão “Executar”.
    Validações rápidas aqui; a conversa com o Launcher fica em segundo plano."""
    from nexus_play.integrations import flashpoint_curations as fc

    key = game.launch_target.strip()
    if install is None:
        raise LaunchError(
            "O Flashpoint não foi encontrado neste computador.\n\n"
            "Instale o Flashpoint ou indique a pasta dele em Plataformas → Flashpoint.")
    if not fc.is_curation_key(key):
        raise LaunchError("O identificador desta curation é inválido. Adicione-a de novo pelo Flashpoint.")
    curation = fc.get_curation(install, key)
    if curation is None:
        raise LaunchError(
            f"A curation “{game.title}” não está mais na aba Curar do Flashpoint "
            f"(pasta Curations\\Working\\{key}). Ela pode ter sido publicada, exportada ou removida.",
            missing_file=True)
    if curation.problems:
        raise LaunchError("Esta curation está incompleta e o Flashpoint não conseguiria abri-la:\n\n• "
                          + "\n• ".join(curation.problems))
    try:
        fc.read_protocol(install)
        fc.read_secret(install)
    except fp.FlashpointError as exc:
        raise LaunchError(str(exc)) from exc
    extra = None
    app_path = Path(curation.application_path)
    if app_path.is_absolute():
        extra = str(app_path.parent)

    def run(report_error: Callable[[str], None]) -> None:
        try:
            fc.launch_curation(install, key)
        except fp.FlashpointError as exc:
            report_error(str(exc))
        except Exception as exc:  # noqa: BLE001 - qualquer falha vira mensagem
            log.exception("Falha ao executar a curation %s", key)
            report_error(f"Não foi possível pedir ao Flashpoint para abrir a curation: {exc}")

    return LaunchHandle(pid=None, watch_dirs=_player_dirs(install, extra),
                        appear_timeout=FLASHPOINT_APPEAR_TIMEOUT, background=run)


def _start_emulator(game: Game, platforms: "Callable[[int], Platform | None] | None") -> LaunchHandle:
    """Abre o arquivo do jogo (ROM, SWF, HTML...) com o programa configurado
    na plataforma do jogo, montando o comando pelo modelo de argumentos."""
    from nexus_play.core.emulators import EmulatorError, build_command

    rom = _require_file(game)
    platform = platforms(game.platform_id) if (platforms and game.platform_id is not None) else None
    if platform is None:
        raise LaunchError("Este jogo não tem um emulador ou player definido.\n\n"
                          "Edite o jogo e escolha o emulador em “Como iniciar”.")
    try:
        command = build_command(platform, rom)
    except EmulatorError as exc:
        raise LaunchError(str(exc)) from exc
    log.info("Emulador: %s (pasta %s)", command.line, command.cwd)
    return _popen(command.line, command.cwd)


def start_game(game: Game, *,
               flashpoint: "Callable[[], fp.FlashpointInstall | None] | None" = None,
               platforms: "Callable[[int], Platform | None] | None" = None,
               minecraft: "Callable[[Game], LaunchHandle] | None" = None) -> LaunchHandle:
    """Abre o jogo. Levanta ``LaunchError`` se não for possível.
    ``flashpoint`` devolve a instalação do Flashpoint configurada;
    ``platforms`` busca a plataforma (emulador) pelo ID;
    ``minecraft`` abre instalações e instâncias do Minecraft (pela origem do jogo)."""
    from nexus_play.integrations.minecraft import SOURCES as MINECRAFT_SOURCES

    kind = game.launch_type
    if game.source in MINECRAFT_SOURCES:
        if minecraft is None:
            from nexus_play.core.minecraft import start_minecraft as minecraft
        handle = minecraft(game)
        log.info("Jogo iniciado: %s (%s, pid %s)", game.title, game.source, handle.pid)
        return handle
    if kind == "executable":
        handle = _start_executable(game)
    elif kind == "file":
        handle = _start_file(game)
    elif kind in ("url", "protocol"):
        handle = _start_link(game)
    elif kind == "flashpoint":
        handle = _start_flashpoint(game, flashpoint() if flashpoint else fp.detect())
    elif kind == "emulator":
        handle = _start_emulator(game, platforms)
    else:
        raise LaunchError(f"Tipo de inicialização desconhecido: {kind}")
    log.info("Jogo iniciado: %s (%s, pid %s)", game.title, kind, handle.pid)
    return handle
