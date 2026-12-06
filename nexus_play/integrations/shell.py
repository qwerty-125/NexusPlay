"""Abertura de arquivos, links e programas pelo shell do Windows.

Usa ``ShellExecuteExW`` (via ctypes) para abrir atalhos ``.lnk``/``.url``,
arquivos pelo programa associado, endereços web, protocolos (``steam://``) e
programas que pedem elevação ("Executar como administrador"). Quando o
Windows informa o processo criado, o PID é devolvido para o rastreamento do
tempo de jogo.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

SEE_MASK_NOCLOSEPROCESS = 0x00000040
SEE_MASK_NOASYNC = 0x00000100
SEE_MASK_FLAG_NO_UI = 0x00000400
SW_SHOWNORMAL = 1

# Códigos de erro do Windows mais comuns, com mensagens para o usuário.
FRIENDLY_ERRORS = {
    2: "O arquivo não foi encontrado.",
    3: "A pasta não foi encontrada.",
    5: "Acesso negado pelo Windows.",
    8: "Memória insuficiente para abrir o programa.",
    32: "O arquivo está sendo usado por outro programa.",
    193: "O arquivo não é um programa válido para este Windows.",
    740: "Este programa precisa ser executado como administrador. "
         "Ative “Executar como administrador” nas opções do jogo.",
    1155: "Nenhum programa está associado a este tipo de arquivo ou link.",
    1223: "A operação foi cancelada.",
}


class ShellError(OSError):
    def __init__(self, winerror: int, message: str) -> None:
        super().__init__(message)
        self.winerror = winerror
        self.message = message

    def __str__(self) -> str:
        return self.message


def friendly_error(winerror: int | None, fallback: str = "") -> str:
    if winerror in FRIENDLY_ERRORS:
        return FRIENDLY_ERRORS[winerror]  # type: ignore[index]
    if winerror:
        return f"{fallback or 'O Windows não conseguiu abrir o jogo'} (erro {winerror})."
    return fallback or "O Windows não conseguiu abrir o jogo."


class _ShellExecuteInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("fMask", ctypes.c_ulong),
        ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR),
        ("lpFile", wintypes.LPCWSTR),
        ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR),
        ("nShow", ctypes.c_int),
        ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", wintypes.LPCWSTR),
        ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD),
        ("hIconOrMonitor", wintypes.HANDLE),
        ("hProcess", wintypes.HANDLE),
    ]


def shell_execute(target: str, parameters: str | None = None, directory: str | None = None,
                  verb: str | None = None) -> int | None:
    """Abre ``target`` pelo shell. Retorna o PID do processo criado, quando o
    Windows o informa (endereços web e protocolos normalmente não informam).

    Levanta ``ShellError`` com mensagem amigável em caso de falha.
    """
    if sys.platform != "win32":  # pragma: no cover - o app é exclusivo para Windows
        raise ShellError(0, "Disponível apenas no Windows.")

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(_ShellExecuteInfo)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    kernel32.GetProcessId.argtypes = [wintypes.HANDLE]
    kernel32.GetProcessId.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    info = _ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(_ShellExecuteInfo)
    info.fMask = SEE_MASK_NOCLOSEPROCESS | SEE_MASK_FLAG_NO_UI | SEE_MASK_NOASYNC
    info.lpVerb = verb
    info.lpFile = target
    info.lpParameters = parameters or None
    info.lpDirectory = directory or None
    info.nShow = SW_SHOWNORMAL
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        code = ctypes.get_last_error()
        raise ShellError(code, friendly_error(code))
    if not info.hProcess:
        return None
    try:
        pid = int(kernel32.GetProcessId(info.hProcess))
    finally:
        kernel32.CloseHandle(info.hProcess)
    return pid or None
