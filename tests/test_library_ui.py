import sys
from pathlib import Path
from urllib.parse import quote

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage

from nexus_play.core.models import Game
from nexus_play.ui.dialogs import confirm
from nexus_play.ui.dialogs.categories_dialog import CategoriesDialog
from nexus_play.ui.dialogs.game_dialog import GameDialog
from nexus_play.ui.main_window import MainWindow
from nexus_play.ui.theme import apply_theme

PYTHON_EXE = Path(sys.executable)


@pytest.fixture
def window(qtbot, qapp, context):
    apply_theme(qapp)
    win = MainWindow(context)
    qtbot.addWidget(win)
    win.resize(1280, 800)
    win.show()
    win.navigate("library")
    return win


@pytest.fixture
def page(window):
    return window.pages["library"]


@pytest.fixture
def lib(context):
    return context.library


@pytest.fixture
def answer(monkeypatch):
    """Controla as respostas das caixas de confirmação."""
    state = {"value": True, "asked": []}

    def fake_ask(parent, text, informative="", **kw):
        state["asked"].append(text)
        return state["value"]

    monkeypatch.setattr(confirm, "ask", fake_ask)
    monkeypatch.setattr(confirm, "error", lambda *a, **k: state["asked"].append("erro"))
    return state


def web(title, **kw):
    return Game(title=title, launch_type="url", launch_target=kw.pop("url", f"https://jogos.exemplo/{quote(title)}"), **kw)


def image(tmp_path, name="capa.png", w=300, h=450):
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor("#4455aa"))
    path = tmp_path / name
    img.save(str(path))
    return path


# ----------------------------------------------------------------- página
def test_empty_library_state(page):
    assert page.stack.currentWidget() is page.empty_library
    assert "Adicionar" in page.add_btn.text()


def test_page_updates_when_games_added(page, lib):
    lib.save_game(web("Alpha"))
    lib.save_game(web("Beta"))
    assert page.stack.currentWidget() is page.grid
    assert page.model.rowCount() == 2
    assert page.count_label.text() == "2 jogos"
    assert "2 jogos" in page.subtitle_label.text()


def test_search_and_clear(page, lib, qtbot):
    lib.save_game(web("Pokémon Azul"))
    lib.save_game(web("Corrida"))
    page.search_edit.setText("pokemon")
    qtbot.waitUntil(lambda: page.model.rowCount() == 1, timeout=2000)
    assert page.count_label.text() == "1 de 2"
    page.search_edit.setText("zzz")
    qtbot.waitUntil(lambda: page.stack.currentWidget() is page.no_results, timeout=2000)
    assert page.clear_btn.isEnabled()
    page.clear_filters()
    assert page.model.rowCount() == 2 and page.search_edit.text() == ""
    assert not page.clear_btn.isEnabled()


def test_view_toggle_persists(page, lib, window, qtbot):
    lib.save_game(web("A"))
    page.toggle_view_mode()
    assert page.stack.currentWidget() is page.table
    assert window.context.settings.get("library.view_mode") == "list"
    assert page.list_btn.isChecked()
    qtbot.mouseClick(page.grid_btn, Qt.MouseButton.LeftButton)
    assert page.stack.currentWidget() is page.grid


def test_sort_and_view_filters(page, lib):
    lib.save_game(web("Zeta"))
    fav = lib.save_game(web("Alfa"))
    lib.set_favorite([fav.id], True)
    page.sort_combo.setCurrentIndex(page.sort_combo.findData("title_desc"))
    assert [g.title for g in page.model.games()] == ["Zeta", "Alfa"]
    page.view_combo.setCurrentIndex(page.view_combo.findData("favorites"))
    assert [g.title for g in page.model.games()] == ["Alfa"]
    assert page.context.settings.get("library.sort") == "title_desc"


def test_filter_combos_follow_data(page, lib):
    cat = lib.add_category("Retrô")
    lib.save_game(web("A", genres=["Plataforma"], category_ids=[cat.id]))
    lib.save_game(web("B"))
    assert page.category_combo.findData(cat.id) > 0
    assert page.genre_combo.findData("Plataforma") > 0
    page.category_combo.setCurrentIndex(page.category_combo.findData(cat.id))
    assert [g.title for g in page.model.games()] == ["A"]
    lib.delete_category(cat.id)
    assert page.category_combo.findData(cat.id) == -1
    assert page.model.rowCount() == 2  # filtro voltou para "Todas"


def test_context_menu_favorite_hide_category(page, lib):
    game = lib.save_game(web("Jogo"))
    cat = lib.add_category("Coop")
    page.current_view().select_ids([game.id])
    menu = page.build_context_menu([game.id])
    actions = {a.text(): a for a in menu.actions()}
    actions["Adicionar aos favoritos"].trigger()
    assert lib.get(game.id).is_favorite
    cat_menu = actions["Categorias"].menu()
    next(a for a in cat_menu.actions() if a.text() == "Coop").trigger()
    assert lib.get(game.id).category_ids == [cat.id]
    menu = page.build_context_menu([game.id])
    {a.text(): a for a in menu.actions()}["Ocultar"].trigger()
    assert page.model.rowCount() == 0 and lib.get(game.id).is_hidden


def test_context_menu_has_no_file_actions_for_url(page, lib):
    game = lib.save_game(web("Web"))
    texts = [a.text() for a in page.build_context_menu([game.id]).actions()]
    assert "Abrir local do arquivo" not in texts


def test_remove_requires_confirmation(page, lib, answer):
    a = lib.save_game(web("A"))
    b = lib.save_game(web("B"))
    page.current_view().select_ids([a.id, b.id])
    answer["value"] = False
    page.remove_selected()
    assert lib.count() == 2
    answer["value"] = True
    page.remove_selected()
    assert lib.count() == 0
    assert "Remover 2 jogos" in answer["asked"][0]
    assert page.stack.currentWidget() is page.empty_library


def test_check_path_marks_missing(page, lib, tmp_path):
    exe = tmp_path / "jogo.exe"
    exe.write_bytes(b"MZ")
    game = lib.save_game(Game(title="J", launch_type="executable", launch_target=str(exe)))
    assert game.install_status == "installed"
    exe.unlink()
    page.check_path(game.id)
    assert lib.get(game.id).install_status == "missing"
    assert any("não foi encontrado" in t.message for t in page.window_ref.toasts.active())


def test_grid_renders_covers_and_placeholders(page, lib, tmp_path, qtbot):
    lib.save_game(web("Com capa"), cover=image(tmp_path))
    lib.save_game(web("Sem capa"))
    page.grid.grab()  # dispara o carregamento
    assert page.covers.wait_idle(5000)
    qtbot.wait(50)
    shot = page.grid.grab()
    assert not shot.isNull()
    page.toggle_view_mode()
    assert not page.table.grab().isNull()


def test_grid_is_responsive(page, window):
    window.resize(1400, 800)
    wide = page.grid.card_delegate.card_width
    window.resize(820, 700)
    assert 120 <= page.grid.card_delegate.card_width <= 220
    assert page.grid.gridSize().width() > 0 and wide > 0


# ------------------------------------------------------------- diálogo de jogo
def test_dialog_requires_fields(qtbot, lib):
    dlg = GameDialog(lib)
    qtbot.addWidget(dlg)
    assert dlg.try_save() is False
    assert dlg._field_errors["title"].text()
    assert dlg.target_edit.property("invalid") is True
    assert lib.count() == 0


def test_dialog_saves_url_game(qtbot, lib, tmp_path):
    dlg = GameDialog(lib)
    qtbot.addWidget(dlg)
    dlg.type_combo.setCurrentIndex(dlg.type_combo.findData("url"))
    assert dlg.platform_combo.currentText() == "Navegador"
    dlg.target_edit.setText("https://exemplo.com/jogo")
    dlg.title_edit.setText("  Jogo Web  ")
    dlg.genres_edit.setText("Puzzle, puzzle, Casual")
    dlg.release_edit.setText("17/05/2004")
    dlg.favorite_check.setChecked(True)
    dlg.set_image("cover", image(tmp_path))
    assert dlg.try_save() is True
    saved = lib.get(dlg.saved_game.id)
    assert saved.title == "Jogo Web" and saved.genres == ["Casual", "Puzzle"]
    assert saved.release_date == "2004-05-17" and saved.is_favorite
    assert saved.platform_name == "Navegador" and lib.assets.exists(saved.cover_path)


def test_dialog_invalid_date(qtbot, lib):
    dlg = GameDialog(lib)
    qtbot.addWidget(dlg)
    dlg.type_combo.setCurrentIndex(dlg.type_combo.findData("url"))
    dlg.target_edit.setText("https://x.com")
    dlg.title_edit.setText("X")
    dlg.release_edit.setText("31/02/2001")
    assert dlg.try_save() is False
    assert dlg._field_errors["release_date"].isVisibleTo(dlg)


def test_dialog_suggests_from_executable(qtbot, lib):
    dlg = GameDialog(lib, initial_target=str(PYTHON_EXE))
    qtbot.addWidget(dlg)
    assert dlg.title_edit.text() == "Python"
    assert dlg.developer_edit.text() == "Python Software Foundation"
    assert dlg.platform_combo.currentText() == "Windows"
    assert dlg.try_save() is True
    assert dlg.saved_game.icon_path  # ícone extraído do .exe


def test_dialog_missing_file_asks(qtbot, lib, tmp_path, answer):
    dlg = GameDialog(lib)
    qtbot.addWidget(dlg)
    dlg.target_edit.setText(str(tmp_path / "sumido.exe"))
    dlg.title_edit.setText("Sumido")
    answer["value"] = False
    assert dlg.try_save() is False and lib.count() == 0
    answer["value"] = True
    assert dlg.try_save() is True
    assert dlg.saved_game.install_status == "missing"


def test_dialog_duplicate_asks(qtbot, lib, answer):
    lib.save_game(web("A", url="https://x.com/j"))
    dlg = GameDialog(lib)
    qtbot.addWidget(dlg)
    dlg.type_combo.setCurrentIndex(dlg.type_combo.findData("url"))
    dlg.target_edit.setText("https://x.com/j")
    dlg.title_edit.setText("B")
    answer["value"] = False
    assert dlg.try_save() is False
    assert any("mesmo arquivo" in t for t in answer["asked"])


def test_dialog_edit_preserves_untouched_fields(qtbot, lib, context):
    game = lib.save_game(web("Velho"))
    context.db.execute("UPDATE games SET playtime_seconds = 3600, play_count = 3 WHERE id = ?", (game.id,))
    dlg = GameDialog(lib, lib.get(game.id))
    qtbot.addWidget(dlg)
    assert dlg.type_combo.currentData() == "url"
    dlg.title_edit.setText("Novo")
    assert dlg.try_save()
    saved = lib.get(game.id)
    assert saved.title == "Novo" and saved.playtime_seconds == 3600 and saved.play_count == 3


def test_dialog_inline_category(qtbot, lib):
    dlg = GameDialog(lib)
    qtbot.addWidget(dlg)
    dlg.new_category_edit.setText("Indies")
    dlg._create_category()
    assert [c.name for c in lib.list_categories()] == ["Indies"]
    assert dlg.checked_category_ids() == [lib.list_categories()[0].id]
    dlg.new_category_edit.setText("indies")
    dlg._create_category()
    assert "Já existe" in dlg.error_label.text()


def test_dialog_new_platform(qtbot, lib):
    dlg = GameDialog(lib)
    qtbot.addWidget(dlg)
    dlg.type_combo.setCurrentIndex(dlg.type_combo.findData("protocol"))
    dlg.target_edit.setText("steam://rungameid/440")
    dlg.title_edit.setText("TF2")
    dlg.platform_combo.setCurrentText("Steam")
    assert dlg.try_save()
    assert dlg.saved_game.platform_name == "Steam"


# --------------------------------------------------------- diálogo de categorias
def test_categories_dialog(qtbot, lib, answer):
    dlg = CategoriesDialog(lib)
    qtbot.addWidget(dlg)
    dlg.name_edit.setText("Favoritos da família")
    dlg._add()
    assert dlg.list.count() == 1
    dlg.name_edit.setText("")
    dlg._add()
    assert "Informe" in dlg.error_label.text()
    dlg.name_edit.setText("Outra")
    dlg._add()
    dlg.list.setCurrentRow(1)
    dlg._move(-1)
    assert [c.name for c in lib.list_categories()] == ["Outra", "Favoritos da família"]
    answer["value"] = False
    dlg._delete()
    assert len(lib.list_categories()) == 2
    answer["value"] = True
    dlg._delete()
    assert len(lib.list_categories()) == 1


def test_ctrl_n_opens_dialog(window, monkeypatch):
    opened = []
    monkeypatch.setattr(GameDialog, "exec", lambda self: opened.append(self) or 0)
    window.navigate("home")
    window.add_game()
    assert window.current_page_id == "library" and len(opened) == 1
