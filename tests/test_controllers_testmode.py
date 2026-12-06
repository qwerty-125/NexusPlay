"""Etapa 7 (complemento) — vibração com diagnóstico e Modo de teste de controles.

Reaproveita os fixtures e os controles simulados de ``test_controllers.py``."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt

from nexus_play.controllers import service as svc_mod
from nexus_play.controllers.inputs import Device, InputState
from nexus_play.controllers.profiles import Profile
from nexus_play.controllers.rumble import RumbleResult
from nexus_play.controllers.service import ControllerService
from test_controllers import DS4_GUID, pad, service, sim, ui_sim, window  # noqa: F401  (fixtures)

BT_PATH = (r"\\?\hid#{00001124-0000-1000-8000-00805f9b34fb}_vid&0002054c_pid&0ce6#9&0000&0&0000"
           r"#{4d1e55b2-f16f-11cf-88cb-001111000030}")
USB_PATH = r"\\?\hid#vid_054c&pid_0ce6#7&0000&0&0000#{4d1e55b2-f16f-11cf-88cb-001111000030}"


# ============================================================================
# Vibração: diagnóstico, serviço, XInput
# ============================================================================
def test_connection_is_read_from_the_device_path():
    from nexus_play.controllers.inputs import connection_from_path
    assert connection_from_path(BT_PATH) == "bluetooth"
    assert connection_from_path(USB_PATH) == "usb"
    assert connection_from_path("") == "" and connection_from_path(r"\\?\xinput#0") == ""
    assert pad(1, connection="bluetooth").connection_label == "Bluetooth"
    assert pad(1).connection_label == ""


def test_motor_levels_and_support_text():
    from nexus_play.controllers.rumble import BOTH, STRONG, WEAK, motor_levels, support_text
    assert motor_levels(STRONG, 0.4) == (0.4, 0.0)
    assert motor_levels(WEAK, 0.4) == (0.0, 0.4)
    assert motor_levels(BOTH, 2.0) == (1.0, 1.0)
    assert motor_levels(BOTH, -1.0) == (0.0, 0.0)
    assert support_text(pad(1, rumble_state="yes")) == "Vibração disponível"
    assert support_text(pad(1, rumble_state="no")) == "Sem vibração"
    assert support_text(pad(1)) == "Vibração não confirmada"
    assert pad(1, rumble_state="no").has_rumble is False and pad(1).has_rumble is True


def test_failure_explanations_name_the_real_cause():
    from nexus_play.controllers.rumble import explain_unsupported
    ps_bt = pad(1, "playstation", DS4_GUID, connection="bluetooth")
    text, offer = explain_unsupported(ps_bt, error="That operation is not supported")
    assert offer and "Bluetooth" in text and "cabo USB" in text and "That operation is not supported" in text
    assert "desligado e religado" in text            # avisa o efeito do modo estendido
    text, offer = explain_unsupported(ps_bt, extended_enabled=True)
    assert not offer and "Desligue o controle" in text
    text, offer = explain_unsupported(pad(1, "playstation", DS4_GUID, connection="usb"))
    assert not offer and "Steam" in text and "Bluetooth" not in text
    text, _ = explain_unsupported(pad(1, "xbox"), tried_xinput=True)
    assert "XInput direto" in text
    assert "não informa motores" in explain_unsupported(pad(1, "generic"))[0]
    assert "HIDAPI" in explain_unsupported(pad(1, "switch"))[0]


def test_rumble_has_a_time_limit_and_a_safety_stop(service, sim, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(svc_mod.time, "monotonic", lambda: clock[0])
    sim.connect(pad(1, rumble_state="yes"))
    service.start()
    changes = []
    service.rumble_changed.connect(lambda i, active: changes.append((i, active)))
    assert service.rumble(1, 1.0, 0.0, 10**9)
    assert sim.rumbles[-1][3] == svc_mod.MAX_RUMBLE_MS          # nunca mais que o limite
    assert service.is_rumbling(1) and changes == [(1, True)]
    clock[0] += svc_mod.MAX_RUMBLE_MS / 1000 + 1
    service.tick()                                              # desligamento de segurança
    assert not service.is_rumbling(1) and sim.stops == [1] and changes[-1] == (1, False)


def test_rumble_stops_when_removed_paused_or_closed(service, sim):
    sim.connect(pad(1, rumble_state="yes"))
    sim.connect(pad(2, guid="g2", rumble_state="yes"))
    service.start()
    service.rumble(1, 1, 1, 5000)
    service.rumble(2, 1, 1, 5000)
    sim.disconnect(1)
    service.tick()
    assert not service.is_rumbling(1) and service.is_rumbling(2)
    service.pause("game")                                       # jogo aberto: libera o controle
    assert not service.is_rumbling(2) and 2 in sim.stops
    service.resume("game")
    service.rumble(2, 1, 1, 5000)
    service.stop()
    assert not service.is_rumbling(2)


def test_driver_failures_become_messages_not_exceptions(service, sim):
    sim.connect(pad(1, rumble_state="unknown"))
    service.start()
    sim.refuse = RumbleResult(False, "SDL2", "explicação", "That operation is not supported")
    result = service.rumble(1)
    assert not result and result.reason == "explicação" and not service.is_rumbling(1)

    def boom(*_args):
        raise OSError("driver caiu")
    sim.rumble = boom
    failed = service.rumble(1)
    assert not failed.ok and "driver" in failed.reason and "driver caiu" in failed.detail


def test_exclusive_blocks_navigation_but_keeps_reading(service, sim):
    sim.connect(pad(1))
    service.start()
    actions, pressed, changed, flags = [], [], [], []
    service.action.connect(lambda a, i: actions.append(a))
    service.scroll.connect(lambda v: actions.append("scroll"))
    service.pressed.connect(lambda i, s: pressed.append(s))
    service.input_changed.connect(changed.append)
    service.exclusive_changed.connect(flags.append)
    service.set_exclusive("test_mode")
    service.set_exclusive("test_mode")                          # repetir não emite de novo
    assert service.exclusive and service.exclusive_reason == "test_mode" and flags == [True]
    for button in ("a", "b", "x", "y", "start", "back", "dpup", "leftshoulder", "rightshoulder"):
        sim.press(1, button)
        service.tick()
        sim.release(1)
        service.tick()
    sim.set_axis(1, "leftx", 1.0)
    sim.set_axis(1, "righty", 1.0)
    service.tick()
    assert actions == []                                        # nada de navegação
    assert "a" in pressed and changed                           # mas tudo continua sendo lido
    sim.set_axis(1, "leftx", 0.0)
    sim.set_axis(1, "righty", 0.0)
    service.tick()
    service.set_exclusive(None)
    assert not service.exclusive and flags == [True, False]
    sim.press(1, "a")
    service.tick()
    assert actions == ["accept"]


def test_entering_exclusive_stops_rumble(service, sim):
    sim.connect(pad(1, rumble_state="yes"))
    service.start()
    service.rumble(1, 1, 1, 5000)
    service.set_exclusive("test_mode")
    assert not service.is_rumbling(1) and 1 in sim.stops


def test_duplicate_device_events_are_ignored(service, sim):
    device = pad(1)
    sim.connect(device)
    service.start()
    added = []
    service.device_added.connect(added.append)
    sim._pending.append(("added", device))                      # o mesmo controle de novo
    service.tick()
    assert added == [] and len(service.devices()) == 1


def test_extended_mode_is_opt_in_persisted_and_reopens_the_backend(qapp, context, sim, monkeypatch):
    seen = []
    monkeypatch.setattr(svc_mod, "default_backends", lambda **kw: (seen.append(kw), [sim])[1])
    sim.connect(pad(1, "playstation", DS4_GUID, connection="bluetooth"))
    service = ControllerService(context.profiles, settings=context.settings)
    assert service.ps_bluetooth_extended is False
    service.start()
    assert seen == [{"ps_bluetooth_extended": False}]
    service.set_ps_bluetooth_extended(True)
    assert seen[-1] == {"ps_bluetooth_extended": True} and sim.closed == 1       # reabriu com a opção
    assert context.settings.get("controllers.ps_bluetooth_rumble") is True
    assert [d.instance_id for d in service.devices()] == [1]
    count = len(seen)
    service.set_ps_bluetooth_extended(True)                                       # sem mudança: nada reabre
    assert len(seen) == count
    again = ControllerService(context.profiles, settings=context.settings)        # lembrado ao reabrir o app
    assert again.ps_bluetooth_extended is True
    service.stop()


def test_xinput_never_touches_vibration_it_did_not_start():
    from nexus_play.controllers.xinput import XInputBackend

    class Dll:
        def __init__(self):
            self.sent = []

        def XInputSetState(self, slot, ref):  # noqa: N802
            self.sent.append((slot, ref._obj.wLeftMotorSpeed, ref._obj.wRightMotorSpeed))
            return 0

        def XInputGetState(self, slot, ref):  # noqa: N802
            return 0 if slot == 1 else 1167

    xi = XInputBackend()
    xi._dll = Dll()
    assert xi.present_slots() == [1]
    xi.stop_slot(0)                                             # outra porta: não mexe
    assert xi._dll.sent == []
    assert xi.send_rumble(1, 1.0, 0.5, 5000)
    assert xi._dll.sent == [(1, 65535, 32767)]                  # grave à esquerda, agudo à direita
    xi.stop_slot(1)
    assert xi._dll.sent[-1] == (1, 0, 0)
    xi.send_rumble(2, 1.0, 1.0, 5000)
    dll = xi._dll
    xi.close()                                                  # só para o que o Nexus Play iniciou
    assert dll.sent[-1] == (2, 0, 0) and all(call[0] != 0 for call in dll.sent)
    assert not XInputBackend().send_rumble(0, 1, 1, 100)        # sem XInput carregado


def test_sdl_backend_uses_xinput_only_when_it_is_unambiguous():
    from nexus_play.controllers.backend_sdl import SdlBackend

    class Xi:
        def __init__(self, slots, ok=True):
            self.slots, self.ok, self.sent = slots, ok, []

        def present_slots(self):
            return self.slots

        def send_rumble(self, slot, low, high, ms):
            self.sent.append((slot, low, high, ms))
            return self.ok

        def stop_slot(self, slot):
            self.sent.append(("stop", slot))

    def make(devices, xi):
        backend = SdlBackend()
        backend._devices = {d.instance_id: d for d in devices}
        backend._xi = xi
        return backend

    one = pad(1, "xbox")
    backend = make([one], Xi([2]))
    result = backend._xinput_fallback(one, 0.5, 0.25, 800)
    assert result and result.method == "XInput" and backend._xi.sent == [(2, 0.5, 0.25, 800)]
    assert one.rumble_state == "yes"
    backend.stop_rumble(1)
    assert backend._xi.sent[-1] == ("stop", 2)
    assert make([one, pad(2, "xbox", guid="g2")], Xi([0]))._xinput_fallback(one, 1, 1, 100) is None
    assert make([one], Xi([0, 1]))._xinput_fallback(one, 1, 1, 100) is None       # duas portas: ambíguo
    assert make([one], Xi([]))._xinput_fallback(one, 1, 1, 100) is None
    ps = pad(3, "playstation", DS4_GUID)
    assert make([ps], Xi([0]))._xinput_fallback(ps, 1, 1, 100) is None           # só para Xbox
    assert make([one], Xi([0], ok=False))._xinput_fallback(one, 1, 1, 100) is None


def test_sdl_backend_without_ctypes_falls_back_to_pygame_and_reports_refusal():
    from nexus_play.controllers.backend_sdl import SdlBackend

    class FakePad:
        def __init__(self, accept):
            self.accept, self.calls, self.stopped = accept, [], 0

        def rumble(self, low, high, ms):
            self.calls.append((low, high, ms))
            return self.accept

        def stop_rumble(self):
            self.stopped += 1

    backend = SdlBackend()
    backend._devices = {1: pad(1, "generic", guid="g")}
    backend._controllers = {1: FakePad(True)}
    assert backend.rumble(1, 0.4, 0.2, 300).method == "SDL2 (pygame)"
    backend._controllers = {1: FakePad(False)}
    failed = backend.rumble(1, 0.4, 0.2, 300)
    assert not failed and "pygame recusou" in failed.detail and "não informa motores" in failed.reason
    assert backend.stop_rumble(1).ok and backend._controllers[1].stopped == 1
    assert not backend.rumble(99, 1, 1, 100).ok


# ============================================================================
# Diagnóstico do modo de teste
# ============================================================================
def test_diagnostic_session_checks_every_component():
    from nexus_play.controllers.diagnostics import TestSession, component_label
    session = TestSession(pad(1, "xbox"))
    assert session.progress() == (0, 24)                        # 24 obrigatórios (o botão central é opcional)
    assert not session.complete and len(session.missing()) == 24
    for i, button in enumerate(("a", "b", "x", "y", "dpup", "dpdown", "dpleft", "dpright", "leftshoulder",
                                "rightshoulder", "leftstick", "rightstick", "back", "start")):
        session.update(InputState(buttons={button}), now=session._started + i)
    session.update(InputState(axes={"lefttrigger": 0.5}))
    assert "lefttrigger" not in session.seen                    # meio gatilho não basta
    session.update(InputState(axes={"lefttrigger": 0.85, "righttrigger": 1.0}))
    for axis, value in (("leftx", -0.9), ("leftx", 0.9), ("lefty", -0.9), ("lefty", 0.9),
                        ("rightx", -0.9), ("rightx", 0.9), ("righty", -0.9), ("righty", 0.9)):
        session.update(InputState(axes={axis: value}))
    assert session.complete and session.progress() == (24, 24) and "guide" not in session.seen
    session.update(InputState(buttons={"guide"}))
    assert "guide" in session.seen
    assert component_label("leftx-", "xbox") == "Analógico esquerdo ←"
    assert component_label("righty+", "xbox") == "Analógico direito ↓"
    session.reset()
    assert session.progress() == (0, 24) and not session.log


def test_diagnostic_session_logs_events_and_tracks_extremes():
    from nexus_play.controllers.diagnostics import TestSession
    session = TestSession(pad(1, "playstation", DS4_GUID))
    t0 = session._started
    session.update(InputState(buttons={"a"}, axes={"righttrigger": 0.3}), now=t0 + 1)
    session.update(InputState(axes={"righttrigger": 0.9, "leftx": 0.2}), now=t0 + 2)
    session.update(InputState(axes={"leftx": 0.8, "lefty": 0.1}), now=t0 + 3)
    session.update(InputState(axes={"leftx": 0.0}), now=t0 + 4)
    texts = [e.text for e in session.take_new()]
    assert texts == ["✕ Cruz pressionado", "R2 pressionado", "✕ Cruz solto", "R2 solto (máximo 90%)",
                     "Analógico esquerdo → direita", "Analógico esquerdo voltou ao centro"]
    assert session.take_new() == []                             # só entrega o que é novo
    assert session.extremes["leftx"] == (0.0, 0.8) and session.trigger_peak["righttrigger"] == 0.9
    assert session.log[-1].seconds == pytest.approx(4.0)


def test_diagnostic_session_for_a_controller_without_standard_layout():
    from nexus_play.controllers.diagnostics import TestSession, component_label
    device = Device(5, "Volante", "", "generic", mapped=False, raw_buttons=3, raw_axes=2, raw_hats=1)
    session = TestSession(device)
    assert session.total == 3 + 4 + 4
    session.update(InputState(raw_buttons=[True, False, False], raw_axes=[1.0, -1.0], raw_hats=[(0, 1)]))
    assert {"raw:b0", "raw:a0+", "raw:a1-", "raw:h0:up"} <= session.seen
    assert session.progress() == (4, 11)
    assert component_label("raw:b2") == "Botão 3" and component_label("raw:a1-") == "Eixo 2 −"
    assert component_label("raw:h0:left") == "Direcional 1 ←"


def test_gamepad_view_marks_verified_components(qapp):
    from nexus_play.ui.widgets.gamepad_view import GamepadView
    view = GamepadView()
    view.set_verified({"a", "leftx-", "leftx+", "lefty-", "lefty+"})
    assert "leftring" in view.verified and "rightring" not in view.verified
    view.resize(520, 300)
    assert not view.grab().isNull()
    view.set_verified(())
    assert not view.verified


# ============================================================================
# Painel de vibração
# ============================================================================
def open_controllers_page(window, context, ui_sim, *devices):  # noqa: F811
    for device in devices:
        ui_sim.connect(device)
    context.controllers.start()
    window.navigate("controllers")
    return window.pages["controllers"]


def test_vibration_panel_runs_weak_strong_continuous_and_stops(window, context, ui_sim):
    page = open_controllers_page(window, context, ui_sim, pad(1, rumble_state="yes"))
    panel = page.vibration
    assert not panel.controls.isHidden() and not panel.stop_btn.isEnabled()
    assert "Vibração disponível" in panel.status_label.text()
    assert panel.test_weak().ok and ui_sim.rumbles[-1] == (1, 0.0, 0.7, 1500)
    assert panel.test_strong().ok and ui_sim.rumbles[-1] == (1, 0.7, 0.0, 1500)
    assert "aceito pelo driver" in panel.status_label.text()
    assert panel.stop_btn.isEnabled()
    assert panel.start().ok and ui_sim.rumbles[-1] == (1, 0.7, 0.7, svc_mod.MAX_RUMBLE_MS) and panel.continuous
    panel.intensity.setValue(30)                                # intensidade ao vivo
    assert ui_sim.rumbles[-1][1:3] == (0.3, 0.3)
    panel.stop()
    assert ui_sim.stops[-1] == 1 and not panel.continuous and not context.controllers.is_rumbling(1)
    assert panel.status_label.text() == "Vibração interrompida."
    panel.intensity.setValue(0)
    count = len(ui_sim.rumbles)
    assert panel.test_strong() is None and len(ui_sim.rumbles) == count
    assert "0%" in panel.status_label.text()


def test_vibration_panel_intensity_zero_stops_continuous(window, context, ui_sim):
    page = open_controllers_page(window, context, ui_sim, pad(1, rumble_state="yes"))
    panel = page.vibration
    panel.start()
    panel.intensity.setValue(0)
    assert not panel.continuous and not context.controllers.is_rumbling(1)


def test_vibration_panel_does_not_promise_what_the_driver_denies(window, context, ui_sim):
    note = "Este controle não informa motores de vibração."
    page = open_controllers_page(window, context, ui_sim,
                                 pad(1, "generic", guid="g", rumble_state="no", rumble_note=note))
    panel = page.vibration
    assert panel.controls.isHidden()                            # nada de botões que enganam
    assert "Sem vibração" in panel.status_label.text() and not panel.detail_label.isHidden()
    assert panel.detail_label.text() == note
    assert "Sem vibração" in page.device_rows[1].description_label.text()


def test_vibration_panel_shows_the_real_reason_on_refusal(window, context, ui_sim):
    page = open_controllers_page(window, context, ui_sim, pad(1, "xbox", rumble_state="unknown"))
    panel = page.vibration
    assert "não informa se tem motores" in panel.status_label.text()
    ui_sim.refuse = RumbleResult(False, "SDL2", "Texto da causa", "That operation is not supported")
    assert not panel.test_weak().ok
    assert panel.status_label.text() == "A vibração não foi aceita pelo controle."
    assert panel.detail_label.text() == "Texto da causa" and not panel.detail_label.isHidden()
    assert "That operation is not supported" in panel.technical_label.text()
    assert "Controle não aceitou" not in panel.detail_label.text()          # nada de mensagem genérica
    ui_sim.refuse = None
    assert panel.test_weak().ok and panel.detail_label.isHidden()           # volta a funcionar


def test_extended_mode_option_only_for_playstation_over_bluetooth(window, context, ui_sim, monkeypatch):
    from nexus_play.ui.dialogs import confirm
    page = open_controllers_page(
        window, context, ui_sim,
        pad(1, "playstation", DS4_GUID, name="DualSense", connection="bluetooth", rumble_state="no",
            rumble_note="explicação do Bluetooth"))
    panel = page.vibration
    assert not panel.extended_row.isHidden() and "desativado" in panel.extended_label.text()
    assert panel.controls.isHidden() and panel.detail_label.text() == "explicação do Bluetooth"
    asked = []
    monkeypatch.setattr(confirm, "ask", lambda *a, **k: asked.append(a[1]) or False)
    assert panel.toggle_extended() is False                     # recusou: nada muda
    assert "Ativar o modo estendido" in asked[0] and context.controllers.ps_bluetooth_extended is False
    monkeypatch.setattr(confirm, "ask", lambda *a, **k: True)
    assert panel.toggle_extended() is True
    assert context.controllers.ps_bluetooth_extended is True
    assert context.settings.get("controllers.ps_bluetooth_rumble") is True
    assert panel.extended_btn.text() == "Desativar modo estendido"
    assert panel.toggle_extended() is True                      # desligar não pede confirmação
    assert context.controllers.ps_bluetooth_extended is False
    assert context.settings.get("controllers.ps_bluetooth_rumble") is False


def test_extended_option_hidden_for_other_controllers(window, context, ui_sim):
    page = open_controllers_page(window, context, ui_sim, pad(1, "xbox", rumble_state="yes"))
    assert page.vibration.extended_row.isHidden()


# ============================================================================
# Modo de teste
# ============================================================================
def test_test_mode_needs_a_connected_controller(window, context, ui_sim):
    page = open_controllers_page(window, context, ui_sim)
    assert page.enter_test_mode() is False
    assert not page.test_mode and not context.controllers.exclusive


def test_test_mode_activation_changes_the_screen_and_reserves_the_controller(window, context, ui_sim):
    page = open_controllers_page(window, context, ui_sim, pad(1, rumble_state="yes"))
    assert not page.activate_btn.isHidden() and page.exit_btn.isHidden() and page.mode_banner.isHidden()
    assert page.enter_test_mode() and page.test_mode and context.controllers.exclusive
    assert page.activate_btn.isHidden() and not page.exit_btn.isHidden() and not page.mode_banner.isHidden()
    assert not page.test_extras.isHidden() and page.profiles_section.isHidden() and page.nav_section.isHidden()
    assert "MODO DE TESTE ATIVO" in page.mode_banner.title.text()
    assert page.exit_btn.text() == "SAIR DO MODO DE TESTE"
    assert page.session is not None and page.checklist.counter.text() == "0 de 24"
    page.exit_test_mode()
    assert not page.test_mode and not context.controllers.exclusive
    assert page.exit_btn.isHidden() and not page.activate_btn.isHidden() and not page.profiles_section.isHidden()


def test_test_mode_blocks_every_controller_command(window, context, ui_sim):
    page = open_controllers_page(window, context, ui_sim, pad(1, rumble_state="yes"))
    actions = []
    context.controllers.action.connect(lambda a, i: actions.append(a))
    page.enter_test_mode()
    for button in ("a", "b", "x", "y", "start", "back", "dpup", "dpdown", "dpleft", "dpright",
                   "leftshoulder", "rightshoulder", "leftstick", "rightstick"):
        ui_sim.press(1, button)
        context.controllers.tick()
        ui_sim.release(1)
        context.controllers.tick()
    ui_sim.set_axis(1, "leftx", 1.0)
    ui_sim.set_axis(1, "righty", 1.0)
    context.controllers.tick()
    assert actions == []
    assert not window.gamepad.handle_action("accept") and not window.gamepad.handle_action("next_page")
    assert window.current_page_id == "controllers" and page.test_mode      # nada saiu do modo
    assert not page.exit_btn.isHidden()


def test_test_mode_shows_raw_input_even_with_a_profile(window, context, ui_sim):
    profile = context.profiles.save(Profile(name="Trocado", mappings={"a": "b", "b": "a"}))
    ui_sim.connect(pad(1))
    context.controllers.start()
    context.profiles.set_controller_profile(context.controllers.device(1), profile.id)
    context.controllers.notify_profiles_changed()
    window.navigate("controllers")
    page = window.pages["controllers"]
    page.enter_test_mode()
    ui_sim.press(1, "a")
    context.controllers.tick()
    assert page.gamepad_view.pressed("a") and not page.gamepad_view.pressed("b")      # sem trocas
    assert "a" in page.session.seen
    page.exit_test_mode()
    assert context.profiles.get(profile.id).mappings == {"a": "b", "b": "a"}          # perfil intacto
    assert context.controllers.profile_for(1).name == "Trocado"


def test_test_mode_tracks_components_and_logs_events(window, context, ui_sim):
    page = open_controllers_page(window, context, ui_sim, pad(1, "playstation", DS4_GUID))
    page.enter_test_mode()
    ui_sim.press(1, "a", "dpleft")
    ui_sim.set_axis(1, "lefttrigger", 0.9)
    ui_sim.set_axis(1, "rightx", 0.95)
    context.controllers.tick()
    assert page.checklist.is_done("a") and page.checklist.is_done("dpleft")
    assert page.checklist.is_done("lefttrigger") and page.checklist.is_done("rightx+")
    assert not page.checklist.is_done("b")
    assert page.checklist.counter.text() == "4 de 24"
    texts = page.event_log.texts()
    assert any("✕ Cruz pressionado" in t for t in texts) and any("Direcional ←" in t for t in texts)
    assert {"a", "dpleft"} <= page.gamepad_view.verified
    ui_sim.release(1)
    ui_sim.set_axis(1, "lefttrigger", 0.0)
    context.controllers.tick()
    assert page.checklist.is_done("a")                         # continua verificado depois de soltar
    page.reset_test()
    assert page.checklist.counter.text() == "0 de 24" and page.event_log.texts() == []
    assert not page.gamepad_view.verified


def test_only_the_mouse_can_leave_the_test_mode(window, context, ui_sim, qtbot):
    page = open_controllers_page(window, context, ui_sim, pad(1, rumble_state="yes"))
    page.enter_test_mode()
    button = page.exit_btn
    assert button.focusPolicy() == Qt.FocusPolicy.NoFocus
    # nenhuma tecla (nem Enter, Espaço ou Esc) encerra o modo
    for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space, Qt.Key.Key_Escape, Qt.Key.Key_Tab):
        qtbot.keyClick(button, key)
    # nem chamadas programáticas de clique
    button.click()
    button.animateClick()
    qtbot.wait(150)
    # nem o botão direito, nem soltar fora do botão
    qtbot.mouseClick(button, Qt.MouseButton.RightButton)
    qtbot.mousePress(button, Qt.MouseButton.LeftButton)
    qtbot.mouseRelease(button, Qt.MouseButton.LeftButton, pos=QPoint(-30, -30))
    assert page.test_mode and context.controllers.exclusive
    # só o clique do mouse
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    assert not page.test_mode and not context.controllers.exclusive


def test_leaving_the_test_mode_releases_everything(window, context, ui_sim, qtbot):
    page = open_controllers_page(window, context, ui_sim, pad(1, rumble_state="yes"))
    actions = []
    context.controllers.action.connect(lambda a, i: actions.append(a))
    page.enter_test_mode()
    page.vibration.start()
    assert context.controllers.is_rumbling(1)
    ui_sim.press(1, "a")
    context.controllers.tick()
    assert page.session.seen
    qtbot.mouseClick(page.exit_btn, Qt.MouseButton.LeftButton)
    assert not context.controllers.is_rumbling(1) and ui_sim.stops[-1] == 1         # vibração parada
    assert page.session is None and page.event_log.texts() == [] and not page.gamepad_view.verified
    assert not page.vibration.continuous and not context.controllers.exclusive
    ui_sim.release(1)
    context.controllers.tick()
    actions.clear()
    ui_sim.press(1, "a")
    context.controllers.tick()
    assert actions == ["accept"]                                # a navegação voltou ao normal
    qtbot.wait(250)                                             # deixa o clique do foco terminar


def test_disconnecting_during_the_test_suspends_it_safely(window, context, ui_sim):
    page = open_controllers_page(window, context, ui_sim, pad(1, rumble_state="yes"))
    page.enter_test_mode()
    page.vibration.start()
    ui_sim.press(1, "a")
    context.controllers.tick()
    ui_sim.disconnect(1)
    context.controllers.tick()
    assert page.test_mode and page._waiting and context.controllers.exclusive      # segue ativo, aguardando
    assert not context.controllers.is_rumbling(1)                                  # vibração interrompida
    assert "desconectado" in page.mode_banner.text.text() and not page.exit_btn.isHidden()
    assert "Aguardando" in page.test_device_label.text() and not page.test_card.isHidden()
    ui_sim.connect(pad(2, rumble_state="yes"))                 # volta (mesmo controle, nova instância)
    context.controllers.tick()
    assert not page._waiting and "a" in page.session.seen      # retoma sem perder o progresso
    assert "reservado" in page.mode_banner.text.text()


def test_another_controller_can_be_tested_in_the_mode(window, context, ui_sim):
    page = open_controllers_page(window, context, ui_sim, pad(1, guid="g1", name="Um"),
                                 pad(2, "playstation", DS4_GUID, name="Dois"))
    page.enter_test_mode()
    ui_sim.press(1, "a")
    context.controllers.tick()
    assert "a" in page.session.seen
    page.select_device(2)
    assert page.session.device.instance_id == 2 and page.session.progress() == (0, 24)
    assert page.gamepad_view.controller_type == "playstation"


def test_leaving_the_page_ends_the_mode(window, context, ui_sim):
    page = open_controllers_page(window, context, ui_sim, pad(1, rumble_state="yes"))
    page.enter_test_mode()
    page.vibration.start()
    window.navigate("library")
    assert not page.test_mode and not context.controllers.exclusive
    assert not context.controllers.is_rumbling(1)


def test_test_mode_works_with_a_controller_without_standard_layout(window, context, ui_sim):
    page = open_controllers_page(window, context, ui_sim,
                                 Device(7, "Volante", "", "generic", mapped=False, raw_buttons=4, raw_axes=2))
    page.enter_test_mode()
    ui_sim.set_raw(7, 1, True)
    context.controllers.tick()
    assert "raw:b1" in page.session.seen and page.checklist.counter.text() == "1 de 8"
    assert page.session.mapped is False


def test_test_mode_does_not_duplicate_devices(window, context, ui_sim):
    page = open_controllers_page(window, context, ui_sim, pad(1, rumble_state="yes"))
    page.enter_test_mode()
    page.refresh_devices()
    page.refresh_devices()
    assert list(page.device_rows) == [1] and len(context.controllers.devices()) == 1


def test_mouse_only_button_unit(qtbot):
    from nexus_play.ui.widgets.common import MouseOnlyButton
    button = MouseOnlyButton("Sair")
    qtbot.addWidget(button)
    button.show()
    clicks = []
    button.mouse_clicked.connect(lambda: clicks.append(1))
    button.clicked.connect(lambda: clicks.append("clicked"))
    qtbot.keyClick(button, Qt.Key.Key_Space)
    qtbot.mouseClick(button, Qt.MouseButton.MiddleButton)
    assert clicks == []
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    assert clicks.count(1) == 1
