"""Etapa 7 — controles: identificação, perfis, mapeamento, exportação,
serviço com dispositivo simulado, navegação e interface."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QPushButton

from nexus_play.controllers import service as svc_mod
from nexus_play.controllers.backends import BackendUnavailable, SimulatedBackend
from nexus_play.controllers.inputs import MAPPABLE, Device, InputState, classify, input_label, parse_guid
from nexus_play.controllers.profiles import (
    DEFAULT_PROFILE, Profile, ProfileError, ProfileRepository, apply_deadzone, describe_mappings,
    export_retroarch_remap, process, validate,
)
from nexus_play.controllers.service import ControllerService
from nexus_play.controllers.xinput import XINPUT_GAMEPAD, gamepad_to_state

XBOX_GUID = "030000005e0400008e02000000007200"     # 045E:028E (Xbox 360)
DS4_GUID = "030000004c050000cc09000000006800"      # 054C:09CC (DualShock 4)
SWITCH_GUID = "030000007e0500000920000000006800"   # 057E:2009 (Switch Pro)


def pad(instance_id=1, kind="xbox", guid=XBOX_GUID, **kw) -> Device:
    return Device(instance_id, kw.pop("name", "Controle de teste"), guid, kind, **kw)


# ------------------------------------------------------------ identificação
def test_parse_guid_reads_vendor_and_product():
    assert parse_guid(XBOX_GUID) == (0x045E, 0x028E)
    assert parse_guid(DS4_GUID) == (0x054C, 0x09CC)
    assert parse_guid("abc") == (None, None)
    assert parse_guid("zz" * 16) == (None, None)
    # GUID sem vendor/product (bytes 2-3 preenchidos com o nome)
    assert parse_guid("78696e70757401000000000000000000") == (None, None)


@pytest.mark.parametrize("name,guid,expected", [
    ("Qualquer", XBOX_GUID, "xbox"),
    ("Wireless Controller", DS4_GUID, "playstation"),
    ("Pro Controller", SWITCH_GUID, "switch"),
    ("DualSense Wireless Controller", "", "playstation"),
    ("XInput Controller #1", "", "xbox"),
    ("Nintendo Switch Pro Controller", "", "switch"),
    ("USB Gamepad", "03000000790000000600000000000000", "generic"),
])
def test_classify(name, guid, expected):
    assert classify(name, guid) == expected


def test_input_labels_follow_the_model():
    assert input_label("a", "xbox") == "A"
    assert input_label("a", "playstation").startswith("✕")
    assert input_label("a", "switch") == "B"        # posição de baixo no Switch
    assert input_label("lefttrigger", "playstation") == "L2"
    assert input_label("none") == "Desativado"
    assert input_label("dpup", "xbox") == "Direcional ↑"


def test_xinput_conversion():
    raw = XINPUT_GAMEPAD(0x1000 | 0x0001 | 0x0200, 255, 0, 32767, 32767, -32768, 0)
    state = gamepad_to_state(raw)
    assert state.buttons == {"a", "dpup", "rightshoulder"}
    assert state.axes["leftx"] == 1.0
    assert state.axes["lefty"] == -1.0      # XInput: para cima = positivo; padrão: para baixo = +1
    assert state.axes["rightx"] == -1.0
    assert state.axes["lefttrigger"] == 1.0 and state.axes["righttrigger"] == 0.0


# ------------------------------------------------------------ processamento
def test_deadzone_is_radial_and_rescaled():
    assert apply_deadzone(0.1, 0.1, 0.15) == (0.0, 0.0)
    x, y = apply_deadzone(1.0, 0.0, 0.2)
    assert x == pytest.approx(1.0) and y == 0.0
    x, _ = apply_deadzone(0.6, 0.0, 0.2)
    assert x == pytest.approx(0.5)
    assert apply_deadzone(0.0, 0.0, 0.0) == (0.0, 0.0)


def test_process_applies_mapping_triggers_and_inversion():
    profile = Profile(name="P", mappings={"a": "b", "b": "a", "x": "none"}, trigger_threshold=0.3,
                      invert_y=True, deadzone_right=0.0)
    state = InputState(buttons={"a", "x", "guide"},
                       axes={"lefttrigger": 0.2, "righttrigger": 0.8, "righty": 0.5, "rightx": 0.0})
    out = process(state, profile)
    assert out.buttons == {"b", "guide", "righttrigger"}
    assert out.axes["lefttrigger"] == 0.0
    assert out.axes["righttrigger"] == pytest.approx(0.8)
    assert out.axes["righty"] == pytest.approx(-0.5)


def test_trigger_mapped_to_button_and_button_to_trigger():
    profile = Profile(name="P", mappings={"righttrigger": "a", "y": "lefttrigger"})
    out = process(InputState(buttons={"y"}, axes={"righttrigger": 1.0}), profile)
    assert out.buttons == {"a", "lefttrigger"}
    assert out.axes["lefttrigger"] == 1.0 and out.axes["righttrigger"] == 0.0


def test_validate_normalizes_and_rejects():
    p = validate(Profile(name="  Meu   perfil ", mappings={"a": "a", "b": "x"}))
    assert p.name == "Meu perfil" and p.mappings == {"b": "x"}
    for bad, message in [
        (Profile(name=""), "nome"),
        (Profile(name="x" * 61), "60"),
        (Profile(name="P", deadzone_left=0.95), "Zona morta"),
        (Profile(name="P", trigger_threshold=-0.1), "gatilhos"),
        (Profile(name="P", controller_type="ps9"), "Tipo"),
        (Profile(name="P", mappings={"guide": "a"}), "desconhecida"),
        (Profile(name="P", mappings={"a": "voar"}), "desconhecida"),
    ]:
        with pytest.raises(ProfileError, match=message):
            validate(bad)


# ---------------------------------------------------------------- RetroArch
def _remap(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        if line and not line.startswith("#"):
            key, value = line.split(" = ")
            out[key] = value.strip('"')
    return out


def test_retroarch_export_identity():
    values = _remap(export_retroarch_remap(DEFAULT_PROFILE))
    assert values["input_player1_btn_b"] == "0"      # botão de baixo = B do RetroPad
    assert values["input_player1_btn_a"] == "8"
    assert values["input_player1_btn_start"] == "3"
    assert values["input_player1_btn_r3"] == "15"
    assert values["input_libretro_device_p1"] == "1"
    assert sum(1 for k in values if "_btn_" in k) == 16


def test_retroarch_export_swaps_and_disables():
    profile = Profile(name="Luta", mappings={"a": "b", "b": "a", "back": "none"})
    values = _remap(export_retroarch_remap(profile, player=2))
    assert values["input_player2_btn_b"] == "8"       # baixo agora age como A
    assert values["input_player2_btn_a"] == "0"
    assert values["input_player2_btn_select"] == "-1"
    assert values["input_remap_port_p2"] == "1"
    with pytest.raises(ProfileError):
        export_retroarch_remap(profile, player=0)


# --------------------------------------------------------------- repositório
def test_repository_crud_and_mappings(database):
    repo = ProfileRepository(database)
    saved = repo.save(Profile(name="Luta", controller_type="playstation", deadzone_left=0.25,
                              mappings={"a": "b", "b": "a", "x": "x"}))
    assert saved.id and saved.mappings == {"a": "b", "b": "a"}
    assert repo.get_by_name("LUTA").id == saved.id
    with pytest.raises(ProfileError, match="Já existe"):
        repo.save(Profile(name="luta"))
    saved.mappings = {"y": "none"}
    saved.invert_y = True
    updated = repo.save(saved)
    assert updated.mappings == {"y": "none"} and updated.invert_y
    rows = database.query_all("SELECT * FROM controller_mappings WHERE profile_id = ?", (saved.id,))
    assert len(rows) == 1
    assert [p.name for p in repo.list()] == ["Luta"]
    repo.delete(saved.id)
    assert repo.list() == [] and repo.get(saved.id) is None
    assert database.query_all("SELECT * FROM controller_mappings") == []


def test_game_and_controller_associations(context):
    repo = context.profiles
    game = context.library.save_game(_game_payload())
    profile = repo.save(Profile(name="Corrida"))
    repo.set_game_profile(game.id, profile.id)
    assert repo.game_profile(game.id).name == "Corrida"
    device = pad()
    repo.set_controller_profile(device, profile.id)
    assert repo.controller_profile(XBOX_GUID).id == profile.id
    assert repo.usage(profile.id) == (1, 1)
    with pytest.raises(ProfileError):
        repo.set_game_profile(game.id, 9999)
    repo.delete(profile.id)       # associações voltam ao padrão
    assert repo.game_profile(game.id) is None
    assert repo.controller_profile(XBOX_GUID) is None
    assert repo.known(XBOX_GUID).default_profile_id is None
    repo.set_game_profile(game.id, None)


def _game_payload():
    from nexus_play.core.models import Game
    return Game(title="Jogo de teste", launch_type="url", launch_target="https://example.com/jogo")


# --------------------------------------------------------------------- serviço
@pytest.fixture
def sim():
    return SimulatedBackend()


@pytest.fixture
def service(qapp, database, sim):
    s = ControllerService(ProfileRepository(database), backend_factory=lambda: [sim])
    yield s
    s.stop()


def test_service_detects_hot_plug(service, sim, qtbot):
    sim.connect(pad(1))
    assert service.start() and service.available
    assert [d.instance_id for d in service.devices()] == [1]
    assert service.profiles.known(XBOX_GUID).name == "Controle de teste"
    with qtbot.waitSignal(service.device_added):
        sim.connect(pad(2, "playstation", DS4_GUID))
        service.tick()
    with qtbot.waitSignal(service.device_removed):
        sim.disconnect(1)
        service.tick()
    assert [d.instance_id for d in service.devices()] == [2]


def test_service_falls_back_and_reports_errors(qapp, database):
    broken, good = SimulatedBackend(), SimulatedBackend()
    broken.fail_open = True
    s = ControllerService(ProfileRepository(database), backend_factory=lambda: [broken, good])
    assert s.start() and s.backend is good
    s.stop()
    nothing = SimulatedBackend()
    nothing.fail_open = True
    s2 = ControllerService(ProfileRepository(database), backend_factory=lambda: [nothing])
    assert not s2.start() and not s2.available and "falha" in s2.error


def test_default_backends_never_crash_the_app(qapp, database, monkeypatch):
    class Boom(SimulatedBackend):
        def open(self):
            raise OSError("DLL quebrada")
    monkeypatch.setattr(svc_mod, "default_backends", lambda **_kw: [Boom()])
    s = ControllerService(ProfileRepository(database))
    assert s.start() is False and "DLL" in s.error


def test_pressed_and_actions(service, sim):
    sim.connect(pad(1))
    service.start()
    pressed, actions = [], []
    service.pressed.connect(lambda i, s: pressed.append(s))
    service.action.connect(lambda a, i: actions.append(a))
    sim.press(1, "a")
    service.tick()
    service.tick()           # segurar não repete ações de botão
    sim.release(1)
    sim.set_axis(1, "righttrigger", 0.9)
    service.tick()
    assert pressed == ["a", "righttrigger"]
    assert actions == ["accept"]
    for button, expected in (("b", "back"), ("x", "details"), ("y", "search"), ("start", "play"),
                             ("leftshoulder", "prev_page"), ("rightshoulder", "next_page")):
        actions.clear()
        sim.press(1, button)
        service.tick()
        sim.release(1)
        service.tick()
        assert actions == [expected]


def test_direction_repeat_and_stick(service, sim, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(svc_mod.time, "monotonic", lambda: clock[0])
    sim.connect(pad(1))
    service.start()
    actions = []
    service.action.connect(lambda a, i: actions.append(a))
    sim.press(1, "dpdown")
    service.tick()
    clock[0] += 0.2
    service.tick()
    assert actions == ["down"]
    clock[0] += 0.25           # passou o atraso inicial
    service.tick()
    clock[0] += 0.12
    service.tick()
    assert actions == ["down", "down", "down"]
    sim.release(1)
    service.tick()
    actions.clear()
    sim.set_axis(1, "leftx", -0.9)
    service.tick()
    sim.set_axis(1, "leftx", 0.1)       # dentro da zona morta
    service.tick()
    sim.set_axis(1, "lefty", -0.8)
    service.tick()
    assert actions == ["left", "up"]


def test_profile_changes_navigation_buttons(service, sim):
    sim.connect(pad(1))
    service.start()
    profile = service.profiles.save(Profile(name="Japonês", mappings={"a": "b", "b": "a"}))
    service.profiles.set_controller_profile(service.device(1), profile.id)
    service.notify_profiles_changed()
    assert service.profile_for(1).name == "Japonês"
    actions = []
    service.action.connect(lambda a, i: actions.append(a))
    sim.press(1, "a")
    service.tick()
    assert actions == ["back"]


def test_scroll_and_unmapped_devices(service, sim):
    sim.connect(pad(1))
    sim.connect(Device(5, "Volante USB", "", "generic", mapped=False, raw_buttons=12, raw_axes=3, raw_hats=1))
    service.start()
    scrolls, actions, changed = [], [], []
    service.scroll.connect(scrolls.append)
    service.action.connect(lambda a, i: actions.append((a, i)))
    service.input_changed.connect(changed.append)
    sim.set_axis(1, "righty", 0.8)
    sim.set_raw(5, 3, True)
    service.tick()
    assert scrolls and scrolls[0] > 0
    assert all(i == 1 for _, i in actions)       # controle sem layout não navega
    assert service.state(5).raw_buttons[3] is True
    assert 5 in changed


def test_navigation_can_be_disabled(service, sim):
    sim.connect(pad(1))
    service.start()
    service.navigation_enabled = False
    actions = []
    service.action.connect(lambda a, i: actions.append(a))
    sim.press(1, "a")
    service.tick()
    assert actions == []


def test_pause_while_game_runs_releases_controllers(service, sim, qtbot):
    from PySide6.QtCore import QObject, Signal

    class Sessions(QObject):
        session_started = Signal(int)
        session_ended = Signal(int, int, str)
        running = set()

        def running_game_ids(self):
            return self.running

    sessions = Sessions()
    service.attach_sessions(sessions)
    sim.connect(pad(1))
    service.start()
    sessions.running = {7}
    sessions.session_started.emit(7)
    assert service.paused and not service.available and sim.closed == 1
    assert service.devices() == []
    sessions.running = set()
    sessions.session_ended.emit(7, 60, "normal")
    assert not service.paused and service.available
    assert [d.instance_id for d in service.devices()] == [1]


def test_rumble_and_feedback(service, sim):
    sim.connect(pad(1, rumble_state="yes"))
    sim.connect(pad(2, guid="x2", rumble_state="no", rumble_note="sem motores"))
    service.start()
    assert service.rumble(1) and not service.rumble(2) and not service.rumble(99)
    assert service.rumble(2).reason == "sem motores"
    assert service.rumble(99).reason == "O controle não está mais conectado."
    service.feedback(1)
    service.feedback(2)            # sem vibração: nem tenta
    assert len(sim.rumbles) == 2
    profile = service.profiles.save(Profile(name="Sem vibração", vibration=False))
    service.profiles.set_controller_profile(service.device(1), profile.id)
    service.reload_profiles()
    service.feedback(1)
    assert len(sim.rumbles) == 2


def test_fast_polling_only_when_needed(service, sim):
    service.start()
    assert service._timer.interval() == svc_mod.SLOW_MS
    service.set_fast("teste", True)
    assert service._timer.interval() == svc_mod.FAST_MS
    service.set_fast("teste", False)
    assert service._timer.interval() == svc_mod.SLOW_MS


# ------------------------------------------------------------------ interface
@pytest.fixture
def window(qtbot, qapp, context):
    from nexus_play.ui.main_window import MainWindow
    win = MainWindow(context)
    qtbot.addWidget(win)
    win.resize(1200, 800)
    win.show()
    qtbot.waitExposed(win)
    yield win
    context.controllers.stop()


@pytest.fixture
def ui_sim(context, monkeypatch):
    backend = SimulatedBackend()
    context.controllers._factory = lambda: [backend]
    return backend


def test_controllers_page_lists_and_tests_devices(window, context, ui_sim):
    context.settings.set("controllers.navigation", False)   # o botão A não deve clicar em nada aqui
    ui_sim.connect(pad(1, "playstation", DS4_GUID, name="DualShock 4", rumble_state="yes", battery="low",
                       connection="usb"))
    ui_sim.connect(Device(2, "Volante", "", "generic", mapped=False, raw_buttons=8))
    context.controllers.start()
    window.navigate("controllers")
    page = window.pages["controllers"]
    assert set(page.device_rows) == {1, 2}
    assert "PlayStation" in page.device_rows[1].description_label.text()
    assert "Bateria fraca" in page.device_rows[1].description_label.text()
    assert "USB" in page.device_rows[1].description_label.text()
    assert "Vibração disponível" in page.device_rows[1].description_label.text()
    assert page.device_rows[2].profile_combo is None
    ui_sim.press(1, "a")
    context.controllers.tick()
    assert "Cruz" in page.pressed_label.text()
    assert page.gamepad_view.pressed("a")
    assert page.vibration.test_strong().ok and ui_sim.rumbles
    page.select_device(2)
    assert not page.gamepad_view.mapped
    ui_sim.disconnect(1)
    ui_sim.disconnect(2)
    context.controllers.tick()
    assert page.device_rows == {} and not page.test_card.isVisible()
    assert "Nenhum controle" in page.status_label.text()


def test_controllers_page_status_when_unavailable(window, context):
    broken = SimulatedBackend()
    broken.fail_open = True
    context.controllers._factory = lambda: [broken]
    context.controllers.start()
    window.navigate("controllers")
    assert "Não foi possível" in window.pages["controllers"].status_label.text()


def test_profile_dialog_create_edit_and_capture(window, context, ui_sim, qtbot):
    ui_sim.connect(pad(1))
    context.controllers.start()
    window.navigate("controllers")
    page = window.pages["controllers"]
    dialog = page.new_profile(show=False)
    assert not dialog.try_save()                    # nome vazio
    assert "nome" in dialog.error_label.text()
    dialog.name_edit.setText("Plataforma")
    dialog.dz_left.set_value(0.3)
    dialog.invert_check.setChecked(True)
    dialog.set_mapping("a", "b")
    dialog.set_mapping("back", "none")
    # Detectar botão: pressionar no controle seleciona a linha
    dialog.toggle_capture()
    assert not context.controllers.navigation_enabled
    ui_sim.press(1, "rightshoulder")
    context.controllers.tick()
    assert "RB" in dialog.capture_label.text()
    assert context.controllers.navigation_enabled
    assert dialog.try_save()
    saved = context.profiles.get_by_name("Plataforma")
    assert saved.mappings == {"a": "b", "back": "none"} and saved.deadzone_left == 0.3 and saved.invert_y
    context.controllers.notify_profiles_changed()
    assert saved.id in page.profile_rows
    edit = page.edit_profile(saved.id, show=False)
    assert edit.combos["a"].currentData() == "b"
    edit.reset_mappings()
    assert edit.try_save()
    assert context.profiles.get(saved.id).mappings == {}


def test_assign_profile_to_controller_from_page(window, context, ui_sim):
    profile = context.profiles.save(Profile(name="Corrida"))
    ui_sim.connect(pad(1))
    context.controllers.start()
    window.navigate("controllers")
    page = window.pages["controllers"]
    combo = page.device_rows[1].profile_combo
    combo.setCurrentIndex(combo.findData(profile.id))
    assert context.controllers.profile_for(1).name == "Corrida"
    assert context.profiles.controller_profile(XBOX_GUID).id == profile.id


def test_export_and_remove_profile(window, context, tmp_path):
    profile = context.profiles.save(Profile(name="Luta", mappings={"a": "b"}))
    window.navigate("controllers")
    page = window.pages["controllers"]
    target = tmp_path / "luta"
    assert page.export_profile(profile.id, str(target))
    text = (tmp_path / "luta.rmp").read_text(encoding="utf-8")
    assert 'input_player1_btn_b = "8"' in text
    assert page.remove_profile(profile.id, ask=False)
    assert context.profiles.list() == [] and page.profile_rows == {}


def test_game_page_profile_association_and_play_note(window, context):
    profile = context.profiles.save(Profile(name="Luta", mappings={"a": "b"}))
    game = context.library.save_game(_game_payload())
    window.show_game(game.id)
    details = window.pages["details"]
    assert details.profile_combo.isEnabled()
    details.profile_combo.setCurrentIndex(details.profile_combo.findData(profile.id))
    assert context.profiles.game_profile(game.id).id == profile.id
    assert "Botões trocados" in details.profile_info.text()
    note = window._profile_note(game.id)
    assert "Perfil de controle: Luta" in note and "→" in note


# ---------------------------------------------------------------- navegação
def test_pick_neighbor_spatial():
    from PySide6.QtCore import QRect

    from nexus_play.ui.gamepad_nav import pick_neighbor
    cur = QRect(100, 100, 50, 30)
    a, b, c, d = object(), object(), object(), object()
    candidates = [(a, QRect(100, 200, 50, 30)), (b, QRect(400, 140, 50, 30)),
                  (c, QRect(200, 100, 50, 30)), (d, QRect(0, 100, 50, 30))]
    assert pick_neighbor(cur, candidates, "down") is a
    assert pick_neighbor(cur, candidates, "right") is c
    assert pick_neighbor(cur, candidates, "left") is d
    assert pick_neighbor(cur, candidates, "up") is None


def _activate(window, qtbot):
    window.activateWindow()
    qtbot.waitUntil(lambda: QApplication.activeWindow() is window, timeout=2000)


def test_navigation_moves_focus_and_clicks(window, qtbot):
    _activate(window, qtbot)
    nav = window.gamepad
    window.navigate("settings")
    assert nav.handle_action("down")            # sem foco: escolhe o primeiro elemento
    first = QApplication.focusWidget()
    assert first is not None and first.window() is window
    moved = nav.handle_action("down")
    assert moved and QApplication.focusWidget() is not first
    qtbot.waitUntil(lambda: nav._ring is not None and nav._ring.isVisible(), timeout=2000)
    clicked = []
    btn = next(b for b in window.pages["settings"].findChildren(QPushButton) if b.isVisible())
    btn.clicked.disconnect()
    btn.clicked.connect(lambda: clicked.append(True))
    btn.setFocus()
    assert nav.handle_action("accept")
    qtbot.waitUntil(lambda: bool(clicked), timeout=2000)
    qtbot.mouseClick(window.sidebar.button("home"), Qt.MouseButton.LeftButton)
    assert not nav._ring.isVisible()            # mouse esconde o contorno


def test_navigation_pages_search_and_back(window, qtbot):
    _activate(window, qtbot)
    nav = window.gamepad
    window.navigate("home")
    assert nav.handle_action("next_page") and window.current_page_id == "library"
    assert nav.handle_action("prev_page") and window.current_page_id == "home"
    assert nav.handle_action("prev_page") and window.current_page_id == "settings"
    assert nav.handle_action("search") and window.current_page_id == "library"
    assert QApplication.focusWidget() is window.pages["library"].search_edit
    assert nav.handle_action("back") and window.current_page_id == "settings"


def test_navigation_opens_game_from_grid(window, context, qtbot):
    _activate(window, qtbot)
    game = context.library.save_game(_game_payload())
    window.navigate("library")
    nav = window.gamepad
    library = window.pages["library"]
    from PySide6.QtWidgets import QAbstractItemView
    view = next(v for v in library.findChildren(QAbstractItemView) if v.objectName() in ("GameGrid", "GameTable")
                and v.isVisible())
    qtbot.waitUntil(lambda: view.model().rowCount() > 0, timeout=3000)
    view.setFocus()
    nav.handle_action("down")
    assert view.currentIndex().isValid()
    assert nav.handle_action("accept")
    assert window.current_page_id == "details" and window.pages["details"].game.id == game.id


def test_navigation_ignored_when_disabled_or_inactive(window, context, qtbot):
    _activate(window, qtbot)
    context.settings.set("controllers.navigation", False)
    assert not context.controllers.navigation_enabled
    assert not window.gamepad.handle_action("next_page")
    context.settings.set("controllers.navigation", True)
    assert window.gamepad.handle_action("next_page")


def test_all_mappable_inputs_have_labels():
    for kind in ("xbox", "playstation", "switch", "generic"):
        for name in MAPPABLE:
            assert input_label(name, kind) != name
    assert describe_mappings(Profile(name="P", mappings={"a": "b"}), "xbox") == ["A → B"]
    with pytest.raises(BackendUnavailable):
        s = SimulatedBackend()
        s.fail_open = True
        s.open()


def test_closed_window_leaves_no_listeners(qtbot, qapp, context):
    """Regressão: depois de fechar a janela, mudanças de foco, de estado do app e
    de configuração não podem chamar a navegação destruída."""
    from PySide6.QtWidgets import QLineEdit

    from nexus_play.ui.main_window import MainWindow
    win = MainWindow(context)
    win.show()
    listeners = len(context.settings._listeners)
    win.close()
    win.deleteLater()
    qtbot.wait(50)
    assert len(context.settings._listeners) < listeners
    other = QLineEdit()
    qtbot.addWidget(other)
    other.show()
    other.setFocus()
    qtbot.wait(20)
    context.settings.set("controllers.navigation", False)   # não pode gerar erro
