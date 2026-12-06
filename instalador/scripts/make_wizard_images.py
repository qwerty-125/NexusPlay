"""Gera as imagens do assistente de instalação a partir da marca do app.

Usa o mesmo desenho do ícone (nexus_play.ui.brand) e as cores do tema escuro,
nos tamanhos que o Inno Setup escolhe conforme a escala da tela (100% a 250%).

Uso: python make_wizard_images.py <pasta de saída>
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"))

# Tamanhos recomendados pelo Inno Setup para o estilo "modern" (100%, 125%, ..., 250%).
LARGE = ((164, 314), (192, 386), (246, 459), (273, 556), (328, 604), (355, 700), (410, 797))
SMALL = ((55, 55), (64, 68), (83, 80), (92, 97), (110, 106), (119, 123), (138, 140))


def draw_large(width: int, height: int):
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QRadialGradient

    from nexus_play.ui.brand import paint_mark
    from nexus_play.ui.theme import DARK

    image = QImage(width, height, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

    background = QLinearGradient(0, 0, 0, height)
    background.setColorAt(0.0, QColor(DARK.surface_hover))
    background.setColorAt(1.0, QColor(DARK.window))
    painter.fillRect(0, 0, width, height, background)

    mark_size = width * 0.46
    center = QPointF(width / 2, height * 0.36)
    glow = QRadialGradient(center, width * 0.75)
    accent = QColor(DARK.accent)
    accent.setAlpha(80)
    glow.setColorAt(0.0, accent)
    accent.setAlpha(0)
    glow.setColorAt(1.0, accent)
    painter.fillRect(0, 0, width, height, glow)
    paint_mark(painter, QRectF(center.x() - mark_size / 2, center.y() - mark_size / 2, mark_size, mark_size))

    title = QFont("Segoe UI")
    title.setPixelSize(max(12, round(width * 0.118)))
    title.setWeight(QFont.Weight.Bold)
    title.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 108)
    painter.setFont(title)
    painter.setPen(QColor(DARK.text))
    top = center.y() + mark_size * 0.62
    painter.drawText(QRectF(0, top, width, width * 0.2), Qt.AlignmentFlag.AlignHCenter, "NEXUS PLAY")

    subtitle = QFont("Segoe UI")
    subtitle.setPixelSize(max(9, round(width * 0.066)))
    painter.setFont(subtitle)
    painter.setPen(QColor(DARK.text_muted))
    painter.drawText(QRectF(0, top + width * 0.17, width, width * 0.14), Qt.AlignmentFlag.AlignHCenter,
                     "Seus jogos em um só lugar")

    # Faixa fina no rodapé com o gradiente da marca.
    stripe = QLinearGradient(0, 0, width, 0)
    stripe.setColorAt(0.0, QColor(DARK.accent))
    stripe.setColorAt(1.0, QColor(DARK.accent_2))
    painter.fillRect(QRectF(0, height - max(2, height * 0.008), width, max(2, height * 0.008)), stripe)
    painter.end()
    return image


def draw_small(width: int, height: int):
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QImage, QPainter

    from nexus_play.ui.brand import paint_mark

    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    side = min(width, height) * 0.9
    paint_mark(painter, QRectF((width - side) / 2, (height - side) / 2, side, side))
    painter.end()
    return image


def main() -> int:
    from PySide6.QtGui import QGuiApplication, QImage

    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    _app = QGuiApplication([])
    for width, height in LARGE:
        target = out / f"wizard-{width}x{height}.bmp"
        if not draw_large(width, height).convertToFormat(QImage.Format.Format_RGB888).save(str(target), "BMP"):
            raise SystemExit(f"Falha ao gravar {target}")
    for width, height in SMALL:
        target = out / f"wizard-small-{width}x{height}.png"
        if not draw_small(width, height).save(str(target), "PNG"):
            raise SystemExit(f"Falha ao gravar {target}")
    print(f"Imagens do assistente geradas em {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
