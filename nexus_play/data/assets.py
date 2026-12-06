"""Imagens da biblioteca (capas, fundos, ícones) guardadas em disco.

O banco guarda só o caminho relativo (ex.: ``covers/12-a1b2c3d4.webp``).
As imagens escolhidas pelo usuário são copiadas e redimensionadas; o
arquivo original nunca é alterado. Miniaturas ficam em ``thumbs/`` e podem
ser apagadas a qualquer momento (são regeneradas).

``load_thumbnail`` usa apenas QImage e pode rodar em threads de fundo.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage, QImageReader

from nexus_play.paths import AppPaths

log = logging.getLogger("nexus.assets")

KINDS = {
    # tipo: (pasta, largura máx., altura máx.)
    "cover": ("covers", 800, 1200),
    "background": ("backgrounds", 1920, 1080),
    "icon": ("icons", 256, 256),
}
IMAGE_FILTER = "Imagens (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.ico *.tga *.tif *.tiff)"
MAX_SOURCE_BYTES = 60 * 1024 * 1024


class AssetError(Exception):
    pass


class AssetStore:
    def __init__(self, paths: AppPaths) -> None:
        self.paths = paths
        self.root = paths.assets

    def absolute(self, rel: str | None) -> Path | None:
        if not rel:
            return None
        path = (self.root / rel).resolve()
        if not path.is_relative_to(self.root.resolve()):
            return None
        return path

    def exists(self, rel: str | None) -> bool:
        path = self.absolute(rel)
        return bool(path and path.is_file())

    # ---------------------------------------------------------------- gravação
    def import_image(self, source: Path | str, kind: str, owner_id: int | None = None) -> str:
        source = Path(source)
        if kind not in KINDS:
            raise ValueError(kind)
        if not source.is_file():
            raise AssetError(f"Imagem não encontrada: {source}")
        if source.stat().st_size > MAX_SOURCE_BYTES:
            raise AssetError("A imagem é grande demais (limite de 60 MB).")
        reader = QImageReader(str(source))
        reader.setAutoTransform(True)
        image = reader.read()
        if image.isNull():
            raise AssetError(f"Não foi possível ler a imagem ({reader.errorString()}).")
        return self.save_image(image, kind, owner_id)

    def save_image(self, image: QImage, kind: str, owner_id: int | None = None) -> str:
        folder, max_w, max_h = KINDS[kind]
        if image.isNull():
            raise AssetError("Imagem vazia.")
        if image.width() > max_w or image.height() > max_h:
            image = image.scaled(max_w, max_h, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        target_dir = self.root / folder
        target_dir.mkdir(parents=True, exist_ok=True)
        prefix = f"{owner_id}-" if owner_id is not None else ""
        name = f"{prefix}{uuid.uuid4().hex[:10]}.webp"
        target = target_dir / name
        if not image.save(str(target), "WEBP", 88):
            # Alguns ambientes não têm o plugin WebP: usa PNG.
            target = target.with_suffix(".png")
            if not image.save(str(target), "PNG"):
                raise AssetError("Não foi possível gravar a imagem.")
        return f"{folder}/{target.name}"

    def delete(self, rel: str | None) -> None:
        path = self.absolute(rel)
        if path is None:
            return
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("Não foi possível remover %s: %s", path, exc)
        for thumb in self.paths.thumbs.glob(f"{self._key(rel)}_*"):
            thumb.unlink(missing_ok=True)

    # -------------------------------------------------------------- miniaturas
    @staticmethod
    def _key(rel: str | None) -> str:
        return hashlib.sha1((rel or "").encode("utf-8")).hexdigest()[:16]

    def load_thumbnail(self, rel: str, width: int, height: int) -> QImage:
        """Imagem recortada para preencher width×height (cache em disco)."""
        source = self.absolute(rel)
        if source is None or not source.is_file():
            return QImage()
        thumb = self.paths.thumbs / f"{self._key(rel)}_{width}x{height}.webp"
        if thumb.is_file() and thumb.stat().st_mtime >= source.stat().st_mtime:
            image = QImage(str(thumb))
            if not image.isNull():
                return image
        reader = QImageReader(str(source))
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid():
            scaled = size.scaled(QSize(width, height), Qt.AspectRatioMode.KeepAspectRatioByExpanding)
            if scaled.width() < size.width():
                reader.setScaledSize(scaled)  # decodifica já reduzida (mais rápido)
        image = reader.read()
        if image.isNull():
            return QImage()
        image = image.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                             Qt.TransformationMode.SmoothTransformation)
        x = max(0, (image.width() - width) // 2)
        y = max(0, (image.height() - height) // 2)
        image = image.copy(x, y, width, height)
        self.paths.thumbs.mkdir(parents=True, exist_ok=True)
        image.save(str(thumb), "WEBP", 85)
        return image

    def clear_thumbnails(self) -> int:
        count = 0
        for thumb in self.paths.thumbs.glob("*"):
            try:
                thumb.unlink()
                count += 1
            except OSError:
                pass
        return count

    def disk_usage(self) -> int:
        return sum(p.stat().st_size for p in self.root.rglob("*") if p.is_file())


def extract_file_icon(path: Path | str, size: int = 256) -> QImage:
    """Ícone de um arquivo do Windows (requer a thread da interface)."""
    from PySide6.QtCore import QFileInfo, QThread
    from PySide6.QtWidgets import QApplication, QFileIconProvider

    app = QApplication.instance()
    # Sem aplicação gráfica ou fora da thread da interface, o Qt falha ao
    # extrair ícones: o jogo simplesmente fica sem ícone.
    if not isinstance(app, QApplication) or QThread.currentThread() is not app.thread():
        return QImage()
    info = QFileInfo(str(path))
    if not info.exists():
        return QImage()
    icon = QFileIconProvider().icon(info)
    if icon.isNull():
        return QImage()
    sizes = icon.availableSizes()
    best = max(sizes, key=lambda s: s.width()) if sizes else QSize(size, size)
    best = QSize(min(best.width(), size), min(best.height(), size))
    pixmap = icon.pixmap(best)
    return pixmap.toImage() if not pixmap.isNull() else QImage()
