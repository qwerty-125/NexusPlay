import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton

from nexus_play.ui import icons
from nexus_play.ui.brand import app_icon, mark_pixmap
from nexus_play.ui.main_window import FOOTER_ITEMS, NAV_ITEMS, TRANSIENT_PAGES, MainWindow
from nexus_play.ui.theme import DARK, apply_theme, build_stylesheet


@pytest.fixture
def window(qtbot, qapp, context):
    apply_theme(qapp)
    win = MainWindow(context)
    qtbot.addWidget(win)
    win.show()
    qtbot.waitExposed(win)
    return win


def test_all_icons_render(qapp):
    for name in icons.ICON_NAMES:
        pm = icons.pixmap(name, "#FFFFFF", 24)
        assert not pm.isNull()
        assert not pm.toImage().isNull()


def test_unknown_icon_raises(qapp):
    with pytest.raises(KeyError):
        icons.svg_markup("nao-existe", "#fff")


def test_brand_renders(qapp):
    assert not mark_pixmap(64).isNull()
    assert not app_icon().isNull()


def test_stylesheet_builds():
    qss = build_stylesheet(DARK)
    assert DARK.accent in qss and "{" in qss


def test_window_has_all_pages(window):
    ids = {item.page_id for item in NAV_ITEMS + FOOTER_ITEMS} | TRANSIENT_PAGES
    assert set(window.pages) == ids
    assert window.current_page_id == "home"


def test_sidebar_click_navigates(window, qtbot):
    qtbot.mouseClick(window.sidebar.button("library"), Qt.MouseButton.LeftButton)
    assert window.current_page_id == "library"
    assert window.sidebar.button("library").isChecked()
    assert window.context.settings.get("window.last_page") == "library"


def test_keyboard_shortcut_navigates(window, qtbot):
    window.activateWindow()
    qtbot.keyClick(window, Qt.Key.Key_6, Qt.KeyboardModifier.ControlModifier)
    assert window.current_page_id == "settings"


def test_last_page_restored(qtbot, qapp, context):
    context.settings.set("window.last_page", "stats")
    win = MainWindow(context)
    qtbot.addWidget(win)
    assert win.current_page_id == "stats"


def test_responsive_sidebar(window):
    window.resize(1300, 800)
    assert not window.sidebar.compact
    window.resize(800, 700)
    assert window.sidebar.compact


def test_animation_setting_applies(window):
    window.context.settings.set("ui.animations", False)
    assert window.stack.animations_enabled is False


def test_no_placeholder_pages_left(window):
    # Regra do projeto: nada de páginas "em breve" nem botões decorativos.
    from nexus_play.ui.pages.stats import StatsPage

    assert isinstance(window.pages["stats"], StatsPage)
    for btn in window.pages["stats"].findChildren(QPushButton):
        assert btn.receivers("2clicked(bool)") > 0 or btn.isCheckable(), btn.text()


def test_settings_backup_button(window, qtbot):
    window.navigate("settings")
    page = window.pages["settings"]
    assert window.context.db.list_backups() == []
    qtbot.mouseClick(page.backup_now_btn, Qt.MouseButton.LeftButton)
    backups = window.context.db.list_backups()
    assert len(backups) == 1 and backups[0].reason == "manual"
    assert "manual" in page.last_backup_row.description_label.text()
    assert any(t.kind == "success" for t in window.toasts.active())


def test_settings_integrity_button(window, qtbot):
    window.navigate("settings")
    qtbot.mouseClick(window.pages["settings"].check_btn, Qt.MouseButton.LeftButton)
    assert any("íntegro" in t.message for t in window.toasts.active())


def test_settings_toggle_persists(window):
    page = window.pages["settings"]
    page.animations_check.setChecked(False)
    assert window.context.settings.get("ui.animations") is False


def test_window_geometry_saved(window):
    window.close()
    assert window.context.settings.get("window.geometry")
    assert not window.context.db.has_changes()  # estado de janela não dispara backup


def test_toast_limit(window):
    for i in range(8):
        window.toasts.show(f"Mensagem {i}")
    assert len(window.toasts.active()) <= 4
