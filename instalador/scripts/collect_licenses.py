"""Copia as licenças dos componentes de terceiros empacotados no Nexus Play.

Os textos vêm do próprio ambiente de build (pacotes instalados e Python), para
corresponderem exatamente às versões distribuídas. Resultado em
``instalador/licenses/`` (instalado junto do programa, em ``licencas\\``).

Uso: python collect_licenses.py
"""

from __future__ import annotations

import importlib.metadata as md
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "licenses"


def _dist_file(dist: str, *names: str) -> str:
    files = md.distribution(dist).files or []
    for file in files:
        if file.name in names or any(file.name.lower().startswith(n.lower()) for n in names):
            path = Path(file.locate())
            if path.is_file():
                return path.read_text("utf-8", errors="replace")
    raise SystemExit(f"Licença de {dist} não encontrada ({', '.join(names)})")


def _site_file(*parts: str) -> str:
    for base in map(Path, sys.path):
        path = base.joinpath(*parts)
        if path.is_file():
            return path.read_text("utf-8", errors="replace")
    raise SystemExit(f"Arquivo não encontrado: {'/'.join(parts)}")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    texts = {
        "Python-PSF-LICENSE.txt": python_license.read_text("utf-8", errors="replace"),
        # pygame-ce (LGPL v2.1), usado só para ler controles via SDL2.
        "pygame-ce-LGPL-2.1.txt": _site_file("pygame", "docs", "generated", "LGPL.txt"),
        "psutil-BSD-3-Clause.txt": _dist_file("psutil", "LICENSE"),
        "PyYAML-MIT.txt": _dist_file("PyYAML", "LICENSE"),
        "websocket-client-Apache-2.0.txt": _dist_file("websocket-client", "LICENSE"),
        "PyInstaller-COPYING.txt": _dist_file("pyinstaller", "COPYING.txt"),
    }
    # Textos fixos (não mudam com as versões), guardados na própria pasta:
    # PySide6 e shiboken6 (Qt for Python) são usados sob a LGPL v3, que inclui a GPL v3.
    for name, header in (("LGPL-3.0.txt", "GNU LESSER GENERAL PUBLIC LICENSE"),
                         ("GPL-3.0.txt", "GNU GENERAL PUBLIC LICENSE")):
        text = (OUT / name).read_text("utf-8") if (OUT / name).is_file() else ""
        if header not in text or "Version 3, 29 June 2007" not in text:
            raise SystemExit(f"{OUT / name} está faltando ou não é o texto esperado.")
    for name, text in texts.items():
        (OUT / name).write_text(text.replace("\r\n", "\n"), "utf-8", newline="\r\n")
    versions = {name: md.version(name) for name in
                ("PySide6-Essentials", "shiboken6", "pygame-ce", "psutil", "PyYAML", "websocket-client",
                 "pyinstaller")}
    lines = [f"{name}=={version}" for name, version in versions.items()]
    lines.append(f"Python=={sys.version.split()[0]}")
    (OUT / "VERSOES.txt").write_text("\n".join(lines) + "\n", "utf-8", newline="\r\n")
    print(f"{len(texts)} licenças copiadas para {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
