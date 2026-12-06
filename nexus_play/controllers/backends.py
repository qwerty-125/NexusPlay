"""Interface comum das fontes de controles e o dispositivo simulado (testes)."""

from __future__ import annotations

from nexus_play.controllers.inputs import Device, InputState
from nexus_play.controllers.rumble import RumbleResult


class BackendUnavailable(RuntimeError):
    """A fonte de controles não pode ser usada neste computador."""


class Backend:
    """Fonte de controles. Usada sempre pela thread da interface.

    ``poll()`` processa conexões e desconexões e retorna eventos
    ``("added", Device)`` ou ``("removed", instance_id)``. A leitura dos
    botões é feita por ``state()``.
    """
    name = "base"
    label = ""

    def open(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    def poll(self) -> list[tuple[str, object]]:
        raise NotImplementedError

    def devices(self) -> list[Device]:
        raise NotImplementedError

    def state(self, instance_id: int) -> InputState | None:
        raise NotImplementedError

    def rumble(self, instance_id: int, low: float, high: float, duration_ms: int) -> RumbleResult:
        """Vibra: ``low`` = motor grande (grave), ``high`` = motor pequeno (agudo), ambos 0..1."""
        return RumbleResult(False, reason="Esta fonte de controles não suporta vibração.")

    def stop_rumble(self, instance_id: int) -> RumbleResult:
        return RumbleResult(True)


class SimulatedBackend(Backend):
    """Controles virtuais controlados pelo código (testes automatizados)."""
    name = "simulated"
    label = "Simulado"

    def __init__(self) -> None:
        self.opened = False
        self.closed = 0
        self._devices: dict[int, Device] = {}
        self._states: dict[int, InputState] = {}
        self._pending: list[tuple[str, object]] = []
        self.rumbles: list[tuple[int, float, float, int]] = []
        self.stops: list[int] = []
        self.refuse: RumbleResult | None = None     # força o driver simulado a recusar a vibração
        self.fail_open = False

    # ----------------------------------------------------------- simulação
    def connect(self, device: Device) -> Device:
        self._devices[device.instance_id] = device
        self._states[device.instance_id] = InputState(
            axes={a: 0.0 for a in ("leftx", "lefty", "rightx", "righty", "lefttrigger", "righttrigger")}
            if device.mapped else {},
            raw_buttons=[False] * device.raw_buttons, raw_axes=[0.0] * device.raw_axes,
            raw_hats=[(0, 0)] * device.raw_hats)
        self._pending.append(("added", device))
        return device

    def disconnect(self, instance_id: int) -> None:
        if self._devices.pop(instance_id, None) is not None:
            self._states.pop(instance_id, None)
            self._pending.append(("removed", instance_id))

    def press(self, instance_id: int, *buttons: str) -> None:
        self._states[instance_id].buttons.update(buttons)

    def release(self, instance_id: int, *buttons: str) -> None:
        if buttons:
            self._states[instance_id].buttons.difference_update(buttons)
        else:
            self._states[instance_id].buttons.clear()

    def set_axis(self, instance_id: int, axis: str, value: float) -> None:
        self._states[instance_id].axes[axis] = value

    def set_raw(self, instance_id: int, button: int, pressed: bool) -> None:
        self._states[instance_id].raw_buttons[button] = pressed

    # ------------------------------------------------------------ interface
    def open(self) -> None:
        if self.fail_open:
            raise BackendUnavailable("Simulação de falha")
        self.opened = True
        # Como no SDL, os controles já ligados aparecem como "added" no início.
        self._pending = [("added", d) for d in self._devices.values()]

    def close(self) -> None:
        self.opened = False
        self.closed += 1
        self._pending.clear()

    def poll(self) -> list[tuple[str, object]]:
        events, self._pending = self._pending, []
        return events

    def devices(self) -> list[Device]:
        return list(self._devices.values())

    def state(self, instance_id: int) -> InputState | None:
        state = self._states.get(instance_id)
        return state.copy() if state is not None else None

    def rumble(self, instance_id: int, low: float, high: float, duration_ms: int) -> RumbleResult:
        device = self._devices.get(instance_id)
        if device is None:
            return RumbleResult(False, reason="O controle não está mais conectado.")
        if self.refuse is not None:
            return self.refuse
        if not device.has_rumble:
            return RumbleResult(False, "Simulado", device.rumble_note or "Sem vibração (simulado).", "simulado")
        self.rumbles.append((instance_id, low, high, duration_ms))
        return RumbleResult(True, "Simulado")

    def stop_rumble(self, instance_id: int) -> RumbleResult:
        self.stops.append(instance_id)
        return RumbleResult(True, "Simulado")
