"""Ícones das plataformas da seção Minecraft.

Desenhos próprios, inspirados nos símbolos oficiais (bloco de grama do
Minecraft, bigorna do CurseForge, anel do Modrinth), todos no mesmo
acabamento do Nexus Play: ladrilho escuro com cantos arredondados, brilho
suave na cor da marca e borda fina — para formarem um conjunto.
"""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from nexus_play.ui.theme import current_palette

BRAND_COLORS = {
    "minecraft": "#62B847",
    "bedrock": "#9AA3B5",
    "curseforge": "#F16436",
    "modrinth": "#1BD96A",
}


def _block(top: tuple[str, str], left: str, right: str, fringe: tuple[str, str] | None, specks: str) -> str:
    """Bloco isométrico (faces superior, esquerda e direita)."""
    parts = [
        '<defs><linearGradient id="top" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0" stop-color="{top[0]}"/><stop offset="1" stop-color="{top[1]}"/></linearGradient></defs>',
        f'<path d="M16 5.6 25.6 10.4 16 15.2 6.4 10.4z" fill="url(#top)"/>',
        f'<path d="M6.4 10.4 16 15.2V26.4L6.4 21.6z" fill="{left}"/>',
        f'<path d="M16 15.2 25.6 10.4V21.6L16 26.4z" fill="{right}"/>',
    ]
    if fringe:
        parts.append(f'<path d="M6.4 10.4 16 15.2V18L14 17V18.4L11.6 17.2V15.9L9 14.6V15.9L6.4 14.6z" fill="{fringe[0]}"/>')
        parts.append(f'<path d="M16 15.2 25.6 10.4V13.8L23.4 14.9V13.7L20.8 15V16.3L18.2 17.6V16.3L16 17.4z" '
                     f'fill="{fringe[1]}"/>')
    parts.append(
        f'<g fill="{specks}" opacity=".55"><rect x="9" y="18.2" width="1.6" height="1.6"/>'
        '<rect x="12.4" y="21.2" width="1.6" height="1.6"/><rect x="19.4" y="19.6" width="1.6" height="1.6"/>'
        '<rect x="22.2" y="16.6" width="1.6" height="1.6"/></g>')
    parts.append('<path d="M16 5.6 25.6 10.4 16 15.2 6.4 10.4z" fill="none" stroke="#FFFFFF" '
                 'stroke-opacity=".22" stroke-width=".6"/>')
    return "".join(parts)


_GLYPHS = {
    "minecraft": _block(("#8BE063", "#4E9F2E"), "#8D5B34", "#6A4326", ("#5FB13D", "#4B922D"), "#3E2715"),
    "bedrock": _block(("#C4CAD6", "#8E96A6"), "#6E7584", "#565C69", None, "#2D3139"),
    "curseforge": (
        '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0" stop-color="#FF9A5C"/><stop offset="1" stop-color="#EE4E24"/></linearGradient></defs>'
        '<path d="M8.4 10.2H26.4L25 13.5C22.6 14 21 15.3 20.6 17.1L22 19.5H23.6V22.8H10.4V19.5H12L13.4 17.1'
        'C12.6 15.6 10.8 14.6 8.6 14.3 7.6 13.4 7.8 11.6 8.4 10.2z" fill="url(#g)"/>'
        '<rect x="3.6" y="11" width="3.4" height="1.5" rx=".75" fill="#FF8A4C" opacity=".85"/>'
        '<rect x="4.8" y="13.6" width="2.6" height="1.5" rx=".75" fill="#FF8A4C" opacity=".6"/>'
        '<path d="M8.4 10.2H26.4" stroke="#FFFFFF" stroke-opacity=".35" stroke-width=".7"/>'
    ),
    "modrinth": (
        '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0" stop-color="#5BF59A"/><stop offset="1" stop-color="#12B85A"/></linearGradient></defs>'
        '<path d="M24.6 12.8A9.2 9.2 0 1 1 19.4 7.4" fill="none" stroke="url(#g)" stroke-width="2.4" '
        'stroke-linecap="round"/>'
        '<path d="M11.4 19.2A5 5 0 1 1 20.6 18.6" fill="none" stroke="url(#g)" stroke-width="2.2" '
        'stroke-linecap="round"/>'
        '<path d="M15.6 16.4 23.2 8.8" stroke="url(#g)" stroke-width="2.4" stroke-linecap="round"/>'
        '<circle cx="23.4" cy="8.6" r="1.7" fill="url(#g)"/>'
    ),
}

NAMES = frozenset(_GLYPHS)


def svg_markup(name: str) -> str:
    try:
        glyph = _GLYPHS[name]
    except KeyError as exc:
        raise KeyError(f"Ícone de plataforma desconhecido: {name}") from exc
    p = current_palette()
    brand = BRAND_COLORS[name]
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
        '<defs>'
        f'<linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{p.surface_hover}"/>'
        f'<stop offset="1" stop-color="{p.surface_alt}"/></linearGradient>'
        f'<radialGradient id="glow" cx=".5" cy=".28" r=".75"><stop offset="0" stop-color="{brand}" '
        f'stop-opacity=".30"/><stop offset="1" stop-color="{brand}" stop-opacity="0"/></radialGradient>'
        '</defs>'
        '<rect x="1" y="1" width="30" height="30" rx="8" fill="url(#bg)"/>'
        '<rect x="1" y="1" width="30" height="30" rx="8" fill="url(#glow)"/>'
        f'<rect x="1.5" y="1.5" width="29" height="29" rx="7.5" fill="none" stroke="{brand}" '
        'stroke-opacity=".45"/>'
        f'{glyph}</svg>'
    )


def _ratio() -> float:
    app = QGuiApplication.instance()
    screen = app.primaryScreen() if app else None
    return max(1.0, screen.devicePixelRatio()) if screen else 1.0


@lru_cache(maxsize=64)
def _pixmap(name: str, size: int, theme_key: str) -> QPixmap:
    ratio = _ratio()
    pm = QPixmap(round(size * ratio), round(size * ratio))
    pm.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(QByteArray(svg_markup(name).encode("utf-8")))
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, pm.width(), pm.height()))
    painter.end()
    pm.setDevicePixelRatio(ratio)
    return pm


def pixmap(name: str, size: int = 24) -> QPixmap:
    p = current_palette()
    return _pixmap(name, size, f"{p.surface_hover}{p.surface_alt}")


def icon(name: str, size: int = 24) -> QIcon:
    return QIcon(pixmap(name, size))
