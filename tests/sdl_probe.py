"""Sonda executada em outro processo pelos testes (não é um teste do pytest).

``virtual``: abre o backend SDL real e cria controles virtuais do próprio SDL (existem só
dentro deste processo) para conferir detecção, leitura e vibração de ponta a ponta, sem
precisar de um controle físico. ``hints``: confere as opções passadas ao SDL.
Imprime um JSON com os resultados."""

import ctypes
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")


class Desc(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint16), ("type", ctypes.c_uint16), ("naxes", ctypes.c_uint16),
                ("nbuttons", ctypes.c_uint16), ("nhats", ctypes.c_uint16), ("vendor_id", ctypes.c_uint16),
                ("product_id", ctypes.c_uint16), ("padding", ctypes.c_uint16), ("button_mask", ctypes.c_uint32),
                ("axis_mask", ctypes.c_uint32), ("name", ctypes.c_char_p), ("userdata", ctypes.c_void_p),
                ("Update", ctypes.c_void_p), ("SetPlayerIndex", ctypes.c_void_p), ("Rumble", ctypes.c_void_p),
                ("RumbleTriggers", ctypes.c_void_p), ("SetLED", ctypes.c_void_p), ("SendEffect", ctypes.c_void_p)]


def virtual() -> dict:
    from nexus_play.controllers.backend_sdl import SdlBackend

    backend = SdlBackend()
    backend.open()
    lib = backend._native.lib
    if not hasattr(lib, "SDL_JoystickAttachVirtualEx"):
        return {"skip": "SDL sem controles virtuais"}
    rumble_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16)
    calls: list[list[int]] = []

    @rumble_type
    def on_rumble(_userdata, low, high):
        calls.append([low, high])
        return 0

    lib.SDL_JoystickAttachVirtualEx.argtypes = [ctypes.POINTER(Desc)]
    lib.SDL_JoystickAttachVirtualEx.restype = ctypes.c_int
    keep = []
    for name, vendor, has_rumble in ((b"Virtual Xbox com vibracao", 0x045E, True),
                                     (b"Virtual generico sem vibracao", 0x1234, False)):
        d = Desc()
        d.version, d.type, d.naxes, d.nbuttons = 1, 1, 6, 15     # tipo 1 = controle de jogo (layout padrão)
        d.vendor_id, d.product_id, d.name = vendor, 0x0B12, name
        d.Rumble = ctypes.cast(on_rumble, ctypes.c_void_p).value if has_rumble else None
        keep.append(d)
        if lib.SDL_JoystickAttachVirtualEx(ctypes.byref(d)) < 0:
            return {"skip": "não foi possível criar o controle virtual"}
    found = {}
    for _ in range(40):
        for kind, device in backend.poll():
            if kind == "added" and device.name.startswith("Virtual"):
                found[device.name] = device
        if len(found) == 2:
            break
        time.sleep(0.02)
    out: dict = {"found": sorted(found)}
    xbox, generic = found["Virtual Xbox com vibracao"], found["Virtual generico sem vibracao"]
    out["xbox"] = [xbox.mapped, xbox.controller_type, xbox.rumble_state]
    out["generic"] = [generic.mapped, generic.rumble_state, generic.rumble_note]
    result = backend.rumble(xbox.instance_id, 0.5, 0.25, 500)
    out["both"] = [result.ok, result.method, list(calls)]
    calls.clear()
    backend.rumble(xbox.instance_id, 1.0, 0.0, 500)
    out["strong"] = list(calls)
    calls.clear()
    backend.rumble(xbox.instance_id, 0.0, 1.0, 500)
    out["weak"] = list(calls)
    calls.clear()
    backend.stop_rumble(xbox.instance_id)
    out["stop"] = list(calls)
    refused = backend.rumble(generic.instance_id, 0.5, 0.5, 300)
    out["refused"] = [refused.ok, refused.detail, refused.reason, refused.offer_extended]
    lib.SDL_JoystickFromInstanceID.restype = ctypes.c_void_p
    lib.SDL_JoystickFromInstanceID.argtypes = [ctypes.c_int32]
    lib.SDL_JoystickSetVirtualButton.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint8]
    lib.SDL_JoystickSetVirtualAxis.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int16]
    joystick = lib.SDL_JoystickFromInstanceID(xbox.instance_id)
    lib.SDL_JoystickSetVirtualButton(joystick, 0, 1)            # botão A
    lib.SDL_JoystickSetVirtualAxis(joystick, 5, 32767)          # gatilho direito no máximo
    lib.SDL_JoystickSetVirtualAxis(joystick, 0, -32768)         # analógico esquerdo todo à esquerda
    backend.poll()
    state = backend.state(xbox.instance_id)
    out["state"] = [sorted(state.buttons), round(state.axes["righttrigger"], 2), round(state.axes["leftx"], 2)]
    out["hints"] = [backend._native.get_hint("SDL_VIDEODRIVER"),
                    backend._native.get_hint("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS")]
    out["env_leak"] = [k for k in ("SDL_VIDEODRIVER", "SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS") if k in os.environ]
    backend.close()
    return out


def hints() -> dict:
    import pygame

    from nexus_play.controllers.backend_sdl import _Native, _apply_hints, hints_for

    native = _Native(pygame)
    out = {}
    for extended in (False, True):
        _apply_hints(native, hints_for(extended))
        out[str(extended)] = [native.get_hint("SDL_JOYSTICK_HIDAPI_PS4_RUMBLE"),
                              native.get_hint("SDL_JOYSTICK_HIDAPI_PS5_RUMBLE")]
        if not extended:
            continue
    return out


if __name__ == "__main__":
    print(json.dumps({"virtual": virtual, "hints": hints}[sys.argv[1]](), ensure_ascii=False))
