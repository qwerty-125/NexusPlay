"""Configuração de logs para diagnóstico.

Arquivo ``logs\\nexus.log`` com rotação (5 arquivos de 2 MB). Mensagens do Qt
e exceções não tratadas também são registradas.
"""

from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOGGER_NAME = "nexus"
LOG_FILE_NAME = "nexus.log"
_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"


def setup_logging(log_dir: Path, *, debug: bool | None = None) -> logging.Logger:
    if debug is None:
        debug = os.environ.get("NEXUS_PLAY_DEBUG") == "1"
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.DEBUG if debug else logging.INFO)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    file_handler = RotatingFileHandler(
        log_dir / LOG_FILE_NAME, maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(logging.Formatter(_FORMAT))
    logger.addHandler(file_handler)

    if sys.stderr is not None and not getattr(sys, "frozen", False):
        console = logging.StreamHandler(sys.stderr)
        console.setFormatter(logging.Formatter(_FORMAT))
        logger.addHandler(console)

    logger.propagate = False
    return logger


def install_qt_message_handler() -> None:
    from PySide6.QtCore import QtMsgType, qInstallMessageHandler

    qt_logger = logging.getLogger(f"{LOGGER_NAME}.qt")
    levels = {
        QtMsgType.QtDebugMsg: logging.DEBUG,
        QtMsgType.QtInfoMsg: logging.INFO,
        QtMsgType.QtWarningMsg: logging.WARNING,
        QtMsgType.QtCriticalMsg: logging.ERROR,
        QtMsgType.QtFatalMsg: logging.CRITICAL,
    }

    def handler(mode, _context, message):  # noqa: ANN001 - assinatura do Qt
        qt_logger.log(levels.get(mode, logging.INFO), message)

    qInstallMessageHandler(handler)
