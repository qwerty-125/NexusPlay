"""Garante uma única instância do aplicativo por usuário.

Uma segunda execução envia uma mensagem à primeira (para trazê-la à frente)
e encerra. A mesma via leva o pedido ``--launch <id>`` dos atalhos de jogos.
"""

from __future__ import annotations

import getpass
import hashlib
import logging

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

log = logging.getLogger("nexus.instance")

# Mutex nomeado mantido enquanto o app está aberto: o instalador e o
# desinstalador (AppMutex do Inno Setup) usam-no para pedir que o app seja fechado.
RUNNING_MUTEX = "NexusPlayRunning"


def hold_running_mutex(name: str = RUNNING_MUTEX):
    """Cria o mutex e devolve o handle (liberado pelo Windows ao encerrar o processo)."""
    import sys

    if sys.platform != "win32":
        return None
    try:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p)
        return kernel32.CreateMutexW(None, False, name) or None
    except Exception:  # noqa: BLE001 - nunca impede a abertura do app
        log.debug("Não foi possível criar o mutex de execução", exc_info=True)
        return None


def name_for_data(root) -> str:
    """Uma instância por pasta de dados: duas cópias usando o mesmo banco nunca
    abrem juntas; uma cópia portátil (outra pasta de dados) pode abrir à parte."""
    import os

    return server_name("|" + os.path.normcase(os.path.abspath(str(root))))


def server_name(suffix: str = "") -> str:
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001 - getuser pode falhar em ambientes restritos
        user = "default"
    digest = hashlib.sha1(f"{user}{suffix}".encode("utf-8")).hexdigest()[:10]
    return f"NexusPlay-{digest}"


class SingleInstance(QObject):
    message_received = Signal(str)

    def __init__(self, name: str | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.name = name or server_name()
        self._server: QLocalServer | None = None

    def notify_existing(self, message: str = "activate") -> bool:
        """Retorna True se outra instância respondeu."""
        socket = QLocalSocket()
        socket.connectToServer(self.name)
        if not socket.waitForConnected(400):
            return False
        socket.write((message + "\n").encode("utf-8"))
        socket.flush()
        socket.waitForBytesWritten(1000)
        # Aguarda a confirmação para não fechar antes da leitura do outro lado.
        if not socket.waitForReadyRead(2000):
            log.warning("Instância principal não confirmou a mensagem")
        socket.disconnectFromServer()
        return True

    def acquire(self, message: str = "activate") -> bool:
        """Torna-se a instância principal. False se já houver outra (que recebe
        ``message``: "activate" ou "launch:<id>")."""
        if self.notify_existing(message):
            return False
        QLocalServer.removeServer(self.name)  # limpa resto de execução que travou
        server = QLocalServer(self)
        if not server.listen(self.name):
            log.warning("Não foi possível registrar instância única: %s", server.errorString())
            return True
        server.newConnection.connect(self._on_connection)
        self._server = server
        return True

    def _on_connection(self) -> None:
        assert self._server is not None
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            buffer = bytearray()
            socket.readyRead.connect(lambda s=socket, b=buffer: self._read(s, b))
            socket.disconnected.connect(lambda s=socket, b=buffer: self._finish(s, b))
            # A mensagem pode ter chegado antes de os sinais serem conectados.
            self._read(socket, buffer)
            if socket.state() == QLocalSocket.LocalSocketState.UnconnectedState:
                self._finish(socket, buffer)

    def _read(self, socket: QLocalSocket, buffer: bytearray) -> None:
        buffer.extend(bytes(socket.readAll()))
        while b"\n" in buffer:
            line, _, rest = bytes(buffer).partition(b"\n")
            buffer[:] = rest
            text = line.decode("utf-8", errors="replace").strip()
            if text:
                socket.write(b"ok\n")
                socket.flush()
                self.message_received.emit(text)

    def _finish(self, socket: QLocalSocket, buffer: bytearray) -> None:
        self._read(socket, buffer)
        if buffer.strip():
            self.message_received.emit(buffer.decode("utf-8", errors="replace").strip())
            buffer.clear()
        socket.deleteLater()

    def release(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None
