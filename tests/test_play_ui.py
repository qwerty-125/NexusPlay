"""Interface da Etapa 3: jogar, página do jogo, Início e configurações de jogo."""

from __future__ import annotations

import time

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QCloseEvent, QKeyEvent

from nexus_play.core.launcher import LaunchError, LaunchHandle
from nexus_play.core.models import Game
from nexus_play.core.process_watch import ProcInfo
from nexus_play.data.repositories.sessions import SessionRepository
from nexus_play.ui.dialogs import confirm
from nexus_play.ui.dialogs.game_dialog import GameDialog
from nexus_play.ui.main_window import MainWindow
from nexus_play.ui.theme import apply_theme
from nexus_play.ui.widgets.game_views import RUNNING_ROLE


@pytest.fixture
def fake_os(context):
    """Substitui a abertura real de jogos e a leitura de processos."""
    state = {"procs": {}, "launched": [], "fail": None}

    def launch(game):
        if state["fail"]:
            raise state["fail"]
        state["launched"].append(game.id)
        return LaunchHandle(pid=4242 if game.launch_type == "executable" else None)

    sessions = context.sessions
    sessions._launch = launch
    sessions._snapshot = lambda: state["procs"]
    sessions.poll_interval = 0.05
    return state


@pytest.fixture
def window(qtbot, qapp, context, fake_os):
    apply_theme(qapp)
    context.settings.set("playtime.min_session_seconds", 0)
    win = MainWindow(context)
    qtbot.addWidget(win)
    win.resize(1280, 820)
    win.show()
    yield win
    context.sessions.shutdown()


@pytest.fixture
def answer(monkeypatch):
    state = {"value": True, "asked": [], "errors": []}

    def fake_ask(parent, text, informative="", **kw):
        state["asked"].append(text)
        return state["value"]

    monkeypatch.setattr(confirm, "ask", fake_ask)
    monkeypatch.setattr(confirm, "error", lambda parent, text, informative="": state["errors"].append(informative))
    return state


def add(context, title="Jogo", **kw) -> Game:
    kw.setdefault("launch_type", "url")
    kw.setdefault("launch_target", f"https://exemplo.com/{len(title)}")
    return context.library.save_game(Game(title=title, **kw), extract_icon=False)


def running_proc():
    return {4242: ProcInfo(4242, 1, "jogo.exe", time.time())}


# ---------------------------------------------------------------- jogar
def test_play_untracked_game_records_launch(window, context, fake_os):
    game = add(context, "Web")
    assert window.play_game(game.id)
    assert fake_os["launched"] == [game.id]
    assert context.library.get(game.id).play_count == 1
    assert any("não pode ser medido" in t.message for t in window.toasts.active())


def test_play_error_shows_message(window, context, fake_os, answer):
    game = add(context, "Quebrado")
    fake_os["fail"] = LaunchError("Arquivo sumiu")
    assert not window.play_game(game.id)
    assert answer["errors"] == ["Arquivo sumiu"]


def test_tracked_session_updates_ui(window, context, fake_os, qtbot):
    game = add(context, "Programa", launch_type="executable", launch_target=r"C:\Jogos\jogo.exe")
    fake_os["procs"] = running_proc()
    window.show_game(game.id)
    details = window.pages["details"]
    window.play_game(game.id)
    assert context.sessions.is_running(game.id)
    assert details.play_btn.text().startswith("Em execução")
    assert not details.play_btn.isEnabled()
    library = window.pages["library"]
    assert library.model.index(library.model.row_of(game.id), 0).data(RUNNING_ROLE)
    # Segunda tentativa não abre de novo.
    assert not window.play_game(game.id)
    with qtbot.waitSignal(context.sessions.session_ended, timeout=5000):
        fake_os["procs"] = {}
    assert details.play_btn.text() == "Jogar"
    assert details.play_btn.isEnabled()
    assert context.sessions.stats(game.id).sessions == 1


def test_minimize_on_play_and_restore(window, context, fake_os, qtbot):
    context.settings.set("launch.minimize_on_play", True)
    game = add(context, "Programa", launch_type="executable", launch_target=r"C:\Jogos\jogo.exe")
    fake_os["procs"] = running_proc()
    window.play_game(game.id)
    assert window._minimized_for_game
    with qtbot.waitSignal(context.sessions.session_ended, timeout=5000):
        fake_os["procs"] = {}
    assert not window._minimized_for_game


def test_close_with_running_game_asks(window, context, fake_os, answer):
    game = add(context, "Programa", launch_type="executable", launch_target=r"C:\Jogos\jogo.exe")
    fake_os["procs"] = running_proc()
    window.play_game(game.id)
    answer["value"] = False
    event = QCloseEvent()
    window.closeEvent(event)
    assert not event.isAccepted()
    assert "em execução" in answer["asked"][-1]


# --------------------------------------------------------- página do jogo
def test_details_page_shows_game(window, context):
    game = add(context, "Aventura Épica", developer="Estúdio", genres=["Ação"], description="Uma descrição.",
               release_date="2020")
    window.navigate("library")
    window.show_game(game.id)
    page = window.pages["details"]
    assert window.current_page_id == "details"
    assert window.sidebar.button("library").isChecked()
    assert page.name_label.text() == "Aventura Épica"
    assert "Estúdio" in page.meta_label.text() and "2020" in page.meta_label.text()
    assert page.description_label.text() == "Uma descrição."
    assert page.stat_sessions.value_label.text() == "0"
    assert page.tracking_hint.isVisible()  # jogo web sem processo informado
    assert window.context.settings.get("window.last_page") == "library"


def test_details_history_and_errors(window, context, qtbot):
    game = add(context, "Com histórico")
    repo = SessionRepository(context.db)
    sid = repo.start(game.id)
    repo.finish(sid, 3600, "normal")
    sid = repo.start(game.id)
    repo.finish(sid, 20, "crash", exit_code=5)
    repo.record_error(game.id, "O jogo fechou com o código de erro 5 após 20 s.")
    window.show_game(game.id)
    page = window.pages["details"]
    assert page.stat_sessions.value_label.text() == "2"
    assert page.history_summary.text() == "2 sessões"
    assert not page.errors_card.isHidden()
    qtbot.wait(20)  # novos rótulos aparecem no próximo ciclo de eventos
    texts = [w.text() for w in page.history_card.findChildren(type(page.name_label)) if w.isVisibleTo(page)]
    assert any("código 5" in t for t in texts)


def test_details_back_with_escape(window, context, qtbot):
    game = add(context, "Voltar")
    window.navigate("home")
    window.show_game(game.id)
    page = window.pages["details"]
    page.play_btn.setFocus()
    qtbot.keyClick(page.play_btn, Qt.Key.Key_Escape)
    assert window.current_page_id == "home"


def test_details_favorite_and_remove(window, context, answer):
    game = add(context, "Remover")
    window.navigate("library")
    window.show_game(game.id)
    page = window.pages["details"]
    page.toggle_favorite()
    assert context.library.get(game.id).is_favorite
    assert page.favorite_btn.isChecked()
    answer["value"] = False
    page.remove()
    assert context.library.get(game.id) is not None
    answer["value"] = True
    page.remove()
    assert context.library.get(game.id) is None
    assert window.current_page_id == "library"


def test_details_missing_banner_and_menu(window, context, tmp_path):
    exe = tmp_path / "jogo.exe"
    exe.write_bytes(b"MZ")
    game = add(context, "Sumido", launch_type="executable", launch_target=str(exe))
    exe.unlink()
    context.library.refresh_install_status(game.id)
    window.show_game(game.id)
    page = window.pages["details"]
    assert not page.missing_banner.isHidden()
    actions = [a.text() for a in page.build_more_menu().actions() if a.text()]
    assert "Abrir local do arquivo" in actions and "Remover da biblioteca…" in actions


def test_details_leaves_when_game_removed_elsewhere(window, context):
    game = add(context, "Some")
    window.navigate("library")
    window.show_game(game.id)
    context.library.remove_games([game.id])
    assert window.current_page_id == "library"


def test_show_unknown_game(window):
    window.show_game(999)
    assert window.current_page_id != "details"


# ---------------------------------------------------------------- biblioteca
def _key(view, key):
    view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))


def test_library_enter_plays_and_space_opens_details(window, context, fake_os):
    game = add(context, "Atalhos")
    window.navigate("library")
    page = window.pages["library"]
    view = page.current_view()
    view.select_ids([game.id])
    _key(view, Qt.Key.Key_Return)
    assert fake_os["launched"] == [game.id]
    _key(view, Qt.Key.Key_Space)
    assert window.current_page_id == "details"


def test_library_context_menu_has_play(window, context):
    game = add(context, "Menu")
    window.navigate("library")
    page = window.pages["library"]
    texts = [a.text() for a in page.build_context_menu([game.id]).actions()]
    assert texts[0] == "Jogar" and "Ver detalhes" in texts


# -------------------------------------------------------------------- início
def test_home_empty_state(window):
    home = window.pages["home"]
    window.navigate("home")
    assert home.stack.currentWidget() is home.empty


def test_home_shows_hero_stats_and_shelves(window, context):
    a = add(context, "Alfa", is_favorite=True)
    b = add(context, "Beta")
    repo = SessionRepository(context.db)
    sid = repo.start(b.id)
    repo.finish(sid, 7200, "normal")
    window.navigate("home")
    home = window.pages["home"]
    assert home.stack.currentWidget() is home.content
    assert home.hero_game_id == b.id
    assert home.hero_title.text() == "Beta"
    assert home.stat_games.value_label.text() == "2"
    assert home.stat_total.value_label.text() == "2 h"
    assert home.shelf_recent.model.rowCount() == 1
    assert home.shelf_favorites.model.games()[0].id == a.id
    assert home.shelf_most.model.rowCount() == 1
    assert home.shelf_added.model.rowCount() == 2


def test_home_without_play_history_hides_hero(window, context):
    add(context, "Novo")
    window.navigate("home")
    home = window.pages["home"]
    assert home.hero.isHidden()
    assert home.shelf_recent.isHidden()
    assert not home.shelf_added.isHidden()


def test_home_see_all_applies_library_preset(window, context):
    add(context, "Fav", is_favorite=True)
    add(context, "Outro")
    window.navigate("home")
    window.pages["home"].shelf_favorites.see_all.click()
    library = window.pages["library"]
    assert window.current_page_id == "library"
    assert library.view_combo.currentData() == "favorites"
    assert library.model.rowCount() == 1


def test_home_hero_play(window, context, fake_os):
    b = add(context, "Beta")
    repo = SessionRepository(context.db)
    repo.finish(repo.start(b.id), 100, "normal")
    window.navigate("home")
    window.pages["home"].hero_play.click()
    assert fake_os["launched"] == [b.id]


# ----------------------------------------------------- cadastro e configurações
def test_dialog_monitor_process_and_admin(qtbot, context):
    dialog = GameDialog(context.library)
    qtbot.addWidget(dialog)
    dialog._set_launch_type("protocol")
    assert not dialog._rows["run_as_admin"][1].isVisibleTo(dialog)
    dialog.target_edit.setText("steam://rungameid/10")
    dialog.title_edit.setText("Loja")
    dialog.monitor_edit.setText("JogoDaLoja")
    assert dialog.try_save()
    assert dialog.saved_game.monitor_process == "JogoDaLoja.exe"
    assert dialog.saved_game.run_as_admin is False


def test_dialog_rejects_path_in_monitor_process(qtbot, context):
    dialog = GameDialog(context.library)
    qtbot.addWidget(dialog)
    dialog._set_launch_type("url")
    dialog.target_edit.setText("https://exemplo.com/x")
    dialog.title_edit.setText("X")
    dialog.monitor_edit.setText(r"C:\Jogos\x.exe")
    assert not dialog.try_save()
    assert dialog._field_errors["monitor_process"].text()


def test_settings_game_options(window, context):
    page = window.pages["settings"]
    page.min_session_spin.setValue(45)
    assert context.settings.get("playtime.min_session_seconds") == 45


def test_shortcut_list_mentions_play(window):
    texts = dict(window.shortcut_descriptions())
    assert texts["Enter"] == "Jogar o jogo selecionado"
