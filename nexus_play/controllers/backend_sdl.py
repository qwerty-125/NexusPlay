"""Controles pelo SDL2 (pygame-ce), sem abrir janela.

O SDL reconhece Xbox, DualShock 4, DualSense, Switch Pro e centenas de
controles genéricos com o layout padrão. O vídeo do SDL é iniciado com o
driver "dummy" (nenhuma janela é criada) porque a fila de eventos, que traz
conexões e desconexões, depende dele. As opções do SDL são passadas por
``SDL_SetHint`` e não por variáveis de ambiente, para não vazarem para os
jogos abertos pelo Nexus Play.

Vibração: o comando é enviado direto ao SDL2 pela mesma DLL que o pygame
usa (``ctypes``), porque o pygame só devolve verdadeiro/falso e esconde o
motivo da recusa. Assim o Nexus Play lê a capacidade que o driver informa e
o texto de erro do SDL, e explica a causa ao usuário.
"""

from __future__ import annotations

import ctypes
import logging
import os
from pathlib import Path

from nexus_play.controllers.backends import Backend, BackendUnavailable
from nexus_play.controllers.inputs import (
    AXES, BUTTONS, Device, InputState, classify, connection_from_path,
)
from nexus_play.controllers.rumble import RumbleResult, explain_unsupported, not_connected

log = logging.getLogger("nexus.controllers")

_HINTS = {
    "SDL_VIDEODRIVER": "dummy",
    # Continua recebendo os botões quando a janela do SDL (inexistente) não tem foco.
    "SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS": "1",
}
# Opcional (o usuário precisa ligar): relatórios estendidos dos controles PlayStation via Bluetooth.
# Sem eles o SDL2 não consegue vibrar esses controles; com eles, o controle fica em modo estendido
# até ser desligado e religado, o que pode atrapalhar outros programas que usam DirectInput.
_PS_EXTENDED_HINTS = {
    "SDL_JOYSTICK_HIDAPI_PS4_RUMBLE": "1",
    "SDL_JOYSTICK_HIDAPI_PS5_RUMBLE": "1",
}

_c = ctypes
# nome -> (tipo de retorno, tipos dos argumentos)
_PROTOTYPES = {
    "SDL_GetError": (_c.c_char_p, []),
    "SDL_ClearError": (None, []),
    "SDL_SetHint": (_c.c_int, [_c.c_char_p, _c.c_char_p]),
    "SDL_GetHint": (_c.c_char_p, [_c.c_char_p]),
    "SDL_NumJoysticks": (_c.c_int, []),
    "SDL_JoystickGetDeviceInstanceID": (_c.c_int32, [_c.c_int]),
    "SDL_JoystickPathForIndex": (_c.c_char_p, [_c.c_int]),
    "SDL_GameControllerFromInstanceID": (_c.c_void_p, [_c.c_int32]),
    "SDL_JoystickFromInstanceID": (_c.c_void_p, [_c.c_int32]),
    "SDL_GameControllerHasRumble": (_c.c_int, [_c.c_void_p]),
    "SDL_JoystickHasRumble": (_c.c_int, [_c.c_void_p]),
    "SDL_GameControllerRumble": (_c.c_int, [_c.c_void_p, _c.c_uint16, _c.c_uint16, _c.c_uint32]),
    "SDL_JoystickRumble": (_c.c_int, [_c.c_void_p, _c.c_uint16, _c.c_uint16, _c.c_uint32]),
}


class _Native:
    """Funções do SDL2 chamadas por ctypes (a mesma DLL já carregada pelo pygame)."""

    def __init__(self, pygame_module) -> None:
        dll = Path(pygame_module.__file__).with_name("SDL2.dll")
        self.lib = ctypes.CDLL(str(dll))
        self._fn: dict[str, object] = {}
        for name, (restype, argtypes) in _PROTOTYPES.items():
            try:
                fn = getattr(self.lib, name)
            except AttributeError:     # SDL antigo, sem essa função
                continue
            fn.restype = restype
            fn.argtypes = argtypes
            self._fn[name] = fn

    def has(self, name: str) -> bool:
        return name in self._fn

    def call(self, name: str, *args):
        fn = self._fn.get(name)
        return fn(*args) if fn is not None else None

    def set_hint(self, name: str, value: str) -> bool:
        return bool(self.call("SDL_SetHint", name.encode(), value.encode()))

    def get_hint(self, name: str) -> str | None:
        raw = self.call("SDL_GetHint", name.encode())
        return raw.decode("utf-8", "replace") if raw else None

    def error(self) -> str:
        raw = self.call("SDL_GetError")
        return raw.decode("utf-8", "replace") if raw else ""

    def clear_error(self) -> None:
        self.call("SDL_ClearError")

    def instance_path(self, instance_id: int) -> str:
        """Caminho do dispositivo no Windows (vazio se o SDL não informa)."""
        count = self.call("SDL_NumJoysticks")
        if not count or not self.has("SDL_JoystickPathForIndex"):
            return ""
        for index in range(count):
            if self.call("SDL_JoystickGetDeviceInstanceID", index) == instance_id:
                raw = self.call("SDL_JoystickPathForIndex", index)
                return raw.decode("utf-8", "replace") if raw else ""
        return ""


def hints_for(ps_bluetooth_extended: bool = False) -> dict[str, str]:
    """Opções do SDL usadas ao abrir (o modo estendido só entra se o usuário o ligou)."""
    hints = dict(_HINTS)
    if ps_bluetooth_extended:
        hints.update(_PS_EXTENDED_HINTS)
    return hints


def _apply_hints(native: _Native | None, hints: dict[str, str]) -> list[str]:
    """Aplica as opções pelo SDL2. Retorna as variáveis de ambiente usadas como
    alternativa (a remover depois da inicialização)."""
    if native is not None:
        for key, value in hints.items():
            native.set_hint(key, value)
        return []
    added = [k for k in hints if k not in os.environ]
    for key in added:
        os.environ[key] = hints[key]
    return added


def _u16(level: float) -> int:
    return int(round(max(0.0, min(1.0, float(level))) * 65535))


class SdlBackend(Backend):
    name = "sdl"
    label = "SDL2"

    def __init__(self, ps_bluetooth_extended: bool = False) -> None:
        self.ps_extended = bool(ps_bluetooth_extended)
        self._pg = None
        self._ctl = None
        self._native: _Native | None = None
        self._joysticks: dict[int, object] = {}
        self._controllers: dict[int, object] = {}
        self._devices: dict[int, Device] = {}
        self._button_ids: dict[str, int] = {}
        self._axis_ids: dict[str, int] = {}
        self._xi = None
        self._xi_failed = False
        self._xi_tried = False
        self._xi_slots: dict[int, int] = {}      # instance_id -> porta XInput que vibramos

    def open(self) -> None:
        hide = "PYGAME_HIDE_SUPPORT_PROMPT" not in os.environ
        if hide:
            os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
        try:
            import pygame
            from pygame._sdl2 import controller
        except Exception as exc:  # pygame ausente ou DLL quebrada
            raise BackendUnavailable(f"pygame-ce indisponível: {exc}") from exc
        finally:
            if hide:
                os.environ.pop("PYGAME_HIDE_SUPPORT_PROMPT", None)
        try:
            self._native = _Native(pygame)
        except OSError as exc:
            log.warning("SDL2.dll não pôde ser carregada por ctypes (%s); vibração limitada", exc)
            self._native = None
        env_added = _apply_hints(self._native, hints_for(self.ps_extended))
        try:
            pygame.display.init()
            pygame.joystick.init()
            controller.init()
        except Exception as exc:
            raise BackendUnavailable(f"Não foi possível iniciar o SDL: {exc}") from exc
        finally:
            for key in env_added:
                os.environ.pop(key, None)
        self._pg, self._ctl = pygame, controller
        self._button_ids = {
            name: getattr(pygame, f"CONTROLLER_BUTTON_{const}") for name, const in (
                ("a", "A"), ("b", "B"), ("x", "X"), ("y", "Y"), ("back", "BACK"), ("guide", "GUIDE"),
                ("start", "START"), ("leftstick", "LEFTSTICK"), ("rightstick", "RIGHTSTICK"),
                ("leftshoulder", "LEFTSHOULDER"), ("rightshoulder", "RIGHTSHOULDER"), ("dpup", "DPAD_UP"),
                ("dpdown", "DPAD_DOWN"), ("dpleft", "DPAD_LEFT"), ("dpright", "DPAD_RIGHT"))
        }
        assert set(self._button_ids) == set(BUTTONS)
        self._axis_ids = {
            "leftx": pygame.CONTROLLER_AXIS_LEFTX, "lefty": pygame.CONTROLLER_AXIS_LEFTY,
            "rightx": pygame.CONTROLLER_AXIS_RIGHTX, "righty": pygame.CONTROLLER_AXIS_RIGHTY,
            "lefttrigger": pygame.CONTROLLER_AXIS_TRIGGERLEFT, "righttrigger": pygame.CONTROLLER_AXIS_TRIGGERRIGHT,
        }
        assert set(self._axis_ids) == set(AXES)
        log.info("Controles: SDL %s iniciado%s", ".".join(map(str, pygame.get_sdl_version())),
                 " (modo estendido PlayStation/Bluetooth ligado)" if self.ps_extended else "")

    def close(self) -> None:
        if self._pg is None:
            return
        for instance_id in list(self._devices):
            self.stop_rumble(instance_id)
        if self._xi is not None:
            try:
                self._xi.close()
            except Exception:
                log.debug("Falha ao fechar o XInput", exc_info=True)
            self._xi = None
        for c in self._controllers.values():
            try:
                c.quit()
            except Exception:
                pass
        for j in self._joysticks.values():
            try:
                j.quit()
            except Exception:
                pass
        self._controllers.clear()
        self._joysticks.clear()
        self._devices.clear()
        self._xi_slots.clear()
        try:
            self._ctl.quit()
            self._pg.joystick.quit()
            self._pg.display.quit()
        except Exception:
            log.exception("Falha ao encerrar o SDL")
        self._pg = None
        self._native = None

    # --------------------------------------------------------------- eventos
    def poll(self) -> list[tuple[str, object]]:
        pg = self._pg
        if pg is None:
            return []
        events: list[tuple[str, object]] = []
        try:
            queue = pg.event.get()
        except Exception:
            log.exception("Falha ao ler eventos do SDL")
            return []
        for ev in queue:
            if ev.type == pg.JOYDEVICEADDED:
                device = self._add(ev.device_index)
                if device is not None:
                    events.append(("added", device))
            elif ev.type == pg.JOYDEVICEREMOVED:
                if self._remove(ev.instance_id):
                    events.append(("removed", ev.instance_id))
        return events

    def _add(self, index: int) -> Device | None:
        pg, ctl = self._pg, self._ctl
        try:
            if ctl.is_controller(index):
                pad = ctl.Controller(index)
                joy = pad.as_joystick()
            else:
                pad = None
                joy = pg.joystick.Joystick(index)
                joy.init()
            instance_id = joy.get_instance_id()
        except Exception as exc:
            log.warning("Controle %s não pôde ser aberto: %s", index, exc)
            return None
        if instance_id in self._devices:
            return None
        path = self._native.instance_path(instance_id) if self._native is not None else ""
        if path and any(d.path == path for d in self._devices.values()):
            # O mesmo aparelho físico apareceu duas vezes (dois drivers): mantém só um.
            log.info("Controle duplicado ignorado: %s", path)
            for obj in (pad, joy):
                if obj is not None:
                    try:
                        obj.quit()
                    except Exception:
                        pass
            return None
        name = (pad.name if pad is not None else joy.get_name()) or "Controle"
        guid = joy.get_guid()
        device = Device(
            instance_id=instance_id, name=name, guid=guid, controller_type=classify(name, guid),
            mapped=pad is not None, battery=self._battery(joy), backend=self.name,
            connection=connection_from_path(path), path=path,
            raw_buttons=joy.get_numbuttons(), raw_axes=joy.get_numaxes(), raw_hats=joy.get_numhats())
        self._joysticks[instance_id] = joy
        if pad is not None:
            self._controllers[instance_id] = pad
        self._devices[instance_id] = device
        self._refresh_rumble(device)
        log.info("Controle conectado: %s (%s, %s, vibração: %s)", name, device.controller_type,
                 device.connection or "conexão desconhecida", device.rumble_state)
        return device

    def _remove(self, instance_id: int) -> bool:
        self._xi_slots.pop(instance_id, None)
        device = self._devices.pop(instance_id, None)
        pad = self._controllers.pop(instance_id, None)
        joy = self._joysticks.pop(instance_id, None)
        for obj in (pad, joy):
            if obj is not None:
                try:
                    obj.quit()
                except Exception:
                    pass
        if device is not None:
            log.info("Controle desconectado: %s", device.name)
        return device is not None

    @staticmethod
    def _battery(joy) -> str:
        try:
            return str(joy.get_power_level() or "unknown")
        except Exception:
            return "unknown"

    # ---------------------------------------------------------------- leitura
    def devices(self) -> list[Device]:
        for instance_id, device in self._devices.items():
            joy = self._joysticks.get(instance_id)
            if joy is not None:
                device.battery = self._battery(joy)
            self._refresh_rumble(device)
        return list(self._devices.values())

    def state(self, instance_id: int) -> InputState | None:
        pad = self._controllers.get(instance_id)
        joy = self._joysticks.get(instance_id)
        if joy is None:
            return None
        try:
            if pad is not None:
                buttons = {n for n, i in self._button_ids.items() if pad.get_button(i)}
                axes = {}
                for n, i in self._axis_ids.items():
                    v = pad.get_axis(i)
                    axes[n] = max(-1.0, min(1.0, v / (32767.0 if v >= 0 else 32768.0)))
                return InputState(buttons=buttons, axes=axes)
            return InputState(
                raw_buttons=[bool(joy.get_button(i)) for i in range(joy.get_numbuttons())],
                raw_axes=[max(-1.0, min(1.0, joy.get_axis(i))) for i in range(joy.get_numaxes())],
                raw_hats=[tuple(joy.get_hat(i)) for i in range(joy.get_numhats())])
        except Exception:
            log.debug("Leitura do controle %s falhou", instance_id, exc_info=True)
            return None

    # --------------------------------------------------------------- vibração
    def _pointer(self, instance_id: int) -> tuple[str, int] | None:
        """Ponteiro do SDL para o controle (``gc``) ou, sem layout padrão, o joystick (``js``)."""
        native = self._native
        if native is None:
            return None
        if instance_id in self._controllers:
            ptr = native.call("SDL_GameControllerFromInstanceID", instance_id)
            if ptr:
                return "gc", ptr
        ptr = native.call("SDL_JoystickFromInstanceID", instance_id)
        return ("js", ptr) if ptr else None

    def _native_rumble(self, instance_id: int, low16: int, high16: int, ms: int) -> int | None:
        found = self._pointer(instance_id)
        if found is None:
            return None
        kind, ptr = found
        name = "SDL_GameControllerRumble" if kind == "gc" else "SDL_JoystickRumble"
        return self._native.call(name, ptr, low16, high16, ms)

    def _refresh_rumble(self, device: Device) -> None:
        """Pergunta ao driver se o controle tem vibração e guarda o resultado e o motivo."""
        found = self._pointer(device.instance_id)
        if found is None:
            return
        kind, ptr = found
        name = "SDL_GameControllerHasRumble" if kind == "gc" else "SDL_JoystickHasRumble"
        has = self._native.call(name, ptr)
        if has is None:
            return                       # SDL sem essa consulta: continua "não confirmada"
        if has:
            device.rumble_state, device.rumble_note = "yes", ""
        else:
            device.rumble_state = "no"
            device.rumble_note, _ = explain_unsupported(device, extended_enabled=self.ps_extended)

    def rumble(self, instance_id: int, low: float, high: float, duration_ms: int) -> RumbleResult:
        device = self._devices.get(instance_id)
        if device is None:
            return not_connected()
        low16, high16, ms = _u16(low), _u16(high), max(1, int(duration_ms))
        error = ""
        if self._native is not None:
            self._native.clear_error()
            code = self._native_rumble(instance_id, low16, high16, ms)
            if code == 0:
                device.rumble_state, device.rumble_note = "yes", ""
                return RumbleResult(True, "SDL2")
            error = self._native.error() or "o SDL2 não informou o motivo"
        else:
            target = self._controllers.get(instance_id) or self._joysticks.get(instance_id)
            try:
                if target is not None and target.rumble(low, high, ms):
                    return RumbleResult(True, "SDL2 (pygame)")
            except Exception as exc:
                error = str(exc)
            error = error or "o pygame recusou o comando"
        fallback = self._xinput_fallback(device, low, high, ms)
        if fallback is not None:
            return fallback
        self._refresh_rumble(device)
        reason, offer = explain_unsupported(device, error=error, extended_enabled=self.ps_extended,
                                            tried_xinput=self._xi_tried)
        log.warning("Vibração recusada (%s, %s): %s", device.name, device.connection or "?", error)
        return RumbleResult(False, "SDL2", reason, error, offer)

    def _xinput_backend(self):
        if self._xi is None and not self._xi_failed:
            try:
                from nexus_play.controllers.xinput import XInputBackend
                backend = XInputBackend()
                backend.open()
                self._xi = backend
            except Exception:
                self._xi_failed = True
        return self._xi

    def _xinput_fallback(self, device: Device, low: float, high: float, ms: int) -> RumbleResult | None:
        """Controle Xbox que o SDL não conseguiu vibrar: tenta o XInput direto, mas só quando
        não há dúvida de qual porta é (um único controle Xbox no SDL e uma única porta ocupada)."""
        if device.controller_type != "xbox":
            return None
        xbox = [d for d in self._devices.values() if d.controller_type == "xbox"]
        if len(xbox) != 1:
            return None
        backend = self._xinput_backend()
        if backend is None:
            return None
        self._xi_tried = True
        slots = backend.present_slots()
        if len(slots) != 1:
            return None
        if backend.send_rumble(slots[0], low, high, ms):
            self._xi_slots[device.instance_id] = slots[0]
            device.rumble_state, device.rumble_note = "yes", ""
            return RumbleResult(True, "XInput")
        return None

    def stop_rumble(self, instance_id: int) -> RumbleResult:
        slot = self._xi_slots.pop(instance_id, None)
        if slot is not None and self._xi is not None:
            self._xi.stop_slot(slot)
        device = self._devices.get(instance_id)
        if device is None:
            return RumbleResult(True)
        code = self._native_rumble(instance_id, 0, 0, 0) if self._native is not None else None
        if code is None:
            target = self._controllers.get(instance_id) or self._joysticks.get(instance_id)
            try:
                if target is not None:
                    target.stop_rumble()
            except Exception:
                pass
            return RumbleResult(True, "SDL2")
        # Recusar o "parar" de um controle sem vibração não é problema.
        return RumbleResult(code == 0 or device.rumble_state != "yes", "SDL2")
