"""Interface da importação: assistente, revisão, F5, arrastar e soltar,
configurações de pastas monitoradas e verificação de caminhos."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from nexus_play.core.models import Game
from nexus_play.integrations.stores import StoreGame, StoreScan
from nexus_play.ui.dialogs import confirm, import_dialog
from nexus_play.ui.dialogs.import_dialog import COL_CHECK, COL_NAME, ImportDialog
from nexus_play.ui.main_window import MainWindow
from nexus_play.ui.theme import apply_theme

MB = 1024 * 1024


def touch(path: Path, size: int = MB) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\0" * size)
    return path


def make_games(root: Path) -> Path:
    touch(root / "Celeste" / "Celeste.exe")
    touch(root / "Celeste" / "unins000.exe")
    touch(root / "Hollow Knight" / "hollow_knight.exe")
    touch(root / "Hollow Knight" / "UnityCrashHandler64.exe")
    return root


@pytest.fixture
def fake_stores(monkeypatch):
    """As lojas reais deste computador não entram nos testes."""
    state = {"scans": []}
    monkeypatch.setattr(import_dialog, "scan_stores", lambda stores=None: list(state["scans"]))
    return state


@pytest.fixture
def answer(monkeypatch):
    state = {"value": True, "asked": [], "errors": []}

    def fake_ask(parent, text, informative="", **kw):
        state["asked"].append(text)
        return state["value"]

    monkeypatch.setattr(confirm, "ask", fake_ask)
    monkeypatch.setattr(confirm, "error", lambda parent, text, informative="": state["errors"].append(text))
    return state


@pytest.fixture
def window(qtbot, qapp, context, fake_stores):
    apply_theme(qapp)
    context.settings.set("library.check_paths_on_startup", False)
    win = MainWindow(context)
    qtbot.addWidget(win)
    win.resize(1280, 820)
    win.show()
    yield win
    context.sessions.shutdown()


def wait_review(qtbot, dialog: ImportDialog) -> None:
    if dialog._task is not None:
        dialog._task.wait()
    qtbot.waitUntil(lambda: dialog.pages.currentWidget() is dialog.review_page, timeout=5000)


def test_folder_scan_review_and_import(qtbot, window, context, tmp_path, answer):
    root = make_games(tmp_path / "Jogos")
    dialog = ImportDialog(context, window)
    qtbot.addWidget(dialog)
    dialog.scan_paths([str(root)])
    wait_review(qtbot, dialog)

    titles = sorted(c.title for c in dialog.candidates)
    assert titles == ["Celeste", "Hollow Knight"]
    assert all(c.launch_target.endswith(("Celeste.exe", "hollow_knight.exe")) for c in dialog.candidates)
    assert dialog.import_btn.isEnabled() and "2" in dialog.import_btn.text()

    # renomear na revisão e desmarcar um
    row = next(i for i, c in enumerate(dialog.candidates) if c.title == "Hollow Knight")
    dialog.table.item(row, COL_NAME).setText("  Hollow   Knight Voidheart ")
    other = 1 - row
    dialog.table.item(other, COL_CHECK).setCheckState(Qt.CheckState.Unchecked)
    assert [c.title for c in dialog.selected_candidates()] == ["Hollow Knight Voidheart"]

    assert dialog.import_selected()
    assert [g.title for g in dialog.report.added] == ["Hollow Knight Voidheart"]
    assert context.library.count() == 1

    # nova procura: o importado aparece como "já na biblioteca"
    again = ImportDialog(context, window)
    qtbot.addWidget(again)
    again.scan_paths([str(root)])
    wait_review(qtbot, again)
    status = {c.title: c.status for c in again.candidates}
    assert status["Hollow Knight"] == "in_library"
    assert status["Celeste"] == "new"
    assert len(again.selected_candidates()) == 1


def test_select_all_and_ignore(qtbot, window, context, tmp_path, answer):
    root = make_games(tmp_path / "Jogos")
    dialog = ImportDialog(context, window)
    qtbot.addWidget(dialog)
    dialog.scan_paths([str(root)])
    wait_review(qtbot, dialog)

    dialog.set_all_selected(False)
    assert not dialog.import_btn.isEnabled()
    dialog.set_all_selected(True)
    assert len(dialog.selected_candidates()) == 2

    answer["value"] = False
    dialog.ignore_selected()
    assert context.importer.folders.count_ignored() == 0

    answer["value"] = True
    dialog.ignore_selected()
    assert context.importer.folders.count_ignored() == 2
    assert all(c.status == "ignored" for c in dialog.candidates)
    assert not dialog.import_btn.isEnabled()
    assert dialog.show_all_check.isChecked()   # nada novo: mostra tudo para o usuário entender


def test_store_review_uses_store_results(qtbot, window, context, fake_stores, tmp_path):
    game_dir = tmp_path / "steamapps" / "common" / "Portal"
    game_dir.mkdir(parents=True)
    fake_stores["scans"] = [StoreScan("steam", "Steam", True, [
        StoreGame("steam", "400", "Portal", "protocol", "steam://rungameid/400", str(game_dir)),
    ], "1 jogo encontrado.")]
    dialog = ImportDialog(context, window)
    qtbot.addWidget(dialog)
    dialog._store_task.wait()
    qtbot.waitUntil(lambda: dialog.store_rows["steam"].button.isEnabled(), timeout=5000)
    assert not dialog.store_rows["epic"].button.isEnabled()

    dialog.show_store("steam")
    assert dialog.pages.currentWidget() is dialog.review_page
    assert dialog.review_subtitle.text().startswith("Steam: ")
    assert dialog.import_selected()
    game = dialog.report.added[0]
    assert (game.source, game.external_id, game.install_dir) == ("steam", "400", str(game_dir))
    assert context.library.platforms.get_by_name("Steam") is not None


def test_cancel_scan_returns_partial_review(qtbot, window, context, tmp_path):
    root = make_games(tmp_path / "Jogos")
    dialog = ImportDialog(context, window)
    qtbot.addWidget(dialog)
    dialog.scan_paths([str(root)])
    dialog.cancel_scan()
    wait_review(qtbot, dialog)
    assert dialog.pages.currentWidget() is dialog.review_page


def test_open_import_shows_toast_and_library(qtbot, window, context, tmp_path, monkeypatch):
    root = make_games(tmp_path / "Jogos")
    context.importer.folders.add_watched(root)
    opened = {}

    def fake_exec(self):
        opened["watched"] = self.pages.currentWidget() is self.progress_page
        wait_review(qtbot, self)
        self.import_selected()
        return 1

    monkeypatch.setattr(ImportDialog, "exec", fake_exec)
    shown = []
    monkeypatch.setattr(window.toasts, "show", lambda text, *a, **k: shown.append(text))

    qtbot.keyClick(window, Qt.Key.Key_F5)
    assert opened["watched"]
    assert context.library.count() == 2
    assert window.current_page_id == "library"
    assert any("2 jogos adicionados" in t for t in shown)
    assert context.importer.folders.list_watched()[0].last_scan_at is not None


def test_library_import_button(qtbot, window, monkeypatch):
    calls = []
    monkeypatch.setattr(window, "open_import", lambda *a, **k: calls.append((a, k)) or 0)
    window.navigate("library")
    qtbot.mouseClick(window.pages["library"].import_btn, Qt.MouseButton.LeftButton)
    assert calls


def test_drop_single_file_opens_add_dialog(window, tmp_path, monkeypatch):
    exe = touch(tmp_path / "Jogo" / "Jogo.exe")
    added, imported = [], []
    monkeypatch.setattr(window.pages["library"], "add_game", lambda target=None: added.append(target))
    monkeypatch.setattr(window, "open_import", lambda paths=None, watched=False: imported.append(paths) or 0)

    window.handle_dropped([str(exe)])
    assert added == [str(exe)] and not imported

    window.handle_dropped([str(tmp_path / "Jogo")])
    window.handle_dropped([str(exe), str(tmp_path)])
    assert imported == [[str(tmp_path / "Jogo")], [str(exe), str(tmp_path)]]
    window.handle_dropped([""])
    assert len(imported) == 2


def test_settings_watched_folders_and_ignored(qtbot, window, context, tmp_path, answer):
    window.navigate("settings")
    page = window.pages["settings"]
    folder = tmp_path / "Portateis"
    folder.mkdir()

    assert page.add_watched_folder(str(folder))
    assert [f.path for f in context.importer.folders.list_watched()] == [str(folder)]
    assert not page.add_watched_folder(str(folder))          # repetida
    assert not page.add_watched_folder(str(tmp_path / "x"))   # não existe

    folder_id = context.importer.folders.list_watched()[0].id
    answer["value"] = False
    page.remove_watched_folder(folder_id, str(folder))
    assert context.importer.folders.list_watched()
    answer["value"] = True
    page.remove_watched_folder(folder_id, str(folder))
    assert not context.importer.folders.list_watched()

    context.importer.folders.add_ignored(["C:/a.exe", "C:/b.exe"])
    page.refresh_folders()
    assert "2 itens" in page.ignored_row.description_label.text()
    assert page.clear_ignored_btn.isEnabled()
    page.clear_ignored()
    assert context.importer.folders.count_ignored() == 0
    assert not page.clear_ignored_btn.isEnabled()


def test_check_all_paths_updates_status(qtbot, window, context, tmp_path, monkeypatch):
    exe = touch(tmp_path / "ok.exe", 10)
    doomed = touch(tmp_path / "sumiu.exe", 10)
    ok = context.library.save_game(Game(title="Ok", launch_type="executable", launch_target=str(exe)))
    gone = context.library.save_game(Game(title="Sumiu", launch_type="executable", launch_target=str(doomed)))
    doomed.unlink()
    shown = []
    monkeypatch.setattr(window.toasts, "show", lambda text, *a, **k: shown.append(text))

    window.check_all_paths(notify=True)
    window._path_task.wait()
    qtbot.waitUntil(lambda: bool(shown), timeout=5000)
    assert context.library.get(ok.id).install_status == "installed"
    assert context.library.get(gone.id).install_status == "missing"
    assert "1 jogo" in shown[0]


@pytest.mark.parametrize("area", [(900, 460), (1280, 680), (1920, 1040)])
def test_dialog_fits_small_screens(qtbot, window, context, tmp_path, monkeypatch, area):
    """Em notebooks e telas pequenas a janela cabe na tela e os botões continuam visíveis."""
    from PySide6.QtCore import QRect

    from nexus_play.ui import screen_fit

    width, height = area
    monkeypatch.setattr(screen_fit, "available_geometry", lambda widget=None: QRect(0, 0, width, height))
    dialog = ImportDialog(context, window)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitExposed(dialog)

    def fits() -> None:
        assert dialog.width() <= width and dialog.height() <= height
        assert dialog.minimumWidth() <= width and dialog.minimumHeight() <= height
        hint = dialog.minimumSizeHint()      # o conteúdo não força a janela a crescer além da tela
        assert hint.width() <= width and hint.height() <= height

    def visible_in_dialog(widget) -> bool:
        rect = widget.rect().translated(widget.mapTo(dialog, widget.rect().topLeft()))
        return widget.isVisible() and dialog.rect().contains(rect)

    fits()
    close = next(b for b in dialog.sources_page.findChildren(type(dialog.import_btn)) if b.text() == "Fechar")
    assert visible_in_dialog(close)

    dialog.scan_paths([str(make_games(tmp_path / "Jogos"))])
    wait_review(qtbot, dialog)
    qtbot.wait(50)
    fits()
    for widget in (dialog.import_btn, dialog.back_btn):
        assert visible_in_dialog(widget)
    # A janela pode ser encolhida até o mínimo sem esconder os botões.
    dialog.resize(dialog.minimumSize())
    qtbot.wait(50)
    assert visible_in_dialog(dialog.import_btn)
    assert dialog.table.height() >= 120
