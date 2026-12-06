"""Detecção e importação: varredura de pastas, lojas, revisão e verificação de caminhos."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage

from nexus_play.core.importer import (
    STATUS_IGNORED, STATUS_IN_LIBRARY, STATUS_NEW, ImportCandidate, candidates_from_found,
    candidates_from_store,
)
from nexus_play.core.library import check_paths
from nexus_play.core.models import Game
from nexus_play.core.process_watch import ProcessWatcher, ProcInfo, normalize_dir
from nexus_play.core.scanner import clean_title, is_junk, scan_files, scan_folder, score_exe
from nexus_play.data.repositories.folders import FolderError, FolderRepository
from nexus_play.integrations.stores import epic, gog, steam, vdf


def touch(path: Path, size: int = 10) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\0" * size)
    return path


MB = 1024 * 1024


# ------------------------------------------------------------------ scanner
def test_clean_title():
    assert clean_title("Hollow_Knight v1.5.78 [GOG]") == "Hollow Knight"
    assert clean_title("MinecraftDungeons") == "Minecraft Dungeons"
    assert clean_title("Super Game (2019)") == "Super Game"
    assert clean_title("PEAK") == "PEAK"


@pytest.mark.parametrize("stem", ["unins000", "Setup", "vc_redist.x64", "UnityCrashHandler64", "dxsetup",
                                  "GameUpdater", "python", "installer", "CrashReportClient"])
def test_junk_names(stem):
    assert is_junk(stem)


@pytest.mark.parametrize("stem", ["HollowKnight", "Terraria", "Game", "Celeste", "Launcher"])
def test_game_names_not_junk(stem):
    assert not is_junk(stem)


def test_score_prefers_name_match_and_penalizes_tools(tmp_path):
    group = tmp_path / "Terraria"
    assert score_exe(group / "Terraria.exe", group, 5 * MB) > score_exe(group / "TerrariaServer.exe", group, 5 * MB)
    assert score_exe(group / "Terraria.exe", group, MB) > score_exe(group / "Launcher.exe", group, MB)
    assert score_exe(group / "Terraria.exe", group, MB) > score_exe(group / "bin" / "x" / "Terraria.exe", group, MB)


def test_scan_games_root_one_game_per_folder(tmp_path):
    root = tmp_path / "Jogos"
    touch(root / "Hollow Knight" / "hollow_knight.exe", 2 * MB)
    touch(root / "Hollow Knight" / "UnityCrashHandler64.exe", 3 * MB)
    touch(root / "Hollow Knight" / "unins000.exe")
    touch(root / "Terraria" / "Terraria.exe", MB)
    touch(root / "Terraria" / "TerrariaServer.exe", MB)
    touch(root / "Terraria" / "_CommonRedist" / "vcredist" / "vc.exe")
    touch(root / "Web Game" / "index.html")
    touch(root / "Vazia" / "leia-me.txt")
    touch(root / "Flash" / "jogo.swf")
    result = scan_folder(root)
    games = {g.title: g for g in result.games}
    assert set(games) == {"Hollow Knight", "Terraria", "Web Game", "Flash"}
    assert games["Hollow Knight"].target.endswith("hollow_knight.exe")
    assert games["Hollow Knight"].alternatives == []          # descartados
    assert games["Terraria"].target.endswith("Terraria.exe")
    assert [Path(a).name for a in games["Terraria"].alternatives] == ["TerrariaServer.exe"]
    assert games["Web Game"].launch_type == "file" and games["Web Game"].target.endswith("index.html")
    assert games["Flash"].launch_type == "file"
    assert result.folders_visited > 5


def test_scan_single_game_folder(tmp_path):
    game = tmp_path / "Celeste"
    touch(game / "Celeste.exe", MB)
    touch(game / "Content" / "x.txt")
    result = scan_folder(game)
    assert [g.title for g in result.games] == ["Celeste"]
    assert result.games[0].folder == str(game)


def test_scan_shortcuts_in_root(tmp_path):
    touch(tmp_path / "Meu Jogo.lnk")
    touch(tmp_path / "Uninstall Jogo.lnk")
    touch(tmp_path / "Outro.url")
    titles = sorted(g.title for g in scan_folder(tmp_path).games)
    assert titles == ["Meu Jogo", "Outro"]


def test_scan_can_be_cancelled(tmp_path):
    for i in range(30):
        touch(tmp_path / f"Jogo {i}" / f"jogo{i}.exe")
    cancel = threading.Event()
    cancel.set()
    result = scan_folder(tmp_path, cancel=cancel)
    assert result.cancelled and not result.games


def test_scan_missing_folder(tmp_path):
    result = scan_folder(tmp_path / "nao-existe")
    assert result.errors and not result.games


def test_scan_files():
    games = scan_files([Path(r"C:\x\jogo.exe"), Path(r"C:\Web\Meu Jogo\index.html"), Path(r"C:\a\b.txt")])
    assert [(g.launch_type, g.title) for g in games] == [("executable", "jogo"), ("file", "Meu Jogo")]


# --------------------------------------------------------------------- lojas
def test_vdf_parser():
    data = vdf.loads('"a"\n{\n  "b" "1" // comentário\n  "c" { "d" "x\\\\y" }\n}')
    assert data == {"a": {"b": "1", "c": {"d": "x\\y"}}}
    with pytest.raises(vdf.VdfError):
        vdf.loads('"a" { "b" "1"')


def _fake_steam(tmp_path: Path) -> Path:
    steam_root = tmp_path / "Steam"
    other = tmp_path / "Biblioteca2"
    (steam_root / "steamapps").mkdir(parents=True)
    (other / "steamapps").mkdir(parents=True)
    (steam_root / "steamapps" / "libraryfolders.vdf").write_text(
        '"libraryfolders"\n{\n "0" { "path" "%s" }\n "1" { "path" "%s" }\n}' % (
            str(steam_root).replace("\\", "\\\\"), str(other).replace("\\", "\\\\")),
        encoding="utf-8")

    def manifest(folder: Path, app_id: str, name: str, flags: str = "4") -> None:
        (folder / "steamapps" / f"appmanifest_{app_id}.acf").write_text(
            f'"AppState"\n{{\n "appid" "{app_id}"\n "name" "{name}"\n "StateFlags" "{flags}"\n'
            f' "installdir" "{name}"\n}}', encoding="utf-8")

    manifest(steam_root, "440", "Team Fortress 2")
    manifest(steam_root, "228980", "Steamworks Common Redistributables")
    manifest(other, "620", "Portal 2")
    manifest(other, "999", "Baixando", flags="1026")
    cache = steam_root / "appcache" / "librarycache"
    touch(cache / "440" / "abc123" / "library_600x900.jpg")
    touch(cache / "620_library_hero.jpg")
    return steam_root


def test_steam_scan(tmp_path):
    result = steam.scan([_fake_steam(tmp_path)])
    assert result.found
    games = {g.external_id: g for g in result.games}
    assert set(games) == {"440", "620"}                    # sem ferramentas nem incompletos
    tf2 = games["440"]
    assert tf2.launch_target == "steam://rungameid/440" and tf2.launch_type == "protocol"
    assert tf2.install_dir.endswith(str(Path("steamapps") / "common" / "Team Fortress 2"))
    assert tf2.cover and tf2.cover.endswith("library_600x900.jpg")
    assert games["620"].background.endswith("620_library_hero.jpg")
    assert result.message == "2 jogos instalados encontrados."


def test_steam_not_installed(tmp_path):
    result = steam.scan([tmp_path / "nada"])
    assert not result.found and not result.games


def test_epic_scan(tmp_path):
    def item(name, **data):
        (tmp_path / f"{name}.item").write_text(json.dumps(data), encoding="utf-8")

    item("a", DisplayName="Jogo A", AppName="appA", CatalogNamespace="ns", CatalogItemId="it",
         InstallLocation=r"C:\Epic\A", AppCategories=["public", "games", "applications"])
    item("b", DisplayName="Motor", AppName="UE_5", CatalogNamespace="ns", CatalogItemId="it2",
         AppCategories=["engines"])
    item("c", DisplayName="Incompleto", AppName="appC", CatalogNamespace="ns", CatalogItemId="it3",
         AppCategories=["games"], bIsIncompleteInstall=True)
    item("d", DisplayName="DLC", AppName="dlc1", MainGameAppName="appA", CatalogNamespace="ns",
         CatalogItemId="it4", AppCategories=["games"])
    (tmp_path / "quebrado.item").write_text("{não é json", encoding="utf-8")
    result = epic.scan(tmp_path)
    assert [g.title for g in result.games] == ["Jogo A"]
    assert result.games[0].launch_target == (
        "com.epicgames.launcher://apps/ns%3Ait%3AappA?action=launch&silent=true")
    assert result.errors == ["Manifesto ilegível: quebrado.item"]
    assert not epic.scan(tmp_path / "nada").found


def test_gog_scan_from_entries():
    result = gog.scan([
        {"_key": "1", "gameID": "1", "gameName": "Jogo GOG", "exe": r"C:\GOG\Jogo\jogo.exe",
         "path": r"C:\GOG\Jogo", "workingDir": r"C:\GOG\Jogo", "launchParam": "-x"},
        {"_key": "2", "gameID": "2", "gameName": "DLC", "exe": r"C:\GOG\Jogo\jogo.exe", "dependsOn": "1"},
        {"_key": "3", "gameID": "3", "gameName": "Sem exe"},
    ])
    assert [g.title for g in result.games] == ["Jogo GOG"]
    game = result.games[0]
    assert game.launch_type == "executable" and game.launch_args == "-x"
    assert result.errors == ["Sem executável registrado: Sem exe"]


def test_real_store_scans_do_not_fail():
    """Executa os leitores no computador atual (somente leitura)."""
    for module in (steam, epic, gog):
        result = module.scan()
        assert result.message


# ----------------------------------------------------------------- importação
@pytest.fixture
def importer(context):
    return context.importer


def test_classify_marks_existing_and_ignored(context, importer, tmp_path):
    exe = touch(tmp_path / "Jogo" / "jogo.exe")
    context.library.save_game(Game(title="Já tenho", launch_type="executable", launch_target=str(exe)),
                              extract_icon=False)
    context.library.save_game(Game(title="Steam já", launch_type="protocol", launch_target="steam://rungameid/1",
                                   source="steam", external_id="1"), extract_icon=False)
    cands = [
        ImportCandidate("Jogo", "executable", str(exe).upper()),
        ImportCandidate("Steam", "protocol", "steam://rungameid/1", source="steam", external_id="1"),
        ImportCandidate("Novo", "executable", str(tmp_path / "Novo" / "novo.exe")),
        ImportCandidate("Novo repetido", "executable", str(tmp_path / "Novo" / "novo.exe")),
        ImportCandidate("Ignorado", "executable", str(tmp_path / "Ign" / "ign.exe")),
    ]
    importer.folders.add_ignored([str(tmp_path / "Ign" / "ign.exe")])
    result = importer.classify(cands)
    status = {c.title: c.status for c in result}
    assert status == {"Jogo": STATUS_IN_LIBRARY, "Steam": STATUS_IN_LIBRARY, "Novo": STATUS_NEW,
                      "Ignorado": STATUS_IGNORED}
    assert next(c for c in result if c.title == "Jogo").existing_title == "Já tenho"
    assert [c.title for c in result if c.selected] == ["Novo"]


def test_classify_matches_store_folder(context, importer, tmp_path):
    folder = tmp_path / "Epic" / "JogoXYZ"
    folder.mkdir(parents=True)
    context.library.save_game(Game(title="Jogo da Epic", launch_type="protocol",
                                   launch_target="com.epicgames.launcher://apps/x", source="epic",
                                   external_id="x", install_dir=str(folder)), extract_icon=False)
    cand = candidates_from_found(scan_folder(tmp_path / "Epic").games or [])
    touch(folder / "Jogo.exe")
    cands = importer.classify(candidates_from_found(scan_folder(tmp_path / "Epic").games))
    assert cands and cands[0].status == STATUS_IN_LIBRARY and cands[0].existing_title == "Jogo da Epic"
    assert cand == [] or cand


def test_import_candidates_from_store_with_images(context, importer, tmp_path):
    cover = tmp_path / "capa.png"
    img = QImage(300, 450, QImage.Format.Format_RGB32)
    img.fill(QColor("#335577"))
    img.save(str(cover))
    scan = steam.scan([_fake_steam(tmp_path)])
    next(g for g in scan.games if g.external_id == "440").cover = str(cover)
    cands = importer.classify(candidates_from_store(scan))
    changes = []
    context.library.games_changed.connect(lambda: changes.append(1))
    report = importer.import_candidates(cands)
    assert len(report.added) == 2 and not report.errors
    assert len(changes) == 1                               # um único aviso para a interface
    portal = next(g for g in report.added if g.external_id == "620")
    assert portal.source == "steam" and portal.platform_name == "Steam"
    assert portal.install_status == "not_installed"        # pasta falsa não existe
    tf2 = next(g for g in report.added if g.external_id == "440")
    assert tf2.cover_path and context.assets.exists(tf2.cover_path)
    platform = context.library.platforms.get_by_name("Steam")
    assert platform.kind == "store"
    # Importar de novo: tudo já está na biblioteca.
    again = importer.classify(candidates_from_store(scan))
    assert all(c.status == STATUS_IN_LIBRARY for c in again)


def test_import_skips_unselected_and_reports_errors(context, importer, tmp_path):
    good = ImportCandidate("Bom", "url", "https://exemplo.com/a")
    skipped = ImportCandidate("Pulado", "url", "https://exemplo.com/b", selected=False)
    bad = ImportCandidate("", "url", "nao-e-url")
    report = importer.import_candidates([good, skipped, bad])
    assert [g.title for g in report.added] == ["Bom"]
    assert len(report.errors) == 1
    assert good.status == STATUS_IN_LIBRARY


def test_import_scanned_folder(context, importer, tmp_path):
    touch(tmp_path / "Jogos" / "Celeste" / "Celeste.exe", MB)
    touch(tmp_path / "Jogos" / "Web" / "index.html")
    cands, errors = importer.scan_paths([tmp_path / "Jogos"])
    report = importer.import_candidates(importer.classify(cands))
    by_title = {g.title: g for g in report.added}
    assert set(by_title) == {"Celeste", "Web"}
    assert by_title["Celeste"].platform_name == "Windows" and by_title["Celeste"].source == "scan"
    assert by_title["Web"].platform_name == "HTML5"


def test_ignore_candidates(importer):
    cands = [ImportCandidate("X", "executable", r"C:\x\x.exe"),
             ImportCandidate("S", "protocol", "steam://rungameid/5", source="steam", external_id="5")]
    assert importer.ignore(cands) == 2
    again = importer.classify([ImportCandidate("X", "executable", r"C:\X\X.EXE"),
                               ImportCandidate("S", "protocol", "steam://rungameid/5", source="steam",
                                               external_id="5")])
    assert all(c.status == STATUS_IGNORED for c in again)
    assert importer.folders.clear_ignored() == 2


def test_watched_folders(context, tmp_path):
    repo = FolderRepository(context.db)
    folder = repo.add_watched(tmp_path)
    assert folder.auto_scan
    with pytest.raises(FolderError):
        repo.add_watched(str(tmp_path).upper())
    with pytest.raises(FolderError):
        repo.add_watched(tmp_path / "nao-existe")
    touch(tmp_path / "Jogo" / "Jogo.exe")
    cands, _ = context.importer.scan_watched()
    assert [c.title for c in cands] == ["Jogo"]
    assert repo.list_watched()[0].last_scan_at
    repo.remove_watched(folder.id)
    assert repo.list_watched() == []


# ------------------------------------------------- caminhos e pasta do jogo
def test_check_paths(context, tmp_path):
    exe = touch(tmp_path / "a.exe")
    folder = tmp_path / "instalado"
    folder.mkdir()
    lib = context.library
    a = lib.save_game(Game(title="A", launch_type="executable", launch_target=str(exe)), extract_icon=False)
    b = lib.save_game(Game(title="B", launch_type="protocol", launch_target="steam://rungameid/2",
                           install_dir=str(folder)), extract_icon=False)
    c = lib.save_game(Game(title="C", launch_type="url", launch_target="https://exemplo.com"), extract_icon=False)
    assert (a.install_status, b.install_status, c.install_status) == ("installed", "installed", "unknown")
    exe.unlink()
    folder.rmdir()
    statuses = check_paths(lib.query_all_for_import())
    assert statuses == {a.id: "missing", b.id: "not_installed", c.id: "unknown"}
    assert lib.apply_install_statuses(statuses) == 2
    assert lib.get(a.id).install_status == "missing" and lib.get(a.id).path_checked_at


def test_watcher_tracks_by_install_folder():
    w = ProcessWatcher(None, install_dir=r"C:\Jogos\Meu Jogo", started_at=1000.0, appear_timeout=60)
    assert w.trackable and w.needs_exe
    assert w.update({}, now=1005)
    other = ProcInfo(5, 1, "x.exe", 1006, r"C:\Jogos\Meu Jogo 2\x.exe")    # pasta parecida, não conta
    assert w.update({5: other}, now=1007) and not w.monitor_seen
    game = ProcInfo(6, 1, "Game.exe", 1008, r"c:\jogos\meu jogo\bin\Game.exe")
    assert w.update({6: game}, now=1010) and w.monitor_seen
    assert not w.update({}, now=1100)
    assert w.duration() == 10
    assert normalize_dir("C:/A/B/") == "c:\\a\\b\\"


def test_snapshot_with_exe():
    import os

    from nexus_play.core.process_watch import snapshot

    procs = snapshot(with_exe=True)
    assert procs[os.getpid()].exe.lower().endswith(".exe")


def test_migration_adds_install_dir(context):
    cols = {r[1] for r in context.db.query_all("PRAGMA table_info(games)")}
    assert "install_dir" in cols
    assert context.db.schema_version() >= 3


def test_dialog_install_dir_for_store_link(qtbot, context, tmp_path):
    from nexus_play.ui.dialogs.game_dialog import GameDialog

    dialog = GameDialog(context.library)
    qtbot.addWidget(dialog)
    dialog._set_launch_type("protocol")
    assert dialog._rows["install_dir"][1].isVisibleTo(dialog)
    dialog.target_edit.setText("steam://rungameid/77")
    dialog.title_edit.setText("Loja")
    dialog.installdir_edit.setText(str(tmp_path))
    assert dialog.try_save()
    assert dialog.saved_game.install_dir == str(tmp_path)
    assert dialog.saved_game.install_status == "installed"
    dialog2 = GameDialog(context.library)
    qtbot.addWidget(dialog2)
    dialog2._set_launch_type("executable")
    assert not dialog2._rows["install_dir"][1].isVisibleTo(dialog2)


def test_timing_large_scan(tmp_path):
    for i in range(150):
        touch(tmp_path / f"Jogo {i}" / f"Jogo{i}.exe")
        touch(tmp_path / f"Jogo {i}" / "data" / "a.dat")
    start = time.perf_counter()
    result = scan_folder(tmp_path)
    assert len(result.games) == 150
    assert time.perf_counter() - start < 5
