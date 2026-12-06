"""Diagnóstico do modo de teste: quais componentes do controle já foram
verificados, extremos dos analógicos e registro de eventos.

Trabalha sempre com a leitura física (antes de perfis e trocas de botões),
porque o objetivo é verificar o próprio controle.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass

from nexus_play.controllers.inputs import Device, InputState, input_label

TRIGGER_OK = 0.80        # o gatilho conta como verificado ao passar disso
STICK_OK = 0.70          # o analógico, ao chegar a esta distância do centro numa direção
STICK_ZONE = 0.50        # a partir daqui o movimento é registrado (e abaixo disso volta ao centro)
PRESS_EDGE = 0.05        # gatilho acima disso está "pressionado"
LOG_MAX = 300

STICKS = (("left", "Analógico esquerdo"), ("right", "Analógico direito"))
_STICK_DIRS = {"x-": "←", "x+": "→", "y-": "↑", "y+": "↓"}
_STICK_NAMES = {"x-": "esquerda", "x+": "direita", "y-": "cima", "y+": "baixo"}
_DPAD_RAW = {"up": "↑", "down": "↓", "left": "←", "right": "→"}

# Grupos para organizar a lista de verificação na tela.
GROUPS = (
    ("face", "Botões A, B, X, Y"), ("dpad", "Direcional"), ("shoulder", "Ombros e gatilhos"),
    ("stick", "Analógicos"), ("system", "Centrais"), ("raw", "Entradas do controle"),
)


@dataclass(frozen=True)
class Component:
    key: str
    group: str
    required: bool = True


@dataclass(frozen=True)
class LogEntry:
    seconds: float
    text: str


def standard_components() -> list[Component]:
    items = [Component(k, "face") for k in ("a", "b", "x", "y")]
    items += [Component(k, "dpad") for k in ("dpup", "dpdown", "dpleft", "dpright")]
    items += [Component(k, "shoulder") for k in ("leftshoulder", "rightshoulder", "lefttrigger", "righttrigger")]
    for side, _name in STICKS:
        items += [Component(f"{side}stick", "stick")]
        items += [Component(f"{side}{d}", "stick") for d in _STICK_DIRS]
    items += [Component("back", "system"), Component("start", "system"),
              Component("guide", "system", required=False)]   # o Windows costuma ficar com o botão central
    return items


def raw_components(device: Device) -> list[Component]:
    items = [Component(f"raw:b{i}", "raw") for i in range(device.raw_buttons)]
    for i in range(device.raw_axes):
        items += [Component(f"raw:a{i}-", "raw"), Component(f"raw:a{i}+", "raw")]
    for i in range(device.raw_hats):
        items += [Component(f"raw:h{i}:{d}", "raw") for d in _DPAD_RAW]
    return items


def component_label(key: str, controller_type: str = "generic") -> str:
    if key.startswith("raw:"):
        body = key[4:]
        if body.startswith("b"):
            return f"Botão {int(body[1:]) + 1}"
        if body.startswith("a"):
            return f"Eixo {int(body[1:-1]) + 1} {body[-1].replace('-', '−')}"
        index, direction = body[1:].split(":")
        return f"Direcional {int(index) + 1} {_DPAD_RAW[direction]}"
    for side, name in STICKS:
        if key.startswith(side) and key[len(side):] in _STICK_DIRS:
            return f"{name} {_STICK_DIRS[key[len(side):]]}"
    return input_label(key, controller_type)


class TestSession:
    """Acompanha um controle durante o modo de teste."""

    __test__ = False      # não é uma classe de testes do pytest

    def __init__(self, device: Device) -> None:
        self.device = device
        self.mapped = device.mapped
        self.components = standard_components() if device.mapped else raw_components(device)
        self.reset()

    def reset(self) -> None:
        self.seen: set[str] = set()
        self.extremes: dict[str, tuple[float, float]] = {}
        self.trigger_peak: dict[str, float] = {}
        self.log: deque[LogEntry] = deque(maxlen=LOG_MAX)
        self._unread: list[LogEntry] = []
        self._prev = InputState()
        self._zones: dict[str, str] = {}
        self._pressed_triggers: set[str] = set()
        self._started = time.monotonic()

    # ------------------------------------------------------------------ dados
    @property
    def total(self) -> int:
        return sum(1 for c in self.components if c.required)

    @property
    def done(self) -> int:
        return sum(1 for c in self.components if c.required and c.key in self.seen)

    def progress(self) -> tuple[int, int]:
        return self.done, self.total

    @property
    def complete(self) -> bool:
        return self.total > 0 and self.done == self.total

    def missing(self) -> list[Component]:
        return [c for c in self.components if c.required and c.key not in self.seen]

    def _say(self, text: str, now: float) -> None:
        entry = LogEntry(max(0.0, now - self._started), text)
        self.log.append(entry)
        self._unread.append(entry)

    def take_new(self) -> list[LogEntry]:
        """Eventos registrados desde a última chamada (do mais antigo ao mais novo)."""
        entries, self._unread = self._unread, []
        return entries

    def _mark(self, key: str) -> None:
        self.seen.add(key)

    # ------------------------------------------------------------- atualização
    def update(self, state: InputState, now: float | None = None) -> bool:
        """Processa uma leitura. Retorna True se algo relevante mudou."""
        now = time.monotonic() if now is None else now
        before = (len(self.seen), len(self.log))
        if self.mapped:
            self._update_mapped(state, now)
        else:
            self._update_raw(state, now)
        self._prev = state.copy()
        return before != (len(self.seen), len(self.log))

    def _update_mapped(self, state: InputState, now: float) -> None:
        t = self.device.controller_type
        prev = self._prev
        for button in sorted(state.buttons - prev.buttons):
            self._mark(button)
            self._say(f"{input_label(button, t)} pressionado", now)
        for button in sorted(prev.buttons - state.buttons):
            self._say(f"{input_label(button, t)} solto", now)
        for trig in ("lefttrigger", "righttrigger"):
            value = max(0.0, min(1.0, state.axes.get(trig, 0.0)))
            if value > PRESS_EDGE and trig not in self._pressed_triggers:
                self._pressed_triggers.add(trig)
                self.trigger_peak[trig] = value
                self._say(f"{input_label(trig, t)} pressionado", now)
            elif trig in self._pressed_triggers:
                self.trigger_peak[trig] = max(self.trigger_peak.get(trig, 0.0), value)
                if value <= PRESS_EDGE:
                    self._pressed_triggers.discard(trig)
                    self._say(f"{input_label(trig, t)} solto (máximo {int(self.trigger_peak[trig] * 100)}%)", now)
            if value >= TRIGGER_OK:
                self._mark(trig)
        for side, name in STICKS:
            x, y = state.axes.get(f"{side}x", 0.0), state.axes.get(f"{side}y", 0.0)
            for axis, value in (("x", x), ("y", y)):
                lo, hi = self.extremes.get(f"{side}{axis}", (0.0, 0.0))
                self.extremes[f"{side}{axis}"] = (min(lo, value), max(hi, value))
            for d in _STICK_DIRS:
                axis, sign = d[0], 1 if d[1] == "+" else -1
                if sign * (x if axis == "x" else y) >= STICK_OK:
                    self._mark(f"{side}{d}")
            zone = self._zone(x, y)
            if zone != self._zones.get(side, "centro"):
                self._zones[side] = zone
                self._say(f"{name} voltou ao centro" if zone == "centro" else f"{name} → {zone}", now)

    @staticmethod
    def _zone(x: float, y: float) -> str:
        if max(abs(x), abs(y)) < STICK_ZONE:
            return "centro"
        if abs(x) >= abs(y):
            return _STICK_NAMES["x+"] if x > 0 else _STICK_NAMES["x-"]
        return _STICK_NAMES["y+"] if y > 0 else _STICK_NAMES["y-"]

    def _update_raw(self, state: InputState, now: float) -> None:
        prev = self._prev
        for i, on in enumerate(state.raw_buttons):
            was = prev.raw_buttons[i] if i < len(prev.raw_buttons) else False
            if on and not was:
                self._mark(f"raw:b{i}")
                self._say(f"Botão {i + 1} pressionado", now)
            elif was and not on:
                self._say(f"Botão {i + 1} solto", now)
        for i, value in enumerate(state.raw_axes):
            lo, hi = self.extremes.get(f"raw:a{i}", (0.0, 0.0))
            self.extremes[f"raw:a{i}"] = (min(lo, value), max(hi, value))
            if value >= STICK_OK:
                self._mark(f"raw:a{i}+")
            elif value <= -STICK_OK:
                self._mark(f"raw:a{i}-")
        for i, (hx, hy) in enumerate(state.raw_hats):
            for d, active in (("right", hx > 0), ("left", hx < 0), ("up", hy > 0), ("down", hy < 0)):
                if active:
                    key = f"raw:h{i}:{d}"
                    if key not in self.seen:
                        self._say(f"Direcional {i + 1} {_DPAD_RAW[d]}", now)
                    self._mark(key)
