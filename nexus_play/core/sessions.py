"""Serviço de sessões: inicia jogos e mede o tempo de jogo.

* A sessão é gravada no banco **no início** e atualizada a cada minuto; se o
  Nexus Play fechar inesperadamente, ela é recuperada na próxima abertura
  (``recover_interrupted``) com o tempo até a última atualização.
* Os processos são lidos numa thread de fundo (a interface não trava); a
  gravação no banco acontece sempre na thread principal.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal

from nexus_play.core.launcher import LaunchError, start_game
from nexus_play.core.library import LibraryService
from nexus_play.core.models import Game
from nexus_play.core.process_watch import ProcessInfoMap, ProcessWatcher, snapshot
from nexus_play.core.settings import SettingsService
from nexus_play.data.database import Database, utc_now_iso
from nexus_play.data.repositories.sessions import (
    GameStats, LaunchErrorRecord, PlaySession, SessionRepository, Totals,
)

log = logging.getLogger("nexus.sessions")

HEARTBEAT_MS = 60_000
FAST_POLL_WINDOW = 15.0     # segundos iniciais de cada sessão
FAST_POLL_INTERVAL = 0.25


@dataclass
class ActiveSession:
    session_id: int
    game_id: int
    title: str
    watcher: ProcessWatcher


@dataclass
class LaunchResult:
    game: Game
    tracked: bool
    notice: str | None = None     # aviso para o usuário (ex.: integração do Minecraft)


class SessionService(QObject):
    session_started = Signal(int)            # id do jogo
    session_ended = Signal(int, int, str)    # id do jogo, segundos contados, motivo
    _polled = Signal(object)                 # ids das sessões encerradas (da thread de fundo)
    launch_failed = Signal(int, str)         # id do jogo, mensagem (falha depois de iniciar)
    _background_error = Signal(int, str)

    def __init__(self, db: Database, library: LibraryService, settings: SettingsService, *,
                 poll_interval: float = 2.0, heartbeat_ms: int = HEARTBEAT_MS,
                 snapshot_fn: Callable[..., ProcessInfoMap] = snapshot,
                 launch_fn: Callable[[Game], object] = start_game) -> None:
        super().__init__()
        self.repo = SessionRepository(db)
        self.library = library
        self.settings = settings
        self.poll_interval = poll_interval
        self._snapshot = snapshot_fn
        self._launch = launch_fn
        self._active: dict[int, ActiveSession] = {}   # por id da sessão
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._polled.connect(self._on_polled)
        self._background_error.connect(self._on_background_error)
        self._heartbeat = QTimer(self)
        self._heartbeat.setInterval(heartbeat_ms)
        self._heartbeat.timeout.connect(self.heartbeat)

    # ------------------------------------------------------------ consultas
    @property
    def min_session_seconds(self) -> int:
        return int(self.settings.get("playtime.min_session_seconds"))

    def running_game_ids(self) -> set[int]:
        with self._lock:
            return {s.game_id for s in self._active.values()}

    def running_titles(self) -> list[str]:
        with self._lock:
            return [s.title for s in self._active.values()]

    def is_running(self, game_id: int) -> bool:
        return game_id in self.running_game_ids()

    def elapsed(self, game_id: int) -> int:
        """Segundos desde o início da sessão em andamento (0 se não houver)."""
        with self._lock:
            for s in self._active.values():
                if s.game_id == game_id:
                    return max(0, int(time.time() - s.watcher.started_at))
        return 0

    def history(self, game_id: int, limit: int = 50) -> list[PlaySession]:
        return self.repo.list_for_game(game_id, limit)

    def stats(self, game_id: int) -> GameStats:
        return self.repo.stats_for_game(game_id)

    def errors(self, game_id: int, limit: int = 5) -> list[LaunchErrorRecord]:
        return self.repo.errors_for_game(game_id, limit)

    def totals(self) -> Totals:
        since = (datetime.now(timezone.utc) - timedelta(days=7)).replace(microsecond=0).isoformat()
        return self.repo.totals(since)

    # ------------------------------------------------------------- operações
    def recover_interrupted(self) -> list[PlaySession]:
        recovered = self.repo.recover_open(self.min_session_seconds)
        if recovered:
            log.warning("Sessões recuperadas após encerramento inesperado: %s",
                        ", ".join(f"{s.game_title} ({s.duration_seconds}s)" for s in recovered))
            self.library.games_changed.emit()
        return recovered

    def launch(self, game_id: int) -> LaunchResult:
        """Abre o jogo e começa a medir o tempo. Levanta ``LaunchError``."""
        game = self.library.get(game_id)
        if game is None:
            raise LaunchError("Este jogo não existe mais na biblioteca.")
        if self.is_running(game_id):
            raise LaunchError(f"“{game.title}” já está em execução.")
        started_at = time.time()
        try:
            handle = self._launch(game)
        except LaunchError as exc:
            self.repo.record_error(game_id, str(exc))
            if exc.missing_file:
                self.library.refresh_install_status(game_id)
            raise
        except Exception as exc:  # noqa: BLE001 - erro inesperado vira mensagem
            log.exception("Falha inesperada ao iniciar %s", game.title)
            self.repo.record_error(game_id, str(exc))
            raise LaunchError(f"Não foi possível iniciar o jogo: {exc}") from exc

        timeout = getattr(handle, "appear_timeout", None)
        watcher = ProcessWatcher(
            getattr(handle, "pid", None), game.monitor_process, install_dir=game.install_dir,
            watch_dirs=tuple(getattr(handle, "watch_dirs", ()) or ()),
            started_at=started_at, popen=getattr(handle, "popen", None),
            cmdline_match=getattr(handle, "cmdline_match", None),
            **({"appear_timeout": timeout} if timeout else {}),
        )
        notice = getattr(handle, "notice", None)
        if not watcher.trackable:
            self.repo.record_untracked_launch(game_id)
            self.library.games_changed.emit()
            self._run_background(game_id, handle)
            return LaunchResult(game, tracked=False, notice=notice)

        session_id = self.repo.start(game_id, utc_now_iso())
        with self._lock:
            self._active[session_id] = ActiveSession(session_id, game_id, game.title, watcher)
        self._ensure_thread()
        self._heartbeat.start()
        log.info("Sessão %s iniciada: %s", session_id, game.title)
        self.session_started.emit(game_id)
        self.library.games_changed.emit()
        self._run_background(game_id, handle)
        return LaunchResult(game, tracked=True, notice=notice)

    def _run_background(self, game_id: int, handle) -> None:
        job = getattr(handle, "background", None)
        if job is None:
            return

        def report(message: str) -> None:
            self._background_error.emit(game_id, message)   # chega na thread principal

        threading.Thread(target=job, args=(report,), name="nexus-launch", daemon=True).start()

    def _on_background_error(self, game_id: int, message: str) -> None:
        """A abertura falhou depois de começar: registra o erro e encerra a
        espera pelo jogo (sem contar tempo)."""
        log.warning("Falha ao abrir o jogo %s: %s", game_id, message)
        self.repo.record_error(game_id, message)
        with self._lock:
            for active in self._active.values():
                if active.game_id == game_id and not active.watcher.monitor_seen:
                    active.watcher.appear_timeout = 0
        self.launch_failed.emit(game_id, message)

    def heartbeat(self) -> None:
        """Grava o tempo parcial das sessões abertas (proteção contra travamentos)."""
        with self._lock:
            active = list(self._active.values())
        for s in active:
            try:
                self.repo.heartbeat(s.session_id, s.watcher.duration())
            except Exception:  # noqa: BLE001 - falha temporária não interrompe o jogo
                log.exception("Falha ao atualizar a sessão %s", s.session_id)

    def shutdown(self) -> None:
        """Encerra o acompanhamento (o app está fechando). Os jogos continuam
        abertos; o tempo é contado até agora."""
        self._stop_thread()
        self._heartbeat.stop()
        with self._lock:
            active = list(self._active.values())
            self._active.clear()
        for s in active:
            w = s.watcher
            duration = int(time.time() - w.started_at) if w.alive_pids else w.duration()
            counted = duration >= self.min_session_seconds
            self.repo.finish(s.session_id, duration, "app_closed" if counted else "too_short",
                             counted=counted)
            log.info("Sessão %s encerrada com o app: %s (%ss)", s.session_id, s.title, duration)

    # ------------------------------------------------------- thread de leitura
    def _ensure_thread(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="nexus-playtime", daemon=True)
        self._thread.start()

    def _stop_thread(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._thread = None

    def _next_wait(self) -> float:
        """Leituras mais frequentes nos primeiros segundos de cada sessão, para
        não perder jogos abertos por iniciadores que fecham logo em seguida."""
        with self._lock:
            starts = [s.watcher.started_at for s in self._active.values()]
        if starts and time.time() - max(starts) < FAST_POLL_WINDOW:
            return min(self.poll_interval, FAST_POLL_INTERVAL)
        return self.poll_interval

    def _run(self) -> None:
        while not self._stop.wait(self._next_wait()):
            with self._lock:
                active = list(self._active.values())
            if not active:
                continue
            try:
                options = {}
                if any(s.watcher.needs_exe for s in active):
                    options["with_exe"] = True
                if any(s.watcher.needs_cmdline for s in active):
                    options["with_cmdline"] = True
                procs = self._snapshot(**options)
            except Exception:  # noqa: BLE001 - tenta de novo na próxima volta
                log.exception("Falha ao ler processos")
                continue
            now = time.time()
            ended = [s.session_id for s in active if not s.watcher.update(procs, now)]
            if ended and not self._stop.is_set():
                self._polled.emit(ended)

    def _on_polled(self, ended_ids: list[int]) -> None:
        for session_id in ended_ids:
            with self._lock:
                s = self._active.pop(session_id, None)
            if s is not None:
                self._finish(s)
        with self._lock:
            idle = not self._active
        if idle:
            self._heartbeat.stop()

    def _finish(self, s: ActiveSession) -> None:
        w = s.watcher
        duration = w.duration()
        exit_code = w.exit_code
        minimum = self.min_session_seconds
        counted = duration >= minimum
        crashed = exit_code not in (None, 0) and w.only_root_ran
        reason = "crash" if crashed else ("normal" if counted else "too_short")
        try:
            self.repo.finish(s.session_id, duration, reason, exit_code=exit_code, counted=counted)
            if crashed:
                self.repo.record_error(
                    s.game_id, f"O jogo fechou com o código de erro {exit_code} após {duration} s."
                )
        except Exception:  # noqa: BLE001
            log.exception("Falha ao encerrar a sessão %s", s.session_id)
        log.info("Sessão %s encerrada: %s, %ss, %s (código %s)", s.session_id, s.title, duration, reason, exit_code)
        self.library.games_changed.emit()
        self.session_ended.emit(s.game_id, duration if counted else 0, reason)
