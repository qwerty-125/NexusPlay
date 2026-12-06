"""Serviço de controles: detecção a quente, leitura, perfis por controle e
ações de navegação. Tudo roda na thread da interface, por um QTimer.

O intervalo é curto (60 Hz) só quando alguém precisa das leituras — a
navegação com a janela ativa ou o teste ao vivo — e longo no restante do
tempo (só para perceber conexões). Enquanto um jogo aberto pelo Nexus Play
está rodando, os controles são liberados por completo.
"""

from __future__ import annotations

import logging
import time
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal

from nexus_play.controllers.backends import Backend, BackendUnavailable
from nexus_play.controllers.inputs import Device, InputState
from nexus_play.controllers.rumble import RumbleResult, not_connected
from nexus_play.controllers.profiles import (
    DEFAULT_PROFILE, Profile, ProfileRepository, physical_sources, process,
)

log = logging.getLogger("nexus.controllers")

FAST_MS = 16
SLOW_MS = 500
REPEAT_DELAY = 0.40
REPEAT_INTERVAL = 0.11
STICK_THRESHOLD = 0.55
SCROLL_THRESHOLD = 0.05

DIRECTIONS = {"dpup": "up", "dpdown": "down", "dpleft": "left", "dpright": "right"}
# Botão (depois do perfil) -> ação de navegação, ao pressionar.
BUTTON_ACTIONS = {
    "a": "accept", "b": "back", "x": "details", "y": "search", "start": "play",
    "leftshoulder": "prev_page", "rightshoulder": "next_page",
}
ACTION_LABELS = {
    "accept": "Confirmar / abrir", "back": "Voltar / fechar", "details": "Menu de opções do jogo",
    "search": "Buscar na biblioteca", "play": "Jogar o jogo selecionado", "prev_page": "Página anterior do menu",
    "next_page": "Próxima página do menu", "move": "Mover a seleção", "scroll": "Rolar a página",
}


RUMBLE_GRACE = 0.25           # folga antes do desligamento de segurança (s)
MAX_RUMBLE_MS = 30_000        # nenhuma vibração dura mais que isso, mesmo se o app travar


def default_backends(ps_bluetooth_extended: bool = False) -> list[Backend]:
    """SDL2 primeiro (reconhece todos os tipos); XInput como alternativa."""
    from nexus_play.controllers.backend_sdl import SdlBackend
    from nexus_play.controllers.xinput import XInputBackend
    return [SdlBackend(ps_bluetooth_extended=ps_bluetooth_extended), XInputBackend()]


class ControllerService(QObject):
    devices_changed = Signal()
    device_added = Signal(object)          # Device
    device_removed = Signal(object)        # Device
    input_changed = Signal(int)            # instance_id (leitura mudou)
    pressed = Signal(int, str)             # instance_id, entrada física (antes do perfil)
    action = Signal(str, int)              # ação de navegação, instance_id
    scroll = Signal(float)                 # -1..1 (analógico direito, vertical)
    status_changed = Signal()
    profiles_changed = Signal()            # perfis criados, editados, removidos ou associados
    exclusive_changed = Signal(bool)       # controles reservados (ou liberados) para o modo de teste
    rumble_changed = Signal(int, bool)     # instance_id, vibrando agora?

    def __init__(self, profiles: ProfileRepository,
                 backend_factory: Callable[[], list[Backend]] | None = None, parent=None, *,
                 settings=None) -> None:
        super().__init__(parent)
        self.profiles = profiles
        self.settings = settings
        self.ps_bluetooth_extended = bool(settings.get("controllers.ps_bluetooth_rumble")) if settings else False
        self._factory = backend_factory
        self._exclusive: str | None = None
        self._rumbling: dict[int, float] = {}     # instance_id -> instante limite (monotonic)
        self.backend: Backend | None = None
        self.error = ""
        self.started = False
        self._pause_reasons: set[str] = set()
        self._fast_reasons: set[str] = set()
        self.navigation_enabled = True
        self._devices: dict[int, Device] = {}
        self._states: dict[int, InputState] = {}
        self._virtual: dict[int, InputState] = {}
        self._profiles: dict[int, Profile] = {}
        self._held: dict[int, tuple[str | None, float]] = {}
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.tick)

    # ------------------------------------------------------------ ciclo de vida
    @property
    def available(self) -> bool:
        return self.backend is not None

    @property
    def paused(self) -> bool:
        return bool(self._pause_reasons)

    @property
    def backend_label(self) -> str:
        return self.backend.label if self.backend else ""

    def start(self) -> bool:
        """Abre a primeira fonte de controles disponível. Retorna se abriu."""
        self.started = True
        if self.paused:
            self.status_changed.emit()
            return False
        return self._open()

    def _open(self) -> bool:
        if self.backend is not None:
            return True
        errors = []
        backends = (self._factory() if self._factory is not None
                    else default_backends(ps_bluetooth_extended=self.ps_bluetooth_extended))
        for backend in backends:
            try:
                backend.open()
            except BackendUnavailable as exc:
                errors.append(str(exc))
                continue
            except Exception as exc:  # uma fonte com defeito não pode derrubar o app
                log.exception("Falha ao abrir %s", backend.name)
                errors.append(str(exc))
                continue
            self.backend = backend
            self.error = ""
            self._update_timer()
            self.tick()
            self.status_changed.emit()
            return True
        self.error = "; ".join(errors) or "Nenhuma forma de ler controles disponível."
        log.warning("Controles indisponíveis: %s", self.error)
        self.status_changed.emit()
        return False

    def _close(self) -> None:
        self._timer.stop()
        self.stop_rumble()
        backend, self.backend = self.backend, None
        had_devices = bool(self._devices)
        self._devices.clear()
        self._states.clear()
        self._virtual.clear()
        self._profiles.clear()
        self._held.clear()
        if backend is not None:
            try:
                backend.close()
            except Exception:
                log.exception("Falha ao fechar %s", backend.name)
        if had_devices:
            self.devices_changed.emit()

    def restart(self) -> bool:
        """Reabre a fonte de controles (aplica opções que só valem na abertura)."""
        if self.backend is not None:
            self._close()
        return self._open() if self.started and not self.paused else False

    def set_ps_bluetooth_extended(self, enabled: bool) -> None:
        """Liga/desliga o modo estendido dos controles PlayStation via Bluetooth e reabre o SDL."""
        enabled = bool(enabled)
        if self.settings is not None:
            self.settings.set("controllers.ps_bluetooth_rumble", enabled)
        if enabled == self.ps_bluetooth_extended:
            return
        self.ps_bluetooth_extended = enabled
        self.restart()

    def stop(self) -> None:
        self.started = False
        self._close()
        self.status_changed.emit()

    def pause(self, reason: str) -> None:
        """Libera os controles (ex.: enquanto um jogo roda)."""
        first = not self._pause_reasons
        self._pause_reasons.add(reason)
        if first and self.backend is not None:
            log.info("Controles liberados (%s)", reason)
            self._close()
            self.status_changed.emit()

    def resume(self, reason: str) -> None:
        self._pause_reasons.discard(reason)
        if not self._pause_reasons and self.started and self.backend is None:
            log.info("Controles retomados")
            self._open()

    def attach_sessions(self, sessions) -> None:
        """Libera os controles enquanto houver jogo aberto pelo Nexus Play."""
        sessions.session_started.connect(lambda _gid: self.pause("game"))

        def ended(*_args) -> None:
            if not sessions.running_game_ids():
                self.resume("game")
        sessions.session_ended.connect(ended)

    def set_fast(self, reason: str, enabled: bool) -> None:
        """Pede leituras frequentes (navegação ativa, teste ao vivo)."""
        if enabled:
            self._fast_reasons.add(reason)
        else:
            self._fast_reasons.discard(reason)
        self._update_timer()

    def _update_timer(self) -> None:
        try:
            if self.backend is None:
                self._timer.stop()
                return
            interval = FAST_MS if self._fast_reasons else SLOW_MS
            if not self._timer.isActive() or self._timer.interval() != interval:
                self._timer.start(interval)
        except RuntimeError:  # objeto Qt já destruído (encerramento do app)
            pass

    # ------------------------------------------------------------------ dados
    def devices(self) -> list[Device]:
        if self.backend is not None:
            try:
                fresh = {d.instance_id: d for d in self.backend.devices()}
                for key, device in fresh.items():
                    if key in self._devices:
                        self._devices[key] = device
            except Exception:
                log.debug("Falha ao atualizar dispositivos", exc_info=True)
        return sorted(self._devices.values(), key=lambda d: d.instance_id)

    def device(self, instance_id: int) -> Device | None:
        return self._devices.get(instance_id)

    def state(self, instance_id: int) -> InputState | None:
        return self._states.get(instance_id)

    def virtual_state(self, instance_id: int) -> InputState | None:
        return self._virtual.get(instance_id)

    def profile_for(self, instance_id: int) -> Profile:
        return self._profiles.get(instance_id, DEFAULT_PROFILE)

    def reload_profiles(self) -> None:
        """Relê o perfil de cada controle (depois de editar/associar)."""
        for instance_id, device in self._devices.items():
            self._profiles[instance_id] = self._load_profile(device)
        self.devices_changed.emit()

    def notify_profiles_changed(self) -> None:
        self.reload_profiles()
        self.profiles_changed.emit()

    def _load_profile(self, device: Device) -> Profile:
        try:
            return self.profiles.controller_profile(device.guid) or DEFAULT_PROFILE
        except Exception:
            log.exception("Falha ao ler o perfil do controle")
            return DEFAULT_PROFILE

    # ------------------------------------------------------ reserva (modo de teste)
    @property
    def exclusive(self) -> bool:
        return self._exclusive is not None

    @property
    def exclusive_reason(self) -> str | None:
        return self._exclusive

    def set_exclusive(self, reason: str | None) -> None:
        """Reserva os controles para um uso exclusivo dentro do Nexus Play (``reason``) ou os libera
        (``None``). Reservados, os controles não navegam nem executam ações do app; as leituras
        continuam chegando a quem as pede. Nada é desativado no Windows."""
        if reason == self._exclusive:
            return
        self._exclusive = reason
        self._held.clear()
        if reason is not None:
            self.stop_rumble()       # começa sem vibração residual
        self.exclusive_changed.emit(reason is not None)

    # ---------------------------------------------------------------- vibração
    def rumble(self, instance_id: int, low: float = 0.6, high: float = 0.6,
               duration_ms: int = 400) -> RumbleResult:
        """Vibra o controle (``low`` = motor grande/grave, ``high`` = pequeno/agudo, 0..1).
        Sempre há um tempo limite; a vibração para sozinha mesmo se o app não for chamado de novo."""
        if self.backend is None or instance_id not in self._devices:
            return not_connected()
        duration_ms = max(1, min(int(duration_ms), MAX_RUMBLE_MS))
        try:
            result = self.backend.rumble(instance_id, low, high, duration_ms)
        except Exception as exc:  # uma falha do driver vira mensagem, nunca erro no app
            log.exception("Vibração falhou")
            return RumbleResult(False, reason="O driver do controle falhou ao vibrar.", detail=str(exc))
        if result.ok and (low > 0 or high > 0):
            self._rumbling[instance_id] = time.monotonic() + duration_ms / 1000.0 + RUMBLE_GRACE
            self.rumble_changed.emit(instance_id, True)
        return result

    def stop_rumble(self, instance_id: int | None = None) -> None:
        """Para a vibração na hora (de um controle ou de todos)."""
        targets = [instance_id] if instance_id is not None else list(
            set(self._rumbling) | set(self._devices))
        for target in targets:
            was = self._rumbling.pop(target, None) is not None
            if self.backend is not None and target in self._devices:
                try:
                    self.backend.stop_rumble(target)
                except Exception:
                    log.debug("Falha ao parar a vibração", exc_info=True)
            if was:
                self.rumble_changed.emit(target, False)

    def is_rumbling(self, instance_id: int) -> bool:
        return instance_id in self._rumbling

    def feedback(self, instance_id: int) -> None:
        """Vibração curta de confirmação, se o perfil do controle permitir e o controle tiver vibração."""
        device = self._devices.get(instance_id)
        if device is not None and device.has_rumble and self.profile_for(instance_id).vibration:
            self.rumble(instance_id, 0.35, 0.35, 120)

    # ------------------------------------------------------------------- ciclo
    def tick(self) -> None:
        backend = self.backend
        if backend is None:
            return
        try:
            events = backend.poll()
        except Exception:
            log.exception("Falha ao verificar controles")
            events = []
        changed = False
        for kind, payload in events:
            if kind == "added" and isinstance(payload, Device):
                if payload.instance_id in self._devices:
                    continue            # o mesmo controle nunca entra duas vezes
                self._devices[payload.instance_id] = payload
                self._profiles[payload.instance_id] = self._load_profile(payload)
                try:
                    self.profiles.remember(payload)
                except Exception:
                    log.exception("Falha ao registrar o controle")
                self.device_added.emit(payload)
                changed = True
            elif kind == "removed":
                device = self._devices.pop(int(payload), None)
                for d in (self._states, self._virtual, self._profiles, self._held):
                    d.pop(int(payload), None)
                if self._rumbling.pop(int(payload), None) is not None:
                    self.rumble_changed.emit(int(payload), False)
                if device is not None:
                    self.device_removed.emit(device)
                    changed = True
        if changed:
            self.devices_changed.emit()
        now = time.monotonic()
        for instance_id, deadline in list(self._rumbling.items()):
            if now >= deadline:         # desligamento de segurança
                self.stop_rumble(instance_id)
        for instance_id, device in list(self._devices.items()):
            try:
                state = backend.state(instance_id)
            except Exception:
                state = None
            if state is None:
                continue
            previous = self._states.get(instance_id)
            self._states[instance_id] = state
            if previous != state:
                self.input_changed.emit(instance_id)
            if not device.mapped:
                continue
            profile = self.profile_for(instance_id)
            before = physical_sources(previous, profile) if previous else set()
            for source in sorted(physical_sources(state, profile) - before):
                self.pressed.emit(instance_id, source)
            prev_virtual = self._virtual.get(instance_id)
            virtual = process(state, profile)
            self._virtual[instance_id] = virtual
            if self.navigation_enabled and not self.exclusive:
                self._navigate(instance_id, virtual, prev_virtual, now)

    def _navigate(self, instance_id: int, virtual: InputState, previous: InputState | None, now: float) -> None:
        old = previous.buttons if previous else set()
        for button, name in BUTTON_ACTIONS.items():
            if button in virtual.buttons and button not in old:
                self.action.emit(name, instance_id)
        direction = next((d for b, d in DIRECTIONS.items() if b in virtual.buttons), None)
        if direction is None:
            x, y = virtual.axes.get("leftx", 0.0), virtual.axes.get("lefty", 0.0)
            if max(abs(x), abs(y)) >= STICK_THRESHOLD:
                direction = ("right" if x > 0 else "left") if abs(x) > abs(y) else ("down" if y > 0 else "up")
        held, next_at = self._held.get(instance_id, (None, 0.0))
        if direction is None:
            self._held.pop(instance_id, None)
        elif direction != held:
            self._held[instance_id] = (direction, now + REPEAT_DELAY)
            self.action.emit(direction, instance_id)
        elif now >= next_at:
            self._held[instance_id] = (direction, now + REPEAT_INTERVAL)
            self.action.emit(direction, instance_id)
        dy = virtual.axes.get("righty", 0.0)
        if abs(dy) > SCROLL_THRESHOLD:
            self.scroll.emit(dy)
