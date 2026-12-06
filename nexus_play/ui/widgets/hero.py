"""Faixa de destaque com imagem de fundo (página do jogo e Início)."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from nexus_play.data.assets import AssetStore
from nexus_play.ui.theme import current_palette, with_alpha
from nexus_play.ui.widgets.cover_art import _hue, paint_placeholder, rounded_clip


def load_pixmap(assets: AssetStore, rel: str | None, width: int = 0, height: int = 0) -> QPixmap | None:
    """Carrega uma imagem da biblioteca. Com largura/altura, usa a miniatura
    em cache (recortada para preencher); sem elas, o arquivo inteiro."""
    if not rel:
        return None
    try:
        if width and height:
            image = assets.load_thumbnail(rel, width, height)
        else:
            path = assets.absolute(rel)
            image = QImage(str(path)) if path is not None and path.is_file() else QImage()
    except Exception:  # noqa: BLE001 - imagem ilegível vira "sem imagem"
        return None
    return None if image.isNull() else QPixmap.fromImage(image)


class HeroBackdrop(QWidget):
    """Fundo com a arte do jogo esmaecida e degradês para leitura do texto."""

    def __init__(self, parent: QWidget | None = None, radius: int = 0) -> None:
        super().__init__(parent)
        self.radius = radius   # > 0: cartão com cantos arredondados (Início)
        self._image: QPixmap | None = None
        self._blurred = False
        self._seed = ""
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def set_image(self, pixmap: QPixmap | None, *, blur: bool = False, seed: str = "") -> None:
        if pixmap is not None and not pixmap.isNull() and blur:
            # Reduzir e ampliar com suavização produz um desfoque barato.
            pixmap = pixmap.scaledToWidth(48, Qt.TransformationMode.SmoothTransformation)
        self._image = pixmap if pixmap is not None and not pixmap.isNull() else None
        self._blurred = blur
        self._seed = seed
        self.update()

    def has_image(self) -> bool:
        return self._image is not None

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        if self.radius:
            painter.setClipPath(rounded_clip(rect.adjusted(0.5, 0.5, -0.5, -0.5), self.radius))
            painter.fillRect(rect, QColor(p.surface))
        else:
            painter.fillRect(rect, QColor(p.window))

        if self._image is not None:
            src = QRectF(self._image.rect())
            scale = max(rect.width() / src.width(), rect.height() / src.height())
            w, h = src.width() * scale, src.height() * scale
            target = QRectF(rect.center().x() - w / 2, rect.top() - (h - rect.height()) * 0.25, w, h)
            painter.setOpacity(0.5 if self._blurred else 0.62)
            painter.drawPixmap(target, self._image, src)
            painter.setOpacity(1.0)
        else:
            hue = _hue(self._seed or "?")
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            grad.setColorAt(0, QColor.fromHsl(hue, 110, 46, 120))
            grad.setColorAt(1, QColor.fromHsl((hue + 40) % 360, 100, 22, 60))
            painter.fillRect(rect, grad)

        side = QLinearGradient(rect.topLeft(), rect.topRight())
        side.setColorAt(0.0, with_alpha(p.window, 0.94))
        side.setColorAt(0.55, with_alpha(p.window, 0.55))
        side.setColorAt(1.0, with_alpha(p.window, 0.20))
        painter.fillRect(rect, side)
        bottom = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        bottom.setColorAt(0.0, with_alpha(p.window, 0.0))
        bottom.setColorAt(0.55, with_alpha(p.window, 0.10))
        bottom.setColorAt(1.0, with_alpha(p.window, 0.55) if self.radius else QColor(p.window))
        painter.fillRect(rect, bottom)
        if self.radius:
            painter.setClipping(False)
            painter.setPen(with_alpha("#FFFFFF", 0.07))
            painter.drawPath(rounded_clip(rect.adjusted(0.5, 0.5, -0.5, -0.5), self.radius))
        painter.end()


class CoverWidget(QWidget):
    """Capa 2:3 com cantos arredondados; sem imagem, usa a capa gerada."""

    def __init__(self, width: int = 200, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(width, int(width * 1.5))
        self._cover: QPixmap | None = None
        self._icon: QPixmap | None = None
        self.title = ""

    def set_cover(self, cover: QPixmap | None, icon: QPixmap | None, title: str) -> None:
        self._cover, self._icon, self.title = cover, icon, title
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        clip = rounded_clip(rect, 14)
        painter.save()
        painter.setClipPath(clip)
        if self._cover is not None:
            painter.drawPixmap(rect, self._cover, QRectF(self._cover.rect()))
        else:
            paint_placeholder(painter, rect, self.title, self._icon)
        painter.restore()
        painter.setPen(with_alpha("#FFFFFF", 0.10))
        painter.drawPath(clip)
        painter.end()
