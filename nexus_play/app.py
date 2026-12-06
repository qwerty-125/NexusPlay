"""Inicialização do Nexus Play."""

from __future__ import annotations

import logging
import sys
import traceback

from nexus_play import APP_DISPLAY_NAME, __version__
from nexus_play.logging_setup import install_qt_message_handler, setup_logging
from nexus_play.paths import AppPaths, default_root

log = logging.getLogger("nexus.app")


def _install_excepthook() -> None:
    from PySide6.QtWidgets import QApplication, QMessageBox

    showing = {"active": False}

    def hook(exc_type, exc, tb) -> None:
        log.critical("Erro não tratado:\n%s", "".join(traceback.format_exception(exc_type, exc, tb)))
        if showing["active"] or QApplication.instance() is None:
            return
        showing["active"] = True
        try:
            QMessageBox.critical(
                None,
                APP_DISPLAY_NAME,
                "Ocorreu um erro inesperado. A operação foi interrompida, mas seus dados estão seguros.\n\n"
                f"{exc_type.__name__}: {exc}\n\nOs detalhes foram registrados no arquivo de log.",
            )
        finally:
            showing["active"] = False

    sys.excepthook = hook


def _open_database(paths: AppPaths):
    """Abre e migra o banco, oferecendo recuperação se estiver danificado.

    Retorna o banco aberto ou None se o usuário optar por sair.
    """
    from PySide6.QtWidgets import QMessageBox

    from nexus_play.data.database import Database, DatabaseCorruptError, DatabaseError, MigrationError

    db = Database(paths.database, paths.backups)
    try:
        db.open()
        db.migrate()
        return db
    except MigrationError as exc:
        log.error("Migração falhou: %s", exc)
        QMessageBox.critical(None, APP_DISPLAY_NAME, f"{exc}\n\nNenhum dado foi alterado.")
        db.close()
        return None
    except DatabaseCorruptError as exc:
        log.error("Banco danificado: %s", exc)

    backups = [b for b in db.list_backups()]
    box = QMessageBox()
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(APP_DISPLAY_NAME)
    if backups:
        latest = backups[0]
        box.setText("O banco de dados da sua biblioteca está danificado.")
        box.setInformativeText(
            f"Deseja restaurar o backup mais recente ({latest.created_at:%d/%m/%Y %H:%M})?\n"
            "O arquivo danificado será guardado com outro nome, não apagado."
        )
        restore = box.addButton("Restaurar backup", QMessageBox.ButtonRole.AcceptRole)
    else:
        latest = None
        box.setText("O banco de dados da sua biblioteca está danificado e não há backups.")
        box.setInformativeText(
            "Você pode começar com um banco novo. O arquivo danificado será guardado com outro nome, "
            "não apagado, para tentativa de recuperação."
        )
        restore = box.addButton("Começar com banco novo", QMessageBox.ButtonRole.AcceptRole)
    quit_btn = box.addButton("Sair", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(quit_btn)
    box.exec()
    if box.clickedButton() is not restore:
        return None
    try:
        if latest is not None:
            db.restore(latest.path)
        else:
            db.quarantine_damaged()
            db.open()
            db.migrate()
    except DatabaseError as exc:
        QMessageBox.critical(None, APP_DISPLAY_NAME, f"A recuperação falhou: {exc}")
        return None
    return db


def _log_startup_time(context) -> None:
    """Tempo do início do processo até a janela pronta (primeira volta do laço de eventos)."""
    try:
        import time

        import psutil

        process = psutil.Process()
        elapsed = time.time() - process.create_time()
        log.info("Janela pronta em %.2f s (%d jogos, %d MB de memória)", elapsed, context.library.count(),
                 process.memory_info().rss // (1024 * 1024))
    except Exception:  # noqa: BLE001 - só diagnóstico
        log.debug("Não foi possível medir o tempo de abertura", exc_info=True)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    paths = AppPaths(default_root()).ensure()
    setup_logging(paths.logs)
    log.info("Iniciando %s %s (dados em %s)", APP_DISPLAY_NAME, __version__, paths.root)

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from nexus_play.single_instance import SingleInstance, hold_running_mutex, name_for_data
    from nexus_play.ui.brand import app_icon
    from nexus_play.ui.theme import apply_theme

    from nexus_play.integrations.windows import parse_launch_args

    launch_id, start_minimized = parse_launch_args(argv[1:])
    app = QApplication(argv)
    app.setApplicationName(APP_DISPLAY_NAME)
    app.setApplicationDisplayName(APP_DISPLAY_NAME)
    app.setOrganizationName("NexusPlay")
    app.setApplicationVersion(__version__)
    install_qt_message_handler()
    _install_excepthook()

    instance = SingleInstance(name_for_data(paths.root))
    if not instance.acquire(f"launch:{launch_id}" if launch_id is not None else "activate"):
        log.info("Outra instância já está aberta; pedido enviado a ela")
        return 0
    running_mutex = hold_running_mutex()  # noqa: F841 - mantido até o fim do processo

    apply_theme(app)
    app.setWindowIcon(app_icon())

    db = _open_database(paths)
    if db is None:
        return 1

    from nexus_play.core.context import AppContext
    from nexus_play.ui.main_window import MainWindow

    context = AppContext.create(paths, db)
    if context.settings.get("backup.auto_daily"):
        try:
            db.backup_if_due()
        except Exception:  # backup falho não pode impedir o uso do app
            log.exception("Backup automático falhou")

    try:
        recovered = context.sessions.recover_interrupted()
    except Exception:  # recuperação falha não pode impedir o uso do app
        log.exception("Falha ao recuperar sessões interrompidas")
        recovered = []

    window = MainWindow(context)
    # A janela pode ficar escondida na bandeja: o app só encerra quando ela é fechada de fato.
    app.setQuitOnLastWindowClosed(False)
    window.closed.connect(app.quit)
    instance.message_received.connect(window.handle_instance_message)
    if start_minimized and context.settings.get("startup.minimized"):
        if window.tray.visible:
            log.info("Iniciado na bandeja")
        else:
            window.showMinimized()
    else:
        window.show()
    window.run_startup_tasks()
    QTimer.singleShot(0, lambda: _log_startup_time(context))
    if launch_id is not None:
        QTimer.singleShot(600, lambda: window.play_game(launch_id))

    def start_controllers() -> None:
        try:
            context.controllers.start()
        except Exception:  # controles nunca podem impedir o uso do app
            log.exception("Falha ao iniciar os controles")

    # Depois da primeira pintura da janela: iniciar o SDL leva ~0,2 s.
    QTimer.singleShot(200, start_controllers)
    counted = [s for s in recovered if s.duration_seconds >= context.sessions.min_session_seconds]
    if counted:
        names = ", ".join(f"“{s.game_title}”" for s in counted[:3])
        window.toasts.show(
            f"O Nexus Play foi fechado inesperadamente durante {names}. "
            "O tempo de jogo foi recuperado até o último registro.",
            "warning", timeout_ms=8000,
        )
    exit_code = app.exec()

    try:
        window.tray.shutdown()
        context.controllers.stop()
        context.sessions.shutdown()
        context.flashpoint.close()
    except Exception:
        log.exception("Falha ao encerrar sessões de jogo")

    try:
        if context.settings.get("backup.on_exit") and db.has_changes():
            db.backup("saida")
    except Exception:
        log.exception("Backup ao sair falhou")
    db.close()
    instance.release()
    log.info("Encerrado (código %s)", exit_code)
    if window.restart_requested:
        from nexus_play.integrations.windows import relaunch

        log.info("Reiniciando o Nexus Play")
        relaunch()
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
