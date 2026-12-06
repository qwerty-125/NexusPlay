"""Cache de miniaturas com carregamento em segundo plano.

A grade pede uma imagem; se ainda não estiver na memória, ela é carregada
(e gravada no cache em disco) numa thread de fundo, e o sinal ``loaded``
avisa quando a imagem fica pronta. A interface nunca espera por disco.
"""

from __future__ import annotations

from collections import OrderedDict

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtGui import QImage, QPixmap

from nexus_play.data.assets import AssetStore


class _Emitter(QObject):
    done = Signal(str, str, QImage)  # chave, caminho relativo, imagem


class _LoadJob(QRunnable):
    def __init__(self, assets: AssetStore, key: str, rel: str, width: int, height: int, emitter: _Emitter) -> None:
        super().__init__()
        self.assets, self.key, self.rel = assets, key, rel
        self.width, self.height, self.emitter = width, height, emitter

    def run(self) -> None:
        try:
            image = self.assets.load_thumbnail(self.rel, self.width, self.height)
        except Exception:  # noqa: BLE001 - imagem ruim não pode derrubar a thread
            image = QImage()
        self.emitter.done.emit(self.key, self.rel, image)


class CoverCache(QObject):
    loaded = Signal(str)  # caminho relativo que ficou disponível

    def __init__(self, assets: AssetStore, max_items: int = 500, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.assets = assets
        self.max_items = max_items
        self._cache: OrderedDict[str, QPixmap] = OrderedDict()
        self._pending: set[str] = set()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(3)
        self._emitter = _Emitter(self)
        self._emitter.done.connect(self._on_done)

    def get(self, rel: str | None, width: int, height: int) -> QPixmap | None:
        """Retorna a miniatura se pronta; senão agenda o carregamento e
        retorna None. Imagens inválidas retornam um QPixmap nulo."""
        if not rel:
            return None
        key = f"{rel}|{width}x{height}"
        pixmap = self._cache.get(key)
        if pixmap is not None:
            self._cache.move_to_end(key)
            return pixmap
        if key not in self._pending:
            self._pending.add(key)
            self._pool.start(_LoadJob(self.assets, key, rel, width, height, self._emitter))
        return None

    def _on_done(self, key: str, rel: str, image: QImage) -> None:
        self._pending.discard(key)
        self._cache[key] = QPixmap.fromImage(image) if not image.isNull() else QPixmap()
        while len(self._cache) > self.max_items:
            self._cache.popitem(last=False)
        self.loaded.emit(rel)

    def wait_idle(self, msecs: int = 5000) -> bool:
        """Aguarda os carregamentos pendentes (usado em testes)."""
        return self._pool.waitForDone(msecs)

    def set_limit(self, max_items: int) -> None:
        """Quantas miniaturas manter na memória (preferência de desempenho)."""
        self.max_items = max(20, int(max_items))
        while len(self._cache) > self.max_items:
            self._cache.popitem(last=False)

    def clear(self) -> None:
        self._cache.clear()
