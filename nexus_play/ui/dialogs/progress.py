"""Executa uma tarefa demorada em segundo plano com uma janela de progresso,
sem congelar a interface."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QEventLoop, Qt
from PySide6.QtWidgets import QProgressDialog, QWidget

from nexus_play import APP_DISPLAY_NAME
from nexus_play.ui.widgets.tasks import BackgroundTask

ProgressFn = Callable[[int, int], None]


def run_with_progress(parent: QWidget | None, text: str, fn: Callable[[ProgressFn], Any]) -> Any:
    """Roda ``fn(progress)`` numa thread e espera com uma janela de progresso.
    Retorna o resultado; se ``fn`` levantar um erro, o erro é levantado aqui."""
    dialog = QProgressDialog(text, "", 0, 0, parent)
    dialog.setWindowTitle(APP_DISPLAY_NAME)
    dialog.setCancelButton(None)
    dialog.setWindowModality(Qt.WindowModality.WindowModal)
    dialog.setMinimumDuration(250)
    dialog.setAutoClose(False)
    dialog.setAutoReset(False)
    loop = QEventLoop()

    def work(_cancel, report):
        return fn(lambda done, total: report(int(done * 100 / max(1, total)), ""))

    def on_progress(value: int, _text: str) -> None:
        if dialog.maximum() == 0:
            dialog.setRange(0, 100)
        dialog.setValue(value)

    task = BackgroundTask(work, parent)
    task.progress.connect(on_progress)
    task.finished.connect(lambda _result: loop.quit())
    task.start()
    loop.exec()
    dialog.close()
    dialog.deleteLater()
    result = task.result
    task.deleteLater()
    if isinstance(result, BaseException):
        raise result
    return result
