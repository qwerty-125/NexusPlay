"""Conjunto de ícones próprio do Nexus Play.

Todos os ícones são traços desenhados numa grade 24×24, com espessura e
cantos uniformes, gerados como SVG e coloridos em tempo de execução.
"""

from __future__ import annotations

import hashlib
import tempfile
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

# Corpo de cada ícone. "currentColor" é substituído pela cor pedida.
_ICONS: dict[str, str] = {
    "home": '<path d="M3 10.5 12 3.5l9 7"/><path d="M5.5 9v10.5a1 1 0 0 0 1 1H10v-6h4v6h3.5a1 1 0 0 0 1-1V9"/>',
    "library": '<rect x="3" y="3" width="7.5" height="10" rx="1.6"/><rect x="13.5" y="3" width="7.5" height="5.5" rx="1.6"/>'
               '<rect x="13.5" y="11.5" width="7.5" height="9.5" rx="1.6"/><rect x="3" y="16" width="7.5" height="5" rx="1.6"/>',
    "gamepad": '<path d="M7.2 7h9.6a4.8 4.8 0 0 1 4.7 5.7l-.8 4.3a2.5 2.5 0 0 1-4.3 1.2L14.3 16H9.7l-2.1 2.2a2.5 2.5 0 0 1-4.3-1.2l-.8-4.3A4.8 4.8 0 0 1 7.2 7z"/>'
               '<path d="M8 10v3.6M6.2 11.8h3.6"/><circle cx="15.6" cy="10.6" r=".9" fill="currentColor" stroke="none"/>'
               '<circle cx="17.4" cy="12.8" r=".9" fill="currentColor" stroke="none"/>',
    "cube": '<path d="M12 2.8 20.5 7.4v9.2L12 21.2l-8.5-4.6V7.4z"/><path d="M3.5 7.4 12 12l8.5-4.6"/><path d="M12 12v9.2"/>',
    "layers": '<path d="M12 3.5 3 8l9 4.5L21 8z"/><path d="m3 12.2 9 4.5 9-4.5"/><path d="m3 16.4 9 4.5 9-4.5"/>',
    "chart": '<path d="M3.5 20.5h17"/><rect x="5" y="11" width="3.2" height="6.5" rx="1"/>'
             '<rect x="10.4" y="4.5" width="3.2" height="13" rx="1"/><rect x="15.8" y="13.5" width="3.2" height="4" rx="1"/>',
    "sliders": '<path d="M4 6.5h9.5M18.5 6.5H20M4 12h3.5M12.5 12H20M4 17.5h11.5M20 17.5h0"/>'
               '<circle cx="16" cy="6.5" r="2.3"/><circle cx="10" cy="12" r="2.3"/><circle cx="18" cy="17.5" r="2.3"/>',
    "search": '<circle cx="10.8" cy="10.8" r="6.8"/><path d="m20 20-4.4-4.4"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "pin": '<path d="M8.5 3.5h7"/><path d="M10 3.5v5.2l-3.2 4.1h10.4L14 8.7V3.5"/><path d="M12 12.8v7.7"/>',
    "play": '<path d="M7.5 5.2v13.6a1 1 0 0 0 1.5.9l10.8-6.8a1 1 0 0 0 0-1.7L9 4.3a1 1 0 0 0-1.5.9z" fill="currentColor"/>',
    "star": '<path d="m12 3.6 2.6 5.3 5.8.8-4.2 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.2-4.1 5.8-.8z"/>',
    "grid": '<rect x="4" y="4" width="6.5" height="6.5" rx="1.4"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.4"/>'
            '<rect x="4" y="13.5" width="6.5" height="6.5" rx="1.4"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.4"/>',
    "list": '<path d="M9 6.5h11M9 12h11M9 17.5h11"/><circle cx="4.8" cy="6.5" r=".9" fill="currentColor" stroke="none"/>'
            '<circle cx="4.8" cy="12" r=".9" fill="currentColor" stroke="none"/><circle cx="4.8" cy="17.5" r=".9" fill="currentColor" stroke="none"/>',
    "download": '<path d="M12 3.8v10.4M7.6 10l4.4 4.4 4.4-4.4"/><path d="M4 15.5v2.7a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2.7"/>',
    "store": '<path d="M4.2 9.2 5.6 4.5h12.8l1.4 4.7"/><path d="M4.2 9.2a2.6 2.6 0 0 0 5.2 0 2.6 2.6 0 0 0 5.2 0 2.6 2.6 0 0 0 5.2 0"/>'
             '<path d="M5.5 11.5v8h13v-8M10 19.5v-4.5h4v4.5"/>',
    "folder": '<path d="M3.5 7.2a2 2 0 0 1 2-2h3.8l2.1 2.2h7.1a2 2 0 0 1 2 2v8.4a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
    "close": '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    "check": '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    "alert": '<path d="M10.3 4.3 2.8 17.6a2 2 0 0 0 1.7 2.9h15a2 2 0 0 0 1.7-2.9L13.7 4.3a2 2 0 0 0-3.4 0z"/>'
             '<path d="M12 9.5v4.2"/><circle cx="12" cy="16.9" r=".5" fill="currentColor"/>',
    "info": '<circle cx="12" cy="12" r="8.8"/><path d="M12 11v5.5"/><circle cx="12" cy="7.9" r=".5" fill="currentColor"/>',
    "trash": '<path d="M4 7h16M9.5 7V4.8h5V7M6.2 7l.9 12.4a1 1 0 0 0 1 .9h7.8a1 1 0 0 0 1-.9L17.8 7"/>',
    "edit": '<path d="M4.5 19.5h3.8L19 8.8a2.1 2.1 0 0 0-3-3L5.3 16.5z"/><path d="m14.5 7.3 2.9 2.9"/>',
    "refresh": '<path d="M19.5 10.5A7.7 7.7 0 0 0 6 6.8L4.5 8.5"/><path d="M4.5 4v4.5H9"/>'
               '<path d="M4.5 13.5A7.7 7.7 0 0 0 18 17.2l1.5-1.7"/><path d="M19.5 20v-4.5H15"/>',
    "chevron-left": '<path d="m14.5 5.5-6.5 6.5 6.5 6.5"/>',
    "chevron-right": '<path d="m9.5 5.5 6.5 6.5-6.5 6.5"/>',
    "chevron-up": '<path d="m5.5 14.5 6.5-6.5 6.5 6.5"/>',
    "chevron-down": '<path d="m5.5 9.5 6.5 6.5 6.5-6.5"/>',
    "eye-off": '<path d="M3.5 3.5l17 17"/><path d="M10.6 5.6A9.6 9.6 0 0 1 12 5.5c5 0 8.4 4.3 9.3 6.5-.4 1-1.3 2.4-2.6 3.7"/>'
               '<path d="M6.6 6.7C4.6 8 3.3 10 2.7 12c.9 2.2 4.3 6.5 9.3 6.5 1.8 0 3.4-.6 4.7-1.4"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
    "eye": '<path d="M2.7 12c.9-2.2 4.3-6.5 9.3-6.5s8.4 4.3 9.3 6.5c-.9 2.2-4.3 6.5-9.3 6.5S3.6 14.2 2.7 12z"/><circle cx="12" cy="12" r="3"/>',
    "tag": '<path d="M3.5 11.6V4.5a1 1 0 0 1 1-1h7.1l8.9 8.9a1.5 1.5 0 0 1 0 2.1l-7 7a1.5 1.5 0 0 1-2.1 0z"/>'
           '<circle cx="8" cy="8" r="1.4"/>',
    "filter": '<path d="M4 5h16l-6.2 7.6V19l-3.6-1.8v-4.6z"/>',
    "database": '<ellipse cx="12" cy="5.8" rx="7.5" ry="2.6"/><path d="M4.5 5.8v12.4c0 1.4 3.4 2.6 7.5 2.6s7.5-1.2 7.5-2.6V5.8"/>'
                '<path d="M4.5 12c0 1.4 3.4 2.6 7.5 2.6s7.5-1.2 7.5-2.6"/>',
    "archive": '<rect x="3.5" y="4" width="17" height="4.8" rx="1.2"/><path d="M5.2 8.8v9.7a1.5 1.5 0 0 0 1.5 1.5h10.6a1.5 1.5 0 0 0 1.5-1.5V8.8M10 12.5h4"/>',
    "file-text": '<path d="M6.5 3.5h7.3l4.2 4.2v11.8a1 1 0 0 1-1 1h-10a1 1 0 0 1-1-1v-15a1 1 0 0 1 1-1z"/><path d="M13.5 3.5v4.4h4.4M9 12.5h6M9 16h6"/>',
    "shield": '<path d="M12 3.3 5 6v5.6c0 4.4 3 7.8 7 9.1 4-1.3 7-4.7 7-9.1V6z"/><path d="m9 12.2 2.1 2.1 4-4"/>',
    "clock": '<circle cx="12" cy="12" r="8.8"/><path d="M12 7.2V12l3.2 2"/>',
    "palette": '<path d="M12 3.5a8.5 8.5 0 1 0 0 17c1.2 0 1.8-.8 1.8-1.7 0-1.3-1-1.6-1-2.6 0-.9.7-1.5 1.6-1.5h2.2a3.9 3.9 0 0 0 3.9-3.9c0-4.2-3.8-7.3-8.5-7.3z"/>'
               '<circle cx="7.8" cy="11" r="1" fill="currentColor" stroke="none"/><circle cx="10.5" cy="7.4" r="1" fill="currentColor" stroke="none"/>'
               '<circle cx="15" cy="7.8" r="1" fill="currentColor" stroke="none"/>',
    "external": '<path d="M14 4h6v6M20 4l-8.5 8.5"/><path d="M18 14v4.5a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 4 18.5v-11A1.5 1.5 0 0 1 5.5 6H10"/>',
    "keyboard": '<rect x="2.8" y="6" width="18.4" height="12" rx="2"/><path d="M6.5 9.5h.01M9.5 9.5h.01M12.5 9.5h.01M15.5 9.5h.01M17.5 9.5h.01M7.5 14.5h9"/>',
    "sparkle": '<path d="M12 3.5c.6 4.2 2.3 6 6.5 6.5-4.2.6-5.9 2.3-6.5 6.5-.6-4.2-2.3-5.9-6.5-6.5 4.2-.5 5.9-2.3 6.5-6.5z"/>'
               '<path d="M18.5 16v4M16.5 18h4"/>',
    "bell": '<path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 2h-15z"/><path d="M10 20.5a2.2 2.2 0 0 0 4 0"/>',
    "power": '<path d="M12 3.5v8"/><path d="M7.2 6.4a7.5 7.5 0 1 0 9.6 0"/>',
    "zap": '<path d="M13.2 3 5 13.4h6.2L10.8 21 19 10.6h-6.2z"/>',
    "upload": '<path d="M12 15.2V4.8M7.6 9 12 4.6 16.4 9"/><path d="M4 15.5v2.7a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2.7"/>',
    "link": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/>'
            '<path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    "restore": '<path d="M4.5 12a7.5 7.5 0 1 0 2.2-5.3L4.5 9"/><path d="M4.5 4.5V9H9"/><path d="M12 8v4l2.8 1.8"/>',
}

ICON_NAMES = frozenset(_ICONS)


def svg_markup(name: str, color: str, stroke: float = 1.75) -> str:
    try:
        body = _ICONS[name]
    except KeyError as exc:
        raise KeyError(f"Ícone desconhecido: {name}") from exc
    body = body.replace("currentColor", color)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">'
        f"{body}</svg>"
    )


def _device_ratio() -> float:
    app = QGuiApplication.instance()
    screen = app.primaryScreen() if app else None
    return max(1.0, screen.devicePixelRatio()) if screen else 1.0


@lru_cache(maxsize=512)
def pixmap(name: str, color: str, size: int = 20, stroke: float = 1.75) -> QPixmap:
    ratio = _device_ratio()
    pm = QPixmap(round(size * ratio), round(size * ratio))
    pm.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(QByteArray(svg_markup(name, color, stroke).encode("utf-8")))
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, pm.width(), pm.height()))
    painter.end()
    pm.setDevicePixelRatio(ratio)
    return pm


def icon(name: str, color: str, size: int = 20, stroke: float = 1.75) -> QIcon:
    return QIcon(pixmap(name, color, size, stroke))


def qss_icon_path(name: str, color: str, stroke: float = 1.75) -> str:
    """Grava o SVG num cache local para uso em ``url()`` do QSS."""
    markup = svg_markup(name, color, stroke)
    digest = hashlib.sha1(markup.encode("utf-8")).hexdigest()[:12]
    folder = Path(tempfile.gettempdir()) / "NexusPlay-qss"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}-{digest}.svg"
    if not path.exists():
        path.write_text(markup, encoding="utf-8")
    return path.as_posix()
