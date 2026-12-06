"""Flashpoint: detecção, catálogo (somente leitura), adicionar jogos, abrir
pelo Launcher oficial, tempo de jogo pelos players e interface."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage

from nexus_play.core import launcher as launcher_mod
from nexus_play.core.flashpoint import game_from_flashpoint
from nexus_play.core.launcher import LaunchError, LaunchHandle, start_game
from nexus_play.core.models import Game
from nexus_play.core.process_watch import ProcInfo
from nexus_play.core.sessions import SessionService
from nexus_play.core.validation import validate_game
from nexus_play.integrations import flashpoint as fp

ID_A = "11111111-1111-4111-8111-111111111111"   # Alpha Quest (Flash, com capa)
ID_B = "22222222-2222-4222-8222-222222222222"   # Beta Blaster (HTML5)
ID_C = "33333333-3333-4333-8333-333333333333"   # Gamma Show (animação)
ID_X = "44444444-4444-4444-8444-444444444444"   # conteúdo extremo
ID_Z = "55555555-5555-4555-8555-555555555555"   # Alpha Zero (jogado recentemente)

GAME_SQL = """
CREATE TABLE game (
    id varchar PRIMARY KEY, parentGameId varchar, title varchar NOT NULL, alternateTitles varchar NOT NULL,
    series varchar NOT NULL, developer varchar NOT NULL, publisher varchar NOT NULL, dateAdded datetime NOT NULL,
    broken boolean NOT NULL, extreme boolean NOT NULL, playMode varchar NOT NULL, status varchar NOT NULL,
    notes varchar NOT NULL, source varchar NOT NULL, applicationPath varchar NOT NULL,
    launchCommand varchar NOT NULL, releaseDate varchar NOT NULL, version varchar NOT NULL,
    originalDescription varchar NOT NULL, language varchar NOT NULL, library varchar NOT NULL,
    orderTitle varchar NOT NULL, tagsStr varchar NOT NULL DEFAULT '', platformName varchar,
    lastPlayed datetime, playtime integer DEFAULT 0, playCounter integer DEFAULT 0
)"""


def _row(gid, title, *, library="arcade", platform="Flash", dev="", date="", tags="", extreme=0, broken=0,
         alt="", series="", last=None, desc=""):
    return (gid, None, title, alt, series, dev, "", "2020-01-01", broken, extreme, "Single Player", "Playable",
            "", "", "", "", date, "", desc, "en", library, title.lower(), tags, platform, last, 0, 0)


def make_flashpoint(root: Path, *, show_extreme: bool = False) -> Path:
    (root / "Launcher").mkdir(parents=True)
    (root / "Launcher" / "Flashpoint.exe").write_bytes(b"MZ")
    (root / "FPSoftware" / "Flash").mkdir(parents=True)
    (root / "Data" / "Playlists").mkdir(parents=True)
    (root / "version.txt").write_text("Flashpoint 14.0.3 Infinity - Teste", encoding="utf-8")
    (root / "preferences.json").write_text(json.dumps({
        "imageFolderPath": "Data/Images", "playlistFolderPath": "Data/Playlists",
        "browsePageShowExtreme": show_extreme,
    }), encoding="utf-8")
    conn = sqlite3.connect(root / "Data" / "flashpoint.sqlite")
    conn.execute(GAME_SQL)
    conn.executemany("INSERT INTO game VALUES (" + ",".join("?" * 27) + ")", [
        _row(ID_A, "Alpha Quest", dev="Estúdio A", date="2009-05-02", tags="Action; Platformer; Retro",
             desc="Uma aventura."),
        _row(ID_B, "Beta Blaster", platform="HTML5", dev="B Games", date="2015", tags="Shooter", broken=1,
             alt="Blaster Beta"),
        _row(ID_C, "Gamma Show", library="theatre", dev="Gamma", tags="Comedy"),
        _row(ID_X, "Extreme Thing", extreme=1),
        _row(ID_Z, "Alpha Zero", series="Alpha", last="2026-01-02 10:00:00"),
    ])
    conn.commit()
    conn.close()
    playlists = root / "Data" / "Playlists"
    (playlists / "Favorites.json").write_text(json.dumps({
        "id": "fav", "title": " Favorites", "description": "", "author": "", "library": "arcade",
        "extreme": False, "games": [{"gameId": ID_B, "order": 1}, {"gameId": ID_A, "order": 0}]}), encoding="utf-8")
    (playlists / "Abc.json").write_text(json.dumps({
        "id": "abc", "title": "Abc", "library": "arcade", "extreme": False,
        "games": [{"gameId": ID_C, "order": 0}]}), encoding="utf-8")
    (playlists / "Hot.json").write_text(json.dumps({
        "id": "hot", "title": "Hot", "extreme": True, "games": [{"gameId": ID_X, "order": 0}]}), encoding="utf-8")
    (playlists / "broken.json").write_text("{nada", encoding="utf-8")
    logo = root / "Data" / "Images" / "Logos" / ID_A[:2] / ID_A[2:4] / f"{ID_A}.png"
    logo.parent.mkdir(parents=True)
    img = QImage(60, 90, QImage.Format.Format_RGB32)
    img.fill(QColor("#336699"))
    img.save(str(logo))
    return root


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def fproot(tmp_path):
    return make_flashpoint(tmp_path / "Flashpoint")


@pytest.fixture
def catalog(fproot):
    cat = fp.FlashpointCatalog(fp.load_install(fproot, command="")).open()
    yield cat
    cat.close()


# ---------------------------------------------------------------- instalação
def test_load_install_and_validation(fproot, tmp_path):
    inst = fp.load_install(fproot, command="")
    assert inst.version.startswith("Flashpoint 14") and inst.edition == "Infinity"
    assert inst.launcher == fproot / "Launcher" / "Flashpoint.exe"
    assert fp.load_install(fproot / "Launcher", command="").root == fproot   # aceita a pasta do Launcher
    with pytest.raises(fp.FlashpointError, match="não foi encontrada"):
        fp.load_install(tmp_path / "nada")
    (tmp_path / "outra").mkdir()
    with pytest.raises(fp.FlashpointError, match="Flashpoint.exe"):
        fp.load_install(tmp_path / "outra")
    (fproot / "Data" / "flashpoint.sqlite").rename(fproot / "Data" / "x.sqlite")
    with pytest.raises(fp.FlashpointError, match="catálogo"):
        fp.load_install(fproot)


def test_detect_from_protocol_command(fproot, monkeypatch):
    command = f'"{fproot}\\Launcher\\Flashpoint.exe" "%1"'
    monkeypatch.setattr(fp, "candidate_roots", lambda command=None: [fp._root_from_command(command)])
    inst = fp.detect(command=command)
    assert inst is not None and inst.root == fproot and inst.protocol_ok
    assert not fp.load_install(fproot, command='"D:\\Outro\\Launcher\\Flashpoint.exe" "%1"').protocol_ok
    assert fp.detect(configured=str(fproot), command="").root == fproot
    assert fp.detect(configured=str(fproot / "nada"), command="") is None


def test_urls_and_ids():
    assert fp.run_url(ID_A) == f"flashpoint://run/{ID_A}"
    assert fp.open_url(ID_A) == f"flashpoint://open/{ID_A}"
    assert fp.is_game_id(ID_A) and not fp.is_game_id("abc") and not fp.is_game_id(None)


# ------------------------------------------------------------------ catálogo
def test_catalog_queries(catalog):
    assert catalog.count() == 5
    assert catalog.library_counts() == {"arcade": 4, "theatre": 1}
    assert dict(catalog.platforms())["Flash"] == 4

    assert [g.title for g in catalog.search("alpha")] == ["Alpha Quest", "Alpha Zero"]
    assert [g.title for g in catalog.search("blaster beta")] == ["Beta Blaster"]   # títulos alternativos
    assert [g.title for g in catalog.search("estúdio")] == ["Alpha Quest"]       # desenvolvedora
    assert [g.title for g in catalog.search("", library="theatre")] == ["Gamma Show"]
    assert [g.title for g in catalog.search("", platform="HTML5")] == ["Beta Blaster"]
    assert "Extreme Thing" not in [g.title for g in catalog.search("")]          # segue a preferência do Flashpoint
    assert "Extreme Thing" in [g.title for g in catalog.search("", include_extreme=True)]
    assert len(catalog.search("", limit=2)) == 2
    assert catalog.search("100%_") == []

    a = catalog.get(ID_A)
    assert (a.developer, a.year, a.tags, a.library_label) == ("Estúdio A", "2009", ["Action", "Platformer", "Retro"],
                                                              "Jogo")
    assert catalog.get(ID_B).broken
    assert [g.id for g in catalog.get_many([ID_C, "nao-existe", ID_A])] == [ID_C, ID_A]
    assert [g.title for g in catalog.recently_played()] == ["Alpha Zero"]


def test_catalog_playlists_and_images(catalog, fproot):
    lists = catalog.playlists()
    assert [p.title for p in lists] == ["Favorites", "Abc"]   # Favoritos primeiro; extremos e inválidos fora
    assert lists[0].game_ids == [ID_A, ID_B]                 # na ordem da playlist
    logo, shot = catalog.image_paths(ID_A)
    assert logo and logo.endswith(f"{ID_A}.png") and shot is None
    assert catalog.image_paths(ID_B) == (None, None)


def test_catalog_is_read_only(fproot, catalog):
    db = fproot / "Data" / "flashpoint.sqlite"
    before = digest(db)
    catalog.search("alpha")
    catalog.playlists()
    with pytest.raises(sqlite3.Error):
        catalog._conn.execute("DELETE FROM game")
    catalog.close()
    assert digest(db) == before


def test_catalog_rejects_unknown_format(tmp_path):
    root = make_flashpoint(tmp_path / "FP")
    db = root / "Data" / "flashpoint.sqlite"
    db.unlink()
    sqlite3.connect(db).execute("CREATE TABLE game (id TEXT, title TEXT)").connection.close()
    with pytest.raises(fp.FlashpointError, match="formato diferente"):
        fp.FlashpointCatalog(fp.load_install(root, command="")).open()


# ------------------------------------------------------------------ serviço
def test_game_from_flashpoint(catalog):
    game = game_from_flashpoint(catalog.get(ID_A))
    assert (game.launch_type, game.launch_target, game.source, game.external_id) == \
        ("flashpoint", ID_A, "flashpoint", ID_A)
    assert game.release_date == "2009-05-02" and game.genres == ["Action", "Platformer", "Retro"]
    assert game_from_flashpoint(catalog.get(ID_B)).release_date == "2015"
    assert validate_game(game).ok


def test_validation_of_flashpoint_id():
    bad = validate_game(Game(title="X", launch_type="flashpoint", launch_target="nao-e-uuid"))
    assert "launch_target" in bad.errors


def test_service_add_games(context, fproot):
    service = context.flashpoint
    service.set_path(str(fproot))
    assert context.settings.get("flashpoint.path") == str(fproot)
    catalog = service.catalog()
    report = service.add_games(catalog.get_many([ID_A, ID_B]))
    assert len(report.added) == 2 and not report.errors
    alpha = context.library.get(service.library_ids()[ID_A])
    assert alpha.platform_name == "Flashpoint" and alpha.cover_path
    assert alpha.install_status == "installed"
    assert alpha.developer == "Estúdio A" and "Platformer" in alpha.genres
    again = service.add_games(catalog.get_many([ID_A, ID_C]))
    assert again.skipped == 1 and [g.title for g in again.added] == ["Gamma Show"]
    assert context.library.count() == 3

    games = context.library.query_all_for_import()
    assert set(service.install_statuses(games).values()) == {"installed"}
    (fproot / "Launcher" / "Flashpoint.exe").unlink()
    assert set(service.install_statuses(games).values()) == {"not_installed"}


def test_service_paths(context, fproot, tmp_path):
    service = context.flashpoint
    assert service.install() is None   # nada instalado (testes isolados do computador)
    with pytest.raises(fp.FlashpointError):
        service.catalog()
    with pytest.raises(fp.FlashpointError):
        service.set_path(str(tmp_path))
    assert context.settings.get("flashpoint.path") is None
    service.set_path(str(fproot))
    assert service.install().root == fproot
    service.use_automatic()
    assert context.settings.get("flashpoint.path") is None and service.install() is None


def test_open_launcher(context, fproot, monkeypatch):
    calls = []
    import nexus_play.integrations.shell as shell

    monkeypatch.setattr(shell, "shell_execute", lambda *a, **k: calls.append(a) or 123)
    with pytest.raises(fp.FlashpointError):
        context.flashpoint.open_launcher()
    context.flashpoint.set_path(str(fproot))
    context.flashpoint.open_launcher(ID_A)
    exe, params, cwd = calls[-1][:3]
    assert exe == str(fproot / "Launcher" / "Flashpoint.exe")
    assert params == f'"flashpoint://open/{ID_A}"'
    with pytest.raises(fp.FlashpointError):
        context.flashpoint.open_launcher("x")


# --------------------------------------------------------------------- jogar
def test_start_game_uses_official_launcher_url(fproot, monkeypatch):
    calls = []
    monkeypatch.setattr(launcher_mod, "_shell", lambda *a, **k: calls.append(a) or LaunchHandle(pid=999))
    install = fp.load_install(fproot, command="")
    game = Game(title="Alpha", launch_type="flashpoint", launch_target=ID_A)
    handle = start_game(game, flashpoint=lambda: install)
    assert calls == [(str(install.launcher), f"flashpoint://run/{ID_A}", str(install.launcher.parent))]
    assert handle.pid is None                       # o Launcher não é o jogo
    assert handle.watch_dirs == (str(fproot / "FPSoftware"),)
    assert handle.appear_timeout == launcher_mod.FLASHPOINT_APPEAR_TIMEOUT

    with pytest.raises(LaunchError, match="não foi encontrado"):
        start_game(game, flashpoint=lambda: None)
    with pytest.raises(LaunchError, match="identificador"):
        start_game(Game(title="X", launch_type="flashpoint", launch_target="abc"), flashpoint=lambda: install)
    (fproot / "Launcher" / "Flashpoint.exe").unlink()
    with pytest.raises(LaunchError) as info:
        start_game(game, flashpoint=lambda: install)
    assert info.value.missing_file


def test_session_measures_flashpoint_players(context, fproot, qtbot):
    players = str(fproot / "FPSoftware")
    fake = {"procs": {}}
    svc = SessionService(
        context.db, context.library, context.settings, poll_interval=0.1,
        snapshot_fn=lambda **kw: fake["procs"],
        launch_fn=lambda game: LaunchHandle(pid=None, watch_dirs=(players,), appear_timeout=60),
    )
    game = context.library.save_game(Game(title="Alpha", launch_type="flashpoint", launch_target=ID_A))
    assert svc.launch(game.id).tracked
    now = time.time()
    # O Launcher e os servidores do Flashpoint não contam; o player conta.
    fake["procs"] = {
        10: ProcInfo(10, 1, "Flashpoint.exe", now, str(fproot / "Launcher" / "Flashpoint.exe")),
        11: ProcInfo(11, 10, "flashplayer.exe", now, players + "\\Flash\\flashplayer.exe"),
    }
    qtbot.wait(400)
    assert svc.is_running(game.id)
    with qtbot.waitSignal(svc.session_ended, timeout=5000):
        fake["procs"] = {10: fake["procs"][10]}
    svc.shutdown()


@pytest.mark.skipif(not (Path("C:/Flashpoint/Launcher/Flashpoint.exe").is_file()
                         and Path("C:/Flashpoint/Data/flashpoint.sqlite").is_file()),
                    reason="Flashpoint não instalado em C:\\Flashpoint")
def test_real_flashpoint_read_only():
    install = fp.load_install("C:/Flashpoint")
    db = install.database
    mtime = db.stat().st_mtime
    catalog = fp.FlashpointCatalog(install).open()
    try:
        assert catalog.count() > 1000
        results = catalog.search("bloons", limit=20)
        assert results and all(fp.is_game_id(g.id) for g in results)
        assert isinstance(catalog.playlists(), list)
    finally:
        catalog.close()
    assert db.stat().st_mtime == mtime


# ---------------------------------------------------------------- interface
@pytest.fixture
def window(qtbot, qapp, context):
    from nexus_play.ui.main_window import MainWindow
    from nexus_play.ui.theme import apply_theme

    apply_theme(qapp)
    context.settings.set("library.check_paths_on_startup", False)
    win = MainWindow(context)
    qtbot.addWidget(win)
    win.resize(1280, 820)
    win.show()
    yield win
    context.sessions.shutdown()
    context.flashpoint.close()


def test_platforms_page_not_found_then_configured(qtbot, window, context, fproot, monkeypatch):
    shown = []
    monkeypatch.setattr(window.toasts, "show", lambda text, *a, **k: shown.append(text))
    window.navigate("platforms")
    page = window.pages["platforms"]
    assert page.status_title.text() == "Flashpoint não encontrado"
    assert not page.add_games_btn.isEnabled() and not page.site_btn.isHidden()

    assert not page.choose_folder(str(fproot.parent))
    assert page.choose_folder(str(fproot))
    assert page.status_title.text().startswith("Flashpoint 14")
    page._info_task.wait()
    qtbot.waitUntil(lambda: "4 jogos e 1 animações" in page.status_text.text(), timeout=5000)
    assert page.add_games_btn.isEnabled() and page.site_btn.isHidden()
    assert not page.auto_btn.isHidden()
    assert "Nenhum na sua biblioteca" in page.library_row.description_label.text()


def test_flashpoint_dialog_search_select_add(qtbot, window, context, fproot, monkeypatch):
    from nexus_play.ui.dialogs.flashpoint_dialog import COL_STATUS, FlashpointDialog

    context.flashpoint.set_path(str(fproot))
    context.flashpoint.add_games(context.flashpoint.catalog().get_many([ID_C]))
    dialog = FlashpointDialog(context, window)
    qtbot.addWidget(dialog)
    dialog.wait_search()
    qtbot.waitUntil(lambda: len(dialog.results) == 4, timeout=5000)   # sem o extremo
    status = {g.title: dialog.table.item(r, COL_STATUS).text() for r, g in enumerate(dialog.results)}
    assert status["Gamma Show"] == "Na biblioteca"
    assert status["Beta Blaster"] == "Com problemas no Flashpoint"

    dialog.search_edit.setText("alpha")
    dialog.run_search()
    dialog.wait_search()
    qtbot.waitUntil(lambda: [g.title for g in dialog.results] == ["Alpha Quest", "Alpha Zero"], timeout=5000)
    dialog.set_checked([ID_A])
    dialog.set_checked([ID_C])            # já está na biblioteca: não marca
    assert [g.id for g in dialog.selected_games()] == [ID_A]

    # playlist: a seleção anterior continua
    index = dialog.source_combo.findData("fav")
    dialog.source_combo.setCurrentIndex(index)
    dialog.search_edit.clear()
    dialog.run_search()
    dialog.wait_search()
    qtbot.waitUntil(lambda: [g.id for g in dialog.results] == [ID_A, ID_B], timeout=5000)
    dialog.set_checked([ID_B])
    assert {g.id for g in dialog.selected_games()} == {ID_A, ID_B}
    assert "2 jogos" in dialog.add_btn.text()

    calls = []
    monkeypatch.setattr(context.flashpoint, "open_launcher", lambda gid=None: calls.append(gid))
    dialog.table.selectRow(1)
    dialog.show_in_flashpoint()
    assert calls == [ID_B]

    assert dialog.add_selected()
    assert {g.title for g in dialog.report.added} == {"Alpha Quest", "Beta Blaster"}
    assert context.library.count() == 3


def test_open_flashpoint_browser_toast(qtbot, window, context, fproot, monkeypatch):
    from nexus_play.ui.dialogs.flashpoint_dialog import FlashpointDialog

    context.flashpoint.set_path(str(fproot))

    def fake_exec(self):
        self.wait_search()
        qtbot.waitUntil(lambda: bool(self.results), timeout=5000)
        self.set_checked([ID_A])
        self.add_selected()
        return 1

    monkeypatch.setattr(FlashpointDialog, "exec", fake_exec)
    shown = []
    monkeypatch.setattr(window.toasts, "show", lambda text, *a, **k: shown.append(text))
    assert window.open_flashpoint_browser() == 1
    assert any("1 jogo do Flashpoint adicionado" in t for t in shown)


def test_import_dialog_flashpoint_row(qtbot, window, context, fproot, monkeypatch):
    from nexus_play.ui.dialogs import import_dialog

    monkeypatch.setattr(import_dialog, "scan_stores", lambda stores=None: [])
    dialog = import_dialog.ImportDialog(context, window)
    qtbot.addWidget(dialog)
    assert not dialog.flashpoint_row.button.isEnabled()
    context.flashpoint.set_path(str(fproot))
    dialog2 = import_dialog.ImportDialog(context, window)
    qtbot.addWidget(dialog2)
    assert dialog2.flashpoint_row.button.isEnabled()
    assert "14.0.3" in dialog2.flashpoint_row.text_label.text()


def test_details_page_for_flashpoint_game(qtbot, window, context, fproot, monkeypatch):
    context.flashpoint.set_path(str(fproot))
    report = context.flashpoint.add_games(context.flashpoint.catalog().get_many([ID_A]))
    game = report.added[0]
    window.show_game(game.id)
    page = window.pages["details"]
    texts = [a.text() for a in page.build_more_menu().actions()]
    assert "Mostrar no Flashpoint" in texts
    assert "Abrir local do arquivo" not in texts
    calls = []
    monkeypatch.setattr(context.flashpoint, "open_launcher", lambda gid=None: calls.append(gid))
    page.show_in_flashpoint()
    assert calls == [ID_A]


def test_check_paths_marks_flashpoint_games(qtbot, window, context, fproot, monkeypatch):
    context.flashpoint.set_path(str(fproot))
    game = context.flashpoint.add_games(context.flashpoint.catalog().get_many([ID_A])).added[0]
    monkeypatch.setattr(window.toasts, "show", lambda *a, **k: None)
    window.check_all_paths(notify=False)
    window._path_task.wait()
    qtbot.waitUntil(lambda: context.library.get(game.id).install_status == "installed", timeout=5000)
