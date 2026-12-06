"""Gera resources/nexus.ico a partir da marca desenhada pelo próprio app
(nexus_play.ui.brand), com as resoluções que o Windows usa.

Uso: python scripts/make_icon.py [destino.ico]
"""

from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def build_ico(images: list[tuple[int, bytes]]) -> bytes:
    """Arquivo ICO com cada tamanho guardado como PNG (aceito desde o Windows Vista)."""
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for size, png in images:
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset)
        blobs += png
        offset += len(png)
    return header + entries + blobs


def main() -> int:
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QGuiApplication

    from nexus_play.ui.brand import mark_pixmap

    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "resources" / "nexus.ico"
    _app = QGuiApplication([])
    images = []
    for size in SIZES:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not mark_pixmap(size).toImage().save(buffer, "PNG"):
            raise SystemExit(f"Falha ao gerar o ícone {size}px")
        images.append((size, bytes(buffer.data())))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(build_ico(images))
    print(f"Ícone gerado: {target} ({len(SIZES)} tamanhos)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
