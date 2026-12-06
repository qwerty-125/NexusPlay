"""Controles Xbox pelo XInput do Windows (ctypes), sem dependências.

Usado quando o pygame-ce não está disponível. Reconhece apenas controles
compatíveis com XInput (Xbox e similares), até 4 ao mesmo tempo.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
from ctypes import wintypes

from nexus_play.controllers.backends import Backend, BackendUnavailable
from nexus_play.controllers.inputs import Device, InputState
from nexus_play.controllers.rumble import RumbleResult

log = logging.getLogger("nexus.controllers")

ERROR_SUCCESS = 0
SLOTS = 4
INSTANCE_BASE = 9000   # ids próprios, distantes dos ids do SDL
RECHECK_EMPTY_SECONDS = 1.0   # consultar porta vazia é lento no XInput

_BITS = {
    0x0001: "dpup", 0x0002: "dpdown", 0x0004: "dpleft", 0x0008: "dpright", 0x0010: "start",
    0x0020: "back", 0x0040: "leftstick", 0x0080: "rightstick", 0x0100: "leftshoulder",
    0x0200: "rightshoulder", 0x0400: "guide", 0x1000: "a", 0x2000: "b", 0x4000: "x", 0x8000: "y",
}
_BATTERY_TYPE_WIRED = 0x01
_BATTERY_LEVELS = {0: "empty", 1: "low", 2: "medium", 3: "full"}


class XINPUT_GAMEPAD(ctypes.Structure):  # noqa: N801
    _fields_ = [("wButtons", wintypes.WORD), ("bLeftTrigger", ctypes.c_ubyte),
                ("bRightTrigger", ctypes.c_ubyte), ("sThumbLX", ctypes.c_short), ("sThumbLY", ctypes.c_short),
                ("sThumbRX", ctypes.c_short), ("sThumbRY", ctypes.c_short)]


class XINPUT_STATE(ctypes.Structure):  # noqa: N801
    _fields_ = [("dwPacketNumber", wintypes.DWORD), ("Gamepad", XINPUT_GAMEPAD)]


class XINPUT_VIBRATION(ctypes.Structure):  # noqa: N801
    _fields_ = [("wLeftMotorSpeed", wintypes.WORD), ("wRightMotorSpeed", wintypes.WORD)]


class XINPUT_BATTERY_INFORMATION(ctypes.Structure):  # noqa: N801
    _fields_ = [("BatteryType", ctypes.c_ubyte), ("BatteryLevel", ctypes.c_ubyte)]


def gamepad_to_state(pad: XINPUT_GAMEPAD) -> InputState:
    """Converte a leitura do XInput para o layout padrão (para baixo = +1)."""
    def stick(v: int) -> float:
        return max(-1.0, min(1.0, v / (32767.0 if v >= 0 else 32768.0)))

    buttons = {name for bit, name in _BITS.items() if pad.wButtons & bit}
    return InputState(buttons=buttons, axes={
        "leftx": stick(pad.sThumbLX), "lefty": -stick(pad.sThumbLY),
        "rightx": stick(pad.sThumbRX), "righty": -stick(pad.sThumbRY),
        "lefttrigger": pad.bLeftTrigger / 255.0, "righttrigger": pad.bRightTrigger / 255.0,
    })


class XInputBackend(Backend):
    name = "xinput"
    label = "XInput"

    def __init__(self) -> None:
        self._dll = None
        self._has_battery = False
        self._devices: dict[int, Device] = {}
        self._next_check = [0.0] * SLOTS
        self._timers: dict[int, threading.Timer] = {}
        self._active: set[int] = set()    # portas em que o Nexus Play iniciou vibração

    def open(self) -> None:
        if sys.platform != "win32":
            raise BackendUnavailable("XInput só existe no Windows.")
        for name in ("xinput1_4", "xinput1_3", "xinput9_1_0"):
            try:
                dll = ctypes.WinDLL(name)
            except OSError:
                continue
            dll.XInputGetState.argtypes = [wintypes.DWORD, ctypes.POINTER(XINPUT_STATE)]
            dll.XInputGetState.restype = wintypes.DWORD
            dll.XInputSetState.argtypes = [wintypes.DWORD, ctypes.POINTER(XINPUT_VIBRATION)]
            dll.XInputSetState.restype = wintypes.DWORD
            self._has_battery = hasattr(dll, "XInputGetBatteryInformation")
            if self._has_battery:
                dll.XInputGetBatteryInformation.argtypes = [
                    wintypes.DWORD, ctypes.c_ubyte, ctypes.POINTER(XINPUT_BATTERY_INFORMATION)]
                dll.XInputGetBatteryInformation.restype = wintypes.DWORD
            self._dll = dll
            log.info("Controles: usando %s", name)
            return
        raise BackendUnavailable("XInput não encontrado neste Windows.")

    def close(self) -> None:
        if self._dll is not None:
            for slot in list(self._active):
                self.stop_slot(slot)
        self._dll = None
        self._devices.clear()

    def _read(self, slot: int) -> XINPUT_STATE | None:
        state = XINPUT_STATE()
        if self._dll.XInputGetState(slot, ctypes.byref(state)) != ERROR_SUCCESS:
            return None
        return state

    def poll(self) -> list[tuple[str, object]]:
        if self._dll is None:
            return []
        events: list[tuple[str, object]] = []
        now = time.monotonic()
        for slot in range(SLOTS):
            instance_id = INSTANCE_BASE + slot
            connected = instance_id in self._devices
            if not connected and now < self._next_check[slot]:
                continue
            present = self._read(slot) is not None
            if present and not connected:
                device = Device(instance_id=instance_id, name=f"Controle Xbox (porta {slot + 1})", guid=f"xinput{slot}",
                                controller_type="xbox", mapped=True, backend=self.name,
                                rumble_note="O XInput não informa se o controle tem motores; o comando é aceito "
                                            "e você sente (ou não) a vibração.")
                device.battery = self._battery(slot)
                self._devices[instance_id] = device
                events.append(("added", device))
            elif not present:
                self._next_check[slot] = now + RECHECK_EMPTY_SECONDS
                if connected:
                    del self._devices[instance_id]
                    events.append(("removed", instance_id))
        return events

    def _battery(self, slot: int) -> str:
        if not self._has_battery:
            return "unknown"
        info = XINPUT_BATTERY_INFORMATION()
        if self._dll.XInputGetBatteryInformation(slot, 0, ctypes.byref(info)) != ERROR_SUCCESS:
            return "unknown"
        if info.BatteryType == _BATTERY_TYPE_WIRED:
            return "wired"
        return _BATTERY_LEVELS.get(info.BatteryLevel, "unknown")

    def devices(self) -> list[Device]:
        for instance_id, device in self._devices.items():
            device.battery = self._battery(instance_id - INSTANCE_BASE)
        return list(self._devices.values())

    def state(self, instance_id: int) -> InputState | None:
        if self._dll is None or instance_id not in self._devices:
            return None
        raw = self._read(instance_id - INSTANCE_BASE)
        return gamepad_to_state(raw.Gamepad) if raw is not None else None

    # ------------------------------------------------------------ vibração
    def present_slots(self) -> list[int]:
        """Portas (0 a 3) com um controle XInput ligado agora."""
        if self._dll is None:
            return []
        return [slot for slot in range(SLOTS) if self._read(slot) is not None]

    def send_rumble(self, slot: int, low: float, high: float, duration_ms: int) -> bool:
        """Envia a vibração à porta XInput. O motor grande é o esquerdo; o agudo, o direito.
        A vibração é desligada por um temporizador ao fim do tempo (e em ``close``)."""
        if self._dll is None or not 0 <= slot < SLOTS:
            return False
        vib = XINPUT_VIBRATION(int(max(0.0, min(1.0, low)) * 65535), int(max(0.0, min(1.0, high)) * 65535))
        if self._dll.XInputSetState(slot, ctypes.byref(vib)) != ERROR_SUCCESS:
            return False
        self._cancel_timer(slot)
        if low > 0 or high > 0:
            self._active.add(slot)
            timer = threading.Timer(max(0.05, duration_ms / 1000.0), self._stop_slot, args=(slot,))
            timer.daemon = True
            self._timers[slot] = timer
            timer.start()
        return True

    def _cancel_timer(self, slot: int) -> None:
        timer = self._timers.pop(slot, None)
        if timer is not None:
            timer.cancel()

    def _stop_slot(self, slot: int) -> None:
        dll = self._dll
        if dll is not None and slot in self._active:    # nunca mexe na vibração de outro programa
            self._active.discard(slot)
            dll.XInputSetState(slot, ctypes.byref(XINPUT_VIBRATION(0, 0)))

    def stop_slot(self, slot: int) -> None:
        self._cancel_timer(slot)
        self._stop_slot(slot)

    def rumble(self, instance_id: int, low: float, high: float, duration_ms: int) -> RumbleResult:
        if self._dll is None or instance_id not in self._devices:
            return RumbleResult(False, reason="O controle não está mais conectado.")
        if self.send_rumble(instance_id - INSTANCE_BASE, low, high, duration_ms):
            return RumbleResult(True, "XInput")
        return RumbleResult(False, "XInput", "O Windows recusou o comando de vibração (XInputSetState). "
                            "Verifique se o controle continua conectado e se outro programa não o está usando.",
                            "XInputSetState falhou")

    def stop_rumble(self, instance_id: int) -> RumbleResult:
        if self._dll is None or instance_id not in self._devices:
            return RumbleResult(True)
        self.stop_slot(instance_id - INSTANCE_BASE)
        return RumbleResult(True, "XInput")
