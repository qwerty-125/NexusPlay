"""Leitura do recurso VERSIONINFO de executáveis do Windows.

Usado para sugerir nome e desenvolvedora ao adicionar um jogo. Só preenche
o que o próprio arquivo declara; nada é inventado.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes
from pathlib import Path

log = logging.getLogger("nexus.exe_info")

FIELDS = ("ProductName", "FileDescription", "CompanyName", "ProductVersion", "FileVersion", "LegalCopyright")

# Textos genéricos que não servem como nome de jogo.
_GENERIC = {"", "launcher", "game", "application", "unity", "unreal engine", "setup", "bootstrapper"}


def read_version_info(path: Path | str) -> dict[str, str]:
    if sys.platform != "win32":
        return {}
    path = str(path)
    try:
        version = ctypes.WinDLL("version", use_last_error=True)
        size = version.GetFileVersionInfoSizeW(path, None)
        if not size:
            return {}
        buffer = ctypes.create_string_buffer(size)
        if not version.GetFileVersionInfoW(path, 0, size, buffer):
            return {}
        pointer = ctypes.c_void_p()
        length = wintypes.UINT()
        translations: list[tuple[int, int]] = []
        if version.VerQueryValueW(buffer, "\\VarFileInfo\\Translation", ctypes.byref(pointer), ctypes.byref(length)):
            count = length.value // 4
            arr = ctypes.cast(pointer, ctypes.POINTER(wintypes.WORD * (count * 2))).contents
            translations = [(arr[i * 2], arr[i * 2 + 1]) for i in range(count)]
        # Fallbacks comuns: inglês EUA e neutro com Unicode.
        translations += [(0x0409, 0x04B0), (0x0409, 0x04E4), (0x0000, 0x04B0)]
        result: dict[str, str] = {}
        for lang, codepage in translations:
            for field in FIELDS:
                if field in result:
                    continue
                key = f"\\StringFileInfo\\{lang:04x}{codepage:04x}\\{field}"
                if version.VerQueryValueW(buffer, key, ctypes.byref(pointer), ctypes.byref(length)) and length.value:
                    value = ctypes.wstring_at(pointer, length.value).rstrip("\x00").strip()
                    if value:
                        result[field] = value
        return result
    except (OSError, AttributeError, ValueError) as exc:
        log.debug("VERSIONINFO indisponível para %s: %s", path, exc)
        return {}


def suggest_title(path: Path | str, info: dict[str, str] | None = None) -> str:
    """Sugestão de nome: ProductName/FileDescription ou nome da pasta/arquivo."""
    info = read_version_info(path) if info is None else info
    for field in ("ProductName", "FileDescription"):
        value = info.get(field, "").strip()
        if value and value.casefold() not in _GENERIC and len(value) <= 120:
            return value
    p = Path(path)
    stem = p.stem.replace("_", " ").replace("-", " ").strip()
    if stem.casefold() in _GENERIC and p.parent.name:
        return p.parent.name
    return stem or p.name


def suggest_developer(info: dict[str, str]) -> str:
    company = info.get("CompanyName", "").strip()
    return company if len(company) <= 120 else ""
