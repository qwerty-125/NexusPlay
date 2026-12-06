# -*- mode: python ; coding: utf-8 -*-
"""Build do Nexus Play com PyInstaller (uma pasta, sem console, sem UPX).

Chamado por instalador\\build_installer.ps1, que gera o resultado em
instalador\\build\\app\\Nexus Play\\Nexus Play.exe (a pasta que entra no instalador).
"""

import re
from pathlib import Path

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

ROOT = Path(SPECPATH).resolve().parents[1]   # pasta principal do projeto
VERSION = re.search(r'__version__\s*=\s*"([^"]+)"', (ROOT / "nexus_play" / "__init__.py").read_text("utf-8")).group(1)
numbers = tuple(int(n) for n in (VERSION.split(".") + ["0", "0", "0"])[:4])

version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers, mask=0x3F, flags=0x0, OS=0x40004, fileType=0x1,
                      subtype=0x0, date=(0, 0)),
    kids=[
        StringFileInfo([StringTable("041604B0", [
            StringStruct("CompanyName", "Nexus Play"),
            StringStruct("FileDescription", "Nexus Play — launcher de jogos"),
            StringStruct("FileVersion", VERSION),
            StringStruct("InternalName", "Nexus Play"),
            StringStruct("LegalCopyright", "Nexus Play"),
            StringStruct("OriginalFilename", "Nexus Play.exe"),
            StringStruct("ProductName", "Nexus Play"),
            StringStruct("ProductVersion", VERSION),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0416, 1200])]),
    ],
)

# Módulos que o Nexus Play não usa (deixam o pacote menor).
EXCLUDES = [
    "tkinter", "unittest", "pydoc", "pytest", "pytestqt", "PyInstaller",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtDBus", "PySide6.QtSql", "PySide6.QtTest",
    "PySide6.QtConcurrent", "PySide6.QtXml", "PySide6.QtPrintSupport", "PySide6.QtDesigner", "PySide6.QtHelp",
    "PySide6.QtUiTools", "PySide6.QtMultimedia", "PySide6.QtWebEngineCore",
    "numpy", "PIL",
]

a = Analysis(
    [str(Path(SPECPATH) / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[(str(ROOT / "nexus_play" / "data" / "migrations" / "*.sql"), "nexus_play/data/migrations")],
    hiddenimports=["yaml", "websocket", "psutil", "pygame"],
    hookspath=[],
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=0,
)

# Arquivos grandes do Qt que o app não usa: renderização OpenGL por software,
# traduções de outros idiomas e plug-ins de formatos/recursos não usados.
UNUSED = re.compile(
    r"(opengl32sw\.dll|Qt6Pdf|Qt6Qml|Qt6Quick|Qt6OpenGL|Qt6VirtualKeyboard|qpdf|qtvirtualkeyboard"
    r"|imageformats[\\/]q(tga|tiff|wbmp|icns|pdf)\.dll"
    r"|translations[\\/](?!qtbase_pt_BR|qt_pt_BR)[^\\/]+\.qm)",
    re.IGNORECASE,
)
a.binaries = [b for b in a.binaries if not UNUSED.search(b[0])]
a.datas = [d for d in a.datas if not UNUSED.search(d[0])]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Nexus Play",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "resources" / "nexus.ico"),
    version=version_info,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Nexus Play",
)
