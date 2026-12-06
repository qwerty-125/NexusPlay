"""Integração com o Windows: abrir pastas e barra de título escura."""

from __future__ import annotations

import ctypes
import logging
import sys
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QWidget

log = logging.getLogger("nexus.desktop")


def open_path(path: Path) -> bool:
    """Abre uma pasta ou arquivo no Explorador. Retorna False se falhar."""
    path = Path(path)
    if not path.exists():
        log.warning("Caminho inexistente: %s", path)
        return False
    ok = QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
    if not ok:
        log.warning("Não foi possível abrir: %s", path)
    return ok


def open_url(url: str) -> bool:
    """Abre um endereço web no navegador padrão."""
    ok = QDesktopServices.openUrl(QUrl(url))
    if not ok:
        log.warning("Não foi possível abrir o endereço: %s", url)
    return ok


def style_title_bar(widget: QWidget, caption_color: str) -> None:
    """Barra de título escura e na cor do app (Windows 11, DWM)."""
    if sys.platform != "win32" or QGuiApplication.platformName() != "windows":
        return
    try:
        hwnd = int(widget.winId())
        dwm = ctypes.windll.dwmapi
        DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        DWMWA_CAPTION_COLOR = 35
        DWMWA_WINDOW_CORNER_PREFERENCE = 33
        true = ctypes.c_int(1)
        dwm.DwmSetWindowAttribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(true), ctypes.sizeof(true))
        c = QColor(caption_color)
        colorref = ctypes.c_uint(c.red() | (c.green() << 8) | (c.blue() << 16))
        dwm.DwmSetWindowAttribute(hwnd, DWMWA_CAPTION_COLOR, ctypes.byref(colorref), ctypes.sizeof(colorref))
        round_corners = ctypes.c_int(2)  # DWMWCP_ROUND
        dwm.DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(round_corners),
                                  ctypes.sizeof(round_corners))
    except (OSError, AttributeError) as exc:  # versões antigas do Windows
        log.debug("DWM indisponível: %s", exc)
