"""Acompanhamento de um jogo em execução pela árvore de processos.

O tempo de jogo é medido enquanto qualquer processo do jogo estiver aberto:

* o processo iniciado pelo Nexus Play;
* seus descendentes, mesmo que o processo inicial já tenha fechado (comum
  em iniciadores que abrem o jogo e saem). No Windows o processo-filho
  guarda o PID do pai mesmo depois que o pai fecha, então os filhos são
  encontrados pelo ``ppid`` e pela hora de criação (o que evita confundir
  um PID reaproveitado com um processo antigo sem relação);
* opcionalmente, processos com o nome indicado em "Processo do jogo" (para
  jogos abertos por lojas ou iniciadores que não deixam rastro direto).

A classe é independente de Qt e recebe um "retrato" dos processos, para ser
testável e para que vários jogos compartilhem a mesma leitura.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import psutil

# Tolerância na comparação de horários de criação (arredondamentos do SO).
_CTIME_SLACK = 1.0


@dataclass(frozen=True)
class ProcInfo:
    pid: int
    ppid: int | None
    name: str
    create_time: float
    exe: str = ""        # caminho completo (só quando pedido em snapshot)
    cmdline: tuple[str, ...] = ()   # argumentos (só de CMDLINE_NAMES, quando pedido)


ProcessInfoMap = dict[int, ProcInfo]

# Caminho do executável por (pid, hora de criação): consultado uma única vez
# por processo, pois exige abrir cada processo.
_exe_cache: dict[tuple[int, float], str] = {}
# Programas cujos argumentos podem identificar o jogo (Minecraft Java: o
# mesmo java abre instâncias diferentes, distinguidas pela pasta do jogo).
CMDLINE_NAMES = frozenset({"java.exe", "javaw.exe"})
_cmdline_cache: dict[tuple[int, float], tuple[str, ...]] = {}


def _cmdline_of(proc: psutil.Process, key: tuple[int, float]) -> tuple[str, ...]:
    args = _cmdline_cache.get(key)
    if args is None:
        try:
            args = tuple(proc.cmdline() or ())
        except (psutil.Error, OSError):
            args = ()
        _cmdline_cache[key] = args
    return args


def _exe_of(proc: psutil.Process, key: tuple[int, float]) -> str:
    exe = _exe_cache.get(key)
    if exe is None:
        try:
            exe = proc.exe() or ""
        except (psutil.Error, OSError):
            exe = ""
        _exe_cache[key] = exe
    return exe


def snapshot(with_exe: bool = False, with_cmdline: bool = False) -> ProcessInfoMap:
    """Lista os processos atuais (uma única passada pelo sistema). Com
    ``with_cmdline``, lê também os argumentos dos programas de CMDLINE_NAMES."""
    procs: dict[int, ProcInfo] = {}
    for proc in psutil.process_iter(["pid", "ppid", "name", "create_time"]):
        info = proc.info
        pid = info.get("pid")
        if pid is None:
            continue
        ctime = float(info.get("create_time") or 0.0)
        name = info.get("name") or ""
        procs[pid] = ProcInfo(
            pid=pid,
            ppid=info.get("ppid"),
            name=name,
            create_time=ctime,
            exe=_exe_of(proc, (pid, ctime)) if with_exe else "",
            cmdline=_cmdline_of(proc, (pid, ctime)) if with_cmdline and name.casefold() in CMDLINE_NAMES else (),
        )
    for cache, used in ((_exe_cache, with_exe), (_cmdline_cache, with_cmdline)):
        if used:
            for key in [k for k in cache if k[0] not in procs or procs[k[0]].create_time != k[1]]:
                del cache[key]
    return procs


def _norm_arg(value: str) -> str:
    from nexus_play.integrations.minecraft import normalize_arg

    return normalize_arg(value)


def cmdline_has(args: tuple[str, ...], expected: dict[str, str]) -> bool:
    """True se, para cada opção esperada, o valor que vem depois dela nos
    argumentos for igual (ex.: ``--gameDir`` e a pasta da instância). Pastas são comparadas
    sem diferença de maiúsculas, barras ou barra final."""
    if not args or not expected:
        return False
    found: dict[str, str] = {}
    lowered = [a.casefold() for a in args]
    for i, arg in enumerate(lowered[:-1]):
        if arg in expected and arg not in found:
            found[arg] = _norm_arg(args[i + 1])
    return all(found.get(k) == v for k, v in expected.items())


def normalize_dir(path: str | None) -> str | None:
    """Pasta em minúsculas, com barra invertida no final (para comparar prefixos)."""
    if not path or not path.strip():
        return None
    cleaned = path.strip().strip('"').replace("/", "\\").rstrip("\\")
    return (cleaned + "\\").casefold() if cleaned else None


def normalize_process_name(name: str | None) -> str | None:
    """'Jogo' -> 'jogo.exe'; caminhos são reduzidos ao nome do arquivo."""
    if not name:
        return None
    cleaned = name.strip().strip('"').replace("/", "\\").split("\\")[-1].strip()
    if not cleaned:
        return None
    if "." not in cleaned:
        cleaned += ".exe"
    return cleaned


class ProcessWatcher:
    """Decide se um jogo continua aberto a cada leitura de processos."""

    def __init__(self, root_pid: int | None, monitor_name: str | None = None, *,
                 install_dir: str | None = None, watch_dirs: "tuple[str, ...] | list[str]" = (),
                 started_at: float | None = None, appear_timeout: float = 120.0,
                 popen=None, cmdline_match: "dict[str, str] | None" = None) -> None:
        self.started_at = started_at if started_at is not None else time.time()
        name = normalize_process_name(monitor_name)
        self.monitor_name = name.casefold() if name else None
        self.install_dir = normalize_dir(install_dir)
        self.watch_dirs = tuple(d for d in (normalize_dir(x) for x in (install_dir, *watch_dirs)) if d)
        self.appear_timeout = appear_timeout
        self.popen = popen
        # Opção -> valor esperado nos argumentos do processo do jogo (java).
        self.cmdline_match = {k.casefold(): _norm_arg(v) for k, v in (cmdline_match or {}).items()
                              if k and v and _norm_arg(v)}
        self.root_pid = root_pid
        self.known: dict[int, float] = {}   # pid -> hora de criação
        self.last_alive_at = self.started_at
        self.alive_pids: set[int] = set()
        self.monitor_seen = False
        self.finished = False
        self._root_registered = root_pid is None

    @property
    def trackable(self) -> bool:
        """Há como medir o tempo (processo inicial, nome ou pasta a procurar)."""
        return self.root_pid is not None or self.waits_for_target

    @property
    def waits_for_target(self) -> bool:
        return self.monitor_name is not None or bool(self.watch_dirs) or bool(self.cmdline_match)

    @property
    def needs_exe(self) -> bool:
        return bool(self.watch_dirs)

    @property
    def needs_cmdline(self) -> bool:
        return bool(self.cmdline_match)

    def _matches(self, info: ProcInfo) -> bool:
        if self.monitor_name and info.name.casefold() == self.monitor_name:
            return True
        if self.cmdline_match and info.cmdline and cmdline_has(info.cmdline, self.cmdline_match):
            return True
        if not info.exe or not self.watch_dirs:
            return False
        exe = info.exe.casefold()
        return any(exe.startswith(d) for d in self.watch_dirs)

    @property
    def exit_code(self) -> int | None:
        if self.popen is None:
            return None
        return self.popen.poll()

    @property
    def only_root_ran(self) -> bool:
        return set(self.known) <= {self.root_pid}

    def update(self, procs: dict[int, ProcInfo], now: float | None = None) -> bool:
        """Atualiza com um retrato dos processos. Retorna True enquanto o
        jogo estiver aberto (ou aguardando o processo monitorado aparecer)."""
        if self.finished:
            return False
        now = time.time() if now is None else now

        if not self._root_registered:
            info = procs.get(self.root_pid)  # type: ignore[arg-type]
            # Se o processo inicial já fechou antes da primeira leitura, ele
            # ainda é registrado para que seus filhos sejam encontrados.
            self.known[self.root_pid] = info.create_time if info is not None else self.started_at - 5.0  # type: ignore[index]
            self._root_registered = True

        # Descendentes: repete até não encontrar novos (netos, bisnetos...).
        changed = True
        while changed:
            changed = False
            for info in procs.values():
                if info.pid in self.known or info.ppid is None:
                    continue
                parent_ctime = self.known.get(info.ppid)
                if parent_ctime is not None and info.create_time + _CTIME_SLACK >= parent_ctime:
                    self.known[info.pid] = info.create_time
                    changed = True

        if self.waits_for_target:
            for info in procs.values():
                if info.pid not in self.known and self._matches(info):
                    self.known[info.pid] = info.create_time
                    self.monitor_seen = True
            if not self.monitor_seen:
                self.monitor_seen = any(
                    procs.get(pid) is not None and self._matches(procs[pid]) for pid in self.known
                )

        self.alive_pids = {
            pid for pid, ctime in self.known.items()
            if (info := procs.get(pid)) is not None and abs(info.create_time - ctime) <= _CTIME_SLACK
        }
        if self.popen is not None:
            self.popen.poll()  # recolhe o código de saída do processo inicial

        if self.alive_pids:
            self.last_alive_at = now
            return True
        # Nada aberto: espera o processo monitorado aparecer por algum tempo
        # (lojas e iniciadores podem levar alguns segundos para abrir o jogo).
        if self.waits_for_target and not self.monitor_seen and now - self.started_at < self.appear_timeout:
            return True
        self.finished = True
        return False

    def duration(self) -> int:
        """Segundos de jogo até a última vez em que um processo foi visto."""
        return max(0, int(round(self.last_alive_at - self.started_at)))
