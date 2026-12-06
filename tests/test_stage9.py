"""Etapa 9 — acabamento: abertura rápida (páginas sob demanda), acessibilidade de
teclado, instância única por pasta de dados e empacotamento."""

from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractButton, QApplication, QCheckBox, QPushButton

from nexus_play.core.models import Game
from nexus_play.ui.main_window import PAGE_BY_ID, MainWindow
from nexus_play.ui.theme import DARK, apply_theme, build_stylesheet

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def window(qtbot, qapp, context):
    apply_theme(qapp)
    win = MainWindow(context)
    qtbot.addWidget(win)
    win.show()
    qtbot.waitExposed(win)
    return win


# ===================================================== páginas sob demanda
def test_only_start_page_is_built(window):
    assert window.current_page_id == "home"
    assert [p.page_id for p in window.pages.built()] == ["home"]
    assert set(window.pages) == set(PAGE_BY_ID) and len(window.pages) == len(PAGE_BY_ID)
    assert "stats" in window.pages and not window.pages.is_built("stats")
    window.navigate("stats")
    assert window.pages.is_built("stats") and window.current_page_id == "stats"
    page = window.pages["stats"]
    window.navigate("home")
    window.navigate("stats")
    assert window.pages["stats"] is page                 # criada uma vez só
    with pytest.raises(KeyError):
        window.pages["nao-existe"]
    window.navigate("nao-existe")                         # ignorado, sem erro
    assert window.current_page_id == "stats"


def test_theme_change_reaches_pages_built_later(window, context):
    from nexus_play.ui.theme import current_palette

    try:
        context.settings.set("ui.theme", "esmeralda")
        assert [p.page_id for p in window.pages.built()] == ["home"]     # não montou as outras
        window.navigate("settings")
        assert window.pages["settings"].theme_combo.currentData() == "esmeralda"
        assert current_palette().name == "Esmeralda" or current_palette().accent
    finally:
        context.settings.set("ui.theme", "nexus")


def test_details_page_built_on_first_game(window, context):
    game = context.library.save_game(Game(title="Sob demanda", launch_type="url",
                                          launch_target="https://x.example.com"), extract_icon=False)
    assert not window.pages.is_built("details")
    window.show_game(game.id)
    assert window.current_page_id == "details" and window.pages["details"].game.id == game.id


def test_flashpoint_ids_use_light_query(context):
    from nexus_play.core import flashpoint as fps

    UUID = "5f1d6c0e-2b7a-4c3e-9a1d-0f2e3b4c5d6e"
    lib = context.library
    a = lib.save_game(Game(title="FP", launch_type="flashpoint", launch_target=UUID, source=fps.SOURCE,
                           external_id=UUID), extract_icon=False)
    lib.save_game(Game(title="Outro", launch_type="url", launch_target="https://o.example.com"), extract_icon=False)
    assert context.flashpoint.library_ids() == {UUID: a.id}
    assert context.flashpoint.curation_ids() == {}
    assert lib.games.external_ids("nada") == {}


# ================================================== acessibilidade de teclado
def test_buttons_take_focus_only_from_keyboard(qapp):
    apply_theme(qapp)
    assert qapp.property("nxKeyboardFocusStyle")
    for widget in (QPushButton("a"), QCheckBox("b")):
        assert widget.focusPolicy() == Qt.FocusPolicy.TabFocus
    style = qapp.style()
    apply_theme(qapp)                                       # reaplicar não troca o estilo de novo
    assert qapp.style() is style
    assert QPushButton("c").focusPolicy() == Qt.FocusPolicy.TabFocus


def test_stylesheet_has_visible_focus_for_every_button_kind():
    qss = build_stylesheet(DARK)
    for selector in ('QPushButton:focus', 'QPushButton[variant="primary"]:focus',
                     'QPushButton[variant="ghost"]:focus', 'QPushButton[variant="danger"]:focus',
                     'QPushButton[segmented="true"]:focus', 'QCheckBox::indicator:focus', 'QComboBox:focus',
                     'QLineEdit:focus'):
        assert selector in qss, selector


def _grab_changes(qtbot, widget, focus_target=None) -> bool:
    focus_target = focus_target or widget
    widget.window().setFocus()
    QApplication.processEvents()
    before = widget.grab().toImage()
    focus_target.setFocus(Qt.FocusReason.TabFocusReason)
    QApplication.processEvents()
    return widget.grab().toImage() != before


def test_focus_is_visible_on_page_controls(window, qtbot):
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow, timeout=3000)
    window.navigate("settings")
    page = window.pages["settings"]
    kinds = {}
    for w in page.findChildren(QAbstractButton):
        if w.isVisibleTo(page) and w.isEnabled() and w.focusPolicy() != Qt.FocusPolicy.NoFocus:
            kinds.setdefault((type(w).__name__, w.property("variant")), w)
    assert len(kinds) >= 3
    for key, widget in kinds.items():
        assert _grab_changes(qtbot, widget), key


def test_sidebar_keyboard_navigation(window, qtbot):
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow, timeout=3000)
    home = window.sidebar.button("home")
    assert _grab_changes(qtbot, home)                       # contorno de foco desenhado
    assert QApplication.focusWidget() is home
    qtbot.keyClick(home, Qt.Key.Key_Down)                   # setas trocam de item, como abas
    focused = QApplication.focusWidget()
    assert focused is window.sidebar.button("library")
    qtbot.keyClick(focused, Qt.Key.Key_Return)
    assert window.current_page_id == "library"


def test_tab_reaches_game_grid_and_highlights_first_game(window, context, qtbot, monkeypatch):
    launched = []
    monkeypatch.setattr(context.sessions, "launch", lambda gid: launched.append(gid) or (_ for _ in ()).throw(
        __import__("nexus_play.core.launcher", fromlist=["LaunchError"]).LaunchError("teste")))
    from nexus_play.ui.dialogs import confirm
    monkeypatch.setattr(confirm, "error", lambda *a, **k: None)
    for i in range(3):
        context.library.save_game(Game(title=f"Jogo {i}", launch_type="url",
                                       launch_target=f"https://g{i}.example.com"), extract_icon=False)
    window.navigate("library")
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow, timeout=3000)
    page = window.pages["library"]
    view = page.grid
    before = view.viewport().grab().toImage()
    view.setFocus(Qt.FocusReason.TabFocusReason)
    QApplication.processEvents()
    assert view.currentIndex().isValid() and view.currentIndex().row() == 0
    assert view.viewport().grab().toImage() != before
    played = []
    view.play_requested.connect(played.append)
    qtbot.keyClick(view, Qt.Key.Key_Return)
    assert len(played) == 1 and len(launched) == 1          # nada é aberto de verdade


# ================================================ instância por pasta de dados
def test_instance_name_depends_on_data_folder(tmp_path):
    from nexus_play.single_instance import name_for_data

    a = name_for_data(tmp_path / "a")
    assert a == name_for_data(tmp_path / "a")
    assert a == name_for_data(str(tmp_path / "a").upper()) or sys.platform != "win32"
    assert a != name_for_data(tmp_path / "b")
    assert a.startswith("NexusPlay-")


# ================================================================ empacotamento
def test_icon_file_is_valid(tmp_path):
    import subprocess

    out = tmp_path / "n.ico"
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "make_icon.py"), str(out)],
                            capture_output=True, text=True, timeout=60, cwd=ROOT)
    assert result.returncode == 0, result.stderr
    data = out.read_bytes()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind, count) == (0, 1, 9)
    sizes = []
    for i in range(count):
        w, h, _c, _r, _p, _b, size, offset = struct.unpack("<BBBBHHII", data[6 + 16 * i: 22 + 16 * i])
        assert data[offset:offset + 8] == b"\x89PNG\r\n\x1a\n" and offset + size <= len(data)
        sizes.append(w or 256)
    assert sizes == [16, 20, 24, 32, 40, 48, 64, 128, 256]


def test_packaging_files_are_consistent():
    from nexus_play import __version__

    installer = ROOT / "instalador"
    spec = (installer / "config" / "nexus_play.spec").read_text("utf-8")
    assert "upx=False" in spec and "console=False" in spec and "migrations" in spec
    iss = (installer / "config" / "NexusPlay.iss").read_text("utf-8-sig")
    assert "PrivilegesRequired=lowest" in iss and "OutputBaseFilename={#OutputName}" in iss
    assert '"NexusPlay-Setup-x64"' in iss
    assert re.search(r"#define AppVersion", iss)
    # O AppId da versão distribuída não pode mudar (as atualizações dependem dele).
    assert '#define AppGuid "6B3C2E51-9A4F-4C8E-B1D7-3F0A5E2C9D41"' in iss
    # Os dados do usuário só saem na desinstalação com confirmação explícita, nunca pela lista fixa.
    uninstall_delete = iss.split("[UninstallDelete]")[1].split("[Code]")[0]
    assert "appdata" not in uninstall_delete.lower() and "MB_DEFBUTTON2" in iss
    from nexus_play.single_instance import RUNNING_MUTEX
    assert f"AppMutex={RUNNING_MUTEX}" in iss
    build = (installer / "build_installer.ps1").read_text("utf-8-sig")
    assert "nexus_play.spec" in build and "ISCC" in build and "check_package.py" in build
    assert "build_installer.ps1" in (installer / "build_installer.bat").read_text("ascii")
    for script in ("collect_licenses.py", "make_wizard_images.py", "check_package.py", "test_data.py",
                   "test_installer.ps1"):
        assert (installer / "scripts" / script).is_file()
    assert __version__
