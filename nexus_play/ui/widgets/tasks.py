"""Tarefa em segundo plano com progresso e cancelamento.

A função roda numa thread própria e recebe ``(cancel, progress)``; os sinais
chegam à interface pela thread principal. Exceções são entregues em
``finished`` como resultado, para a tela mostrar a mensagem.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable

from PySide6.QtCore import QObject, Signal

log = logging.getLogger("nexus.tasks")


class BackgroundTask(QObject):
    progress = Signal(int, str)
    finished = Signal(object)

    def __init__(self, fn: Callable[[threading.Event, Callable[[int, str], None]], Any],
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._fn = fn
        self.cancel_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.result: Any = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> "BackgroundTask":
        self._thread = threading.Thread(target=self._run, name="nexus-task", daemon=True)
        self._thread.start()
        return self

    def cancel(self) -> None:
        self.cancel_event.set()

    def wait(self, timeout: float = 30.0) -> bool:
        if self._thread is not None:
            self._thread.join(timeout)
        return not self.running

    def _run(self) -> None:
        try:
            result = self._fn(self.cancel_event, lambda n, text="": self.progress.emit(int(n), str(text)))
        except Exception as exc:  # noqa: BLE001 - a interface mostra a mensagem
            log.exception("Tarefa em segundo plano falhou")
            result = exc
        self.result = result
        try:
            self.finished.emit(result)
        except RuntimeError:  # a janela foi fechada antes do fim
            pass
