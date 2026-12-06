"""Confere a pasta do programa gerada pelo PyInstaller antes de criar o instalador.

- Privacidade: nenhum banco, log, backup ou arquivo de configuração pessoal, e
  nenhum caminho deste computador (pasta do usuário, pasta do projeto) gravado
  nos arquivos do pacote.
- Completude: os componentes que o app precisa para abrir em outro computador.
- Limpeza: nenhuma ferramenta de desenvolvimento (pytest, PyInstaller...).

Uso: python check_package.py <pasta do programa>
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

FORBIDDEN_NAMES = re.compile(
    r"(\.db|\.sqlite3?|\.db-wal|\.db-shm|\.log|\.bak|\.env|\.pem|\.key|\.pfx|nexus\.db.*|portable\.txt"
    r"|launcher_accounts.*\.json|launcher_msa_credentials.*|msa_credentials.*|minecraft_users.*)$",
    re.IGNORECASE,
)
FORBIDDEN_DIRS = {"dados", "backups", "logs", "pytest", "_pytest", "pytestqt", "PyInstaller", "pip",
                  "setuptools", "tests", ".venv"}
REQUIRED = (
    "Nexus Play.exe",
    "_internal/python312.dll",
    "_internal/sqlite3.dll",
    "_internal/PySide6/QtCore.pyd",
    "_internal/PySide6/QtGui.pyd",
    "_internal/PySide6/QtWidgets.pyd",
    "_internal/PySide6/QtSvg.pyd",
    "_internal/PySide6/QtNetwork.pyd",
    "_internal/PySide6/plugins/platforms/qwindows.dll",
    "_internal/PySide6/plugins/imageformats/qsvg.dll",
    "_internal/PySide6/plugins/imageformats/qjpeg.dll",
    "_internal/PySide6/plugins/imageformats/qwebp.dll",
    "_internal/PySide6/plugins/iconengines/qsvgicon.dll",
    "_internal/shiboken6",
    "_internal/pygame",
    "_internal/SDL2.dll",
    "_internal/psutil",
    "_internal/yaml",
    "_internal/nexus_play/data/migrations/0001_inicial.sql",
)


def personal_markers() -> list[bytes]:
    """Trechos que denunciariam este computador, em UTF-8 e UTF-16 (como o Windows grava)."""
    texts = {str(ROOT), ROOT.as_posix()}
    profile = os.environ.get("USERPROFILE") or str(Path.home())
    texts |= {profile, profile.replace("\\", "/")}
    user = os.environ.get("USERNAME", "")
    if len(user) >= 3:
        texts |= {f"\\Users\\{user}\\", f"/Users/{user}/"}
    markers = []
    for text in texts:
        markers += [text.encode("utf-8"), text.encode("utf-16-le")]
    return markers


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    app = Path(sys.argv[1]).resolve()
    problems: list[str] = []

    for rel in REQUIRED:
        if not (app / rel).exists():
            problems.append(f"componente faltando: {rel}")
    migrations_src = {p.name for p in (ROOT / "nexus_play" / "data" / "migrations").glob("*.sql")}
    migrations_pkg = {p.name for p in (app / "_internal" / "nexus_play" / "data" / "migrations").glob("*.sql")}
    if migrations_src != migrations_pkg:
        problems.append(f"migrações faltando no pacote: {sorted(migrations_src - migrations_pkg)}")

    markers = personal_markers()
    files = [p for p in app.rglob("*") if p.is_file()]
    for path in files:
        rel = path.relative_to(app)
        if FORBIDDEN_NAMES.search(path.name):
            problems.append(f"arquivo que não deve ser distribuído: {rel}")
        if any(part in FORBIDDEN_DIRS for part in rel.parts[:-1]):
            problems.append(f"pasta que não deve ser distribuída: {rel}")
        data = path.read_bytes()
        for marker in markers:
            if marker.lower() in data.lower():
                problems.append(f"caminho deste computador gravado em {rel}")
                break

    size = sum(p.stat().st_size for p in files)
    if problems:
        print("O pacote NÃO passou na verificação:")
        for problem in problems[:50]:
            print(f"  - {problem}")
        return 1
    print(f"OK: {len(files)} arquivos ({size / 1024 / 1024:.0f} MB), sem dados pessoais nem caminhos deste "
          "computador, sem ferramentas de desenvolvimento e com todos os componentes necessários")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
