"""Integração com o Minecraft (Launcher oficial, Bedrock, CurseForge e Modrinth).

Todas as plataformas são simuladas em pastas temporárias: nada do Minecraft
deste computador é lido, e nenhum programa ou link é aberto de verdade.
"""

from __future__ import annotations

import base64
import json
import sqlite3
import time
from pathlib import Path

import pytest

from nexus_play.core import minecraft as core_mc
from nexus_play.core.launcher import LaunchError
from nexus_play.core.models import Game
from nexus_play.core.process_watch import ProcessWatcher, ProcInfo, cmdline_has
from nexus_play.core.validation import compute_install_status
from nexus_play.integrations import minecraft as mc
from nexus_play.ui import shortcuts as shortcut_defs

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
CF_GUID = "0a1b2c3d-1111-2222-3333-444455556666"
CF_GUID_2 = "9f8e7d6c-aaaa-bbbb-cccc-ddddeeeeffff"
MR_ID = "local:6f1c2d3e-0000-4000-8000-123456789abc"


# =================================================================== plataformas
def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _package(root: Path, family: str, version: str, app_id: str) -> mc.Package:
    root.mkdir(parents=True, exist_ok=True)
    (root / "AppxManifest.xml").write_text(
        f'<Package><Applications><Application Id="{app_id}"><VisualElements Square150x150Logo="Logo.png"/>'
        "</Application></Applications></Package>", encoding="utf-8")
    (root / "Logo.png").write_bytes(PNG)
    return mc.Package(family, f"{family.split('_')[0]}_{version}_x64__{family.split('_')[1]}", version, root)


@pytest.fixture
def platforms(tmp_path, monkeypatch):
    """Minecraft Launcher, Bedrock, CurseForge e Modrinth falsos."""
    base = tmp_path / "plataformas"
    state = {"opened": [], "running": False}

    # ---- Minecraft Launcher (Java)
    work = base / ".minecraft"
    profiles = {
        "fabric1": {"name": "Fabric 1.21.1", "type": "custom", "lastVersionId": "fabric-loader-0.16.10-1.21.1",
                    "lastUsed": "2026-01-01T10:00:00.000Z", "icon": "data:image/png;base64," +
                    base64.b64encode(PNG).decode()},
        "latest": {"name": "", "type": "latest-release", "lastVersionId": "latest-release",
                   "lastUsed": "2026-02-01T10:00:00.000Z"},
        "forge1": {"name": "Forge Pack", "type": "custom", "lastVersionId": "1.20.1-forge-47.2.0",
                   "gameDir": str(base / "packs" / "forge"), "lastUsed": "2025-12-01T10:00:00.000Z"},
    }
    _write_json(work / "launcher_profiles.json", {"profiles": profiles, "settings": {"keepLauncherOpen": True},
                                                  "version": 3})
    _write_json(work / "versions" / "fabric-loader-0.16.10-1.21.1" / "fabric-loader-0.16.10-1.21.1.json",
                {"id": "fabric-loader-0.16.10-1.21.1", "inheritsFrom": "1.21.1",
                 "libraries": [{"name": "net.fabricmc:fabric-loader:0.16.10"}]})
    launcher_pkg = _package(base / "pkg-launcher", "Microsoft.4297127D64EC6_8wekyb3d8bbwe", "2.6.2.0", "Minecraft")
    bedrock_pkg = _package(base / "pkg-bedrock", "Microsoft.MinecraftUWP_8wekyb3d8bbwe", "1.21.5001.0", "Game")
    packages = {mc.LAUNCHER_PACKAGE[0]: launcher_pkg, mc.BEDROCK_PACKAGE[0]: bedrock_pkg}
    state["packages"] = packages
    monkeypatch.setattr(mc, "find_package", lambda name, publisher: state["packages"].get(name))
    monkeypatch.setattr(mc, "default_work_dir", lambda: work)

    # ---- programas registrados para os links curseforge: e modrinth:
    cf_exe = base / "CurseForge" / "CurseForge.exe"
    mr_exe = base / "Modrinth App" / "Modrinth App.exe"
    for exe in (cf_exe, mr_exe):
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b"MZ")
    commands = {"curseforge": f'"{cf_exe}" "%1"', "modrinth": f'"{mr_exe}" "%1"'}
    state["commands"] = commands
    monkeypatch.setattr(mc, "protocol_command", lambda scheme: state["commands"].get(scheme))

    # ---- CurseForge
    cf_root = base / "curseforge" / "minecraft"
    cf_inst = cf_root / "Instances" / "All the Mods"
    _write_json(cf_inst / "minecraftinstance.json", {
        "guid": CF_GUID, "name": "All the Mods 10", "gameVersion": "1.21.1", "gameTypeID": 432,
        "baseModLoader": {"name": "neoforge-21.1.224", "type": 6, "forgeVersion": "21.1.224"},
        "installPath": str(cf_inst), "lastPlayed": "2026-03-01T12:00:00Z"})
    (cf_inst / "mods").mkdir()
    (cf_inst / "mods" / "mod.jar").write_bytes(b"jar")
    cf_inst2 = cf_root / "Instances" / "Vanilla Plus"
    _write_json(cf_inst2 / "minecraftinstance.json", {
        "guid": CF_GUID_2, "name": "Vanilla Plus", "gameVersion": "1.20.4", "gameTypeID": 432,
        "baseModLoader": None, "isVanilla": True})
    # Pasta de projeto baixado (sem minecraftinstance.json) e instância de outro jogo: ignoradas.
    (cf_root / "Instances" / "download-cache").mkdir(parents=True)
    (cf_root / "Instances" / "download-cache" / "run.bat").write_text("echo nao executar", encoding="utf-8")
    _write_json(cf_root / "Instances" / "Outro jogo" / "minecraftinstance.json",
                {"guid": "12345678-1234-1234-1234-123456789012", "name": "Outro", "gameTypeID": 1})
    monkeypatch.setattr(mc, "curseforge_root", lambda: cf_root)

    # ---- Modrinth App
    mr_dir = base / "ModrinthApp"
    (mr_dir / "profiles" / "Undertale").mkdir(parents=True)
    (mr_dir / "profiles" / "Undertale" / "options.txt").write_text("fov:70", encoding="utf-8")
    db = sqlite3.connect(mr_dir / "app.db")
    db.executescript("""
        CREATE TABLE settings (custom_dir TEXT);
        INSERT INTO settings VALUES (NULL);
        CREATE TABLE instances (id TEXT PRIMARY KEY, path TEXT, name TEXT, icon_path TEXT,
            install_stage TEXT, last_played INTEGER, applied_content_set_id INTEGER);
        CREATE TABLE instance_content_sets (id INTEGER PRIMARY KEY, game_version TEXT, loader TEXT,
            loader_version TEXT);
        INSERT INTO instance_content_sets VALUES (1, '1.21', 'fabric', '0.16.10');
        INSERT INTO instance_content_sets VALUES (2, '1.20.1', 'forge', '47.4.20');
    """)
    db.execute("INSERT INTO instances VALUES (?, 'Undertale', 'Undertale', NULL, 'installed', 1767225600, 1)",
               (MR_ID,))
    db.execute("INSERT INTO instances VALUES ('local:pendente', 'Pendente', 'Pendente', NULL, "
               "'pack_installing', NULL, 2)")
    db.commit()
    db.close()
    monkeypatch.setattr(mc, "modrinth_data_dir", lambda: mr_dir)

    # ---- nada é aberto de verdade
    def fake_open(target, *args, **kwargs):
        state["opened"].append(target)

    monkeypatch.setattr(core_mc, "shell_execute", fake_open)
    monkeypatch.setattr(mc, "java_launcher_running", lambda: state["running"])
    mc._cf_cache.clear()
    mc._profiles_cache.clear()
    state.update(work=work, cf_root=cf_root, cf_inst=cf_inst, mr_dir=mr_dir, base=base)
    return state


def sync_all(context) -> dict[str, core_mc.SyncReport]:
    service = context.minecraft
    return {source: service.apply(service.scan(source)) for source in mc.SOURCES}


# ======================================================================= leitura
def test_java_installations_are_read(platforms):
    scan = mc.scan_java()
    assert scan.installed and scan.version == "2.6.2.0" and not scan.error
    by_key = {i.key: i for i in scan.instances}
    assert set(by_key) == {"fabric1", "latest", "forge1"}
    fabric = by_key["fabric1"]
    assert (fabric.name, fabric.game_version, fabric.loader, fabric.loader_version) == \
        ("Fabric 1.21.1", "1.21.1", "Fabric", "0.16.10")
    assert fabric.icon_data == PNG and fabric.path == str(platforms["work"])
    assert by_key["latest"].name == "Última versão" and by_key["latest"].loader == "Vanilla"
    forge = by_key["forge1"]
    assert (forge.game_version, forge.loader, forge.loader_version) == ("1.20.1", "Forge", "47.2.0")
    assert forge.path.endswith("forge")


def test_java_launcher_missing(platforms):
    platforms["packages"].pop(mc.LAUNCHER_PACKAGE[0])
    scan = mc.scan_java()
    assert not scan.installed and scan.instances == []


def test_bedrock_uses_store_package_and_never_preview(platforms):
    scan = mc.scan_bedrock()
    assert scan.installed and scan.version == "1.21.5001.0"
    assert mc.bedrock_target(mc.detect_bedrock()) == r"shell:AppsFolder\Microsoft.MinecraftUWP_8wekyb3d8bbwe!Game"
    assert scan.instances[0].icon_file.endswith("Logo.png")
    # Só o Preview instalado: o Bedrock conta como não instalado.
    platforms["packages"] = {"Microsoft.MinecraftWindowsBeta": platforms["packages"][mc.BEDROCK_PACKAGE[0]]}
    assert mc.detect_bedrock() is None
    assert not mc.scan_bedrock().installed


def test_curseforge_instances_only(platforms):
    scan = mc.scan_curseforge()
    assert scan.installed
    by_key = {i.key: i for i in scan.instances}
    assert set(by_key) == {CF_GUID, CF_GUID_2}      # pasta baixada e outro jogo ignorados
    atm = by_key[CF_GUID]
    assert (atm.name, atm.game_version, atm.loader, atm.loader_version) == \
        ("All the Mods 10", "1.21.1", "NeoForge", "21.1.224")
    assert by_key[CF_GUID_2].loader == "Vanilla"
    assert mc.curseforge_launch_url(CF_GUID) == f"curseforge://launch-game?instanceId={CF_GUID}&gameId=432"


def test_curseforge_not_installed(platforms):
    platforms["commands"].pop("curseforge")
    scan = mc.scan_curseforge()
    assert not scan.installed and scan.instances == []


def test_modrinth_read_only(platforms):
    db_file = platforms["mr_dir"] / "app.db"
    before = (db_file.read_bytes(), db_file.stat().st_mtime_ns)
    scan = mc.scan_modrinth()
    assert scan.installed and not scan.error
    by_key = {i.key: i for i in scan.instances}
    und = by_key[MR_ID]
    assert (und.name, und.game_version, und.loader, und.loader_version) == ("Undertale", "1.21", "Fabric", "0.16.10")
    assert und.available
    assert not by_key["local:pendente"].available           # instalação não terminou
    assert (db_file.read_bytes(), db_file.stat().st_mtime_ns) == before
    assert mc.modrinth_launch_url(MR_ID) == "modrinth://launch/instance/local%3A6f1c2d3e-0000-4000-8000-123456789abc"


def test_modrinth_unknown_format_is_an_error(platforms):
    db = sqlite3.connect(platforms["mr_dir"] / "app.db")
    db.execute("DROP TABLE instance_content_sets")
    db.commit()
    db.close()
    scan = mc.scan_modrinth()
    assert scan.installed and scan.error and "formato" in scan.error


# =================================================================== biblioteca
def test_sync_adds_games_once(context, platforms):
    reports = sync_all(context)
    assert {s: r.added for s, r in reports.items()} == {mc.JAVA: 3, mc.BEDROCK: 1, mc.CURSEFORGE: 2, mc.MODRINTH: 2}
    library = context.library
    assert library.count() == 8
    again = sync_all(context)
    assert all(r.added == 0 for r in again.values())
    assert library.count() == 8                              # nunca em dobro
    games = {g.external_id: g for g in context.minecraft.games(mc.CURSEFORGE)}
    atm = games[CF_GUID]
    assert atm.launch_type == "protocol" and atm.source == mc.CURSEFORGE
    assert atm.launch_target == mc.curseforge_launch_url(CF_GUID)
    assert atm.install_dir == str(platforms["cf_inst"]) and atm.platform_name == "CurseForge"
    assert atm.install_status == "installed"
    bedrock = context.minecraft.games(mc.BEDROCK)[0]
    assert bedrock.monitor_process == "Minecraft.Windows.exe" and bedrock.icon_path
    java = {g.external_id: g for g in context.minecraft.games(mc.JAVA)}
    assert java["fabric1"].launch_target.startswith(core_mc.JAVA_TARGET_PREFIX) and java["fabric1"].icon_path
    pending = {g.external_id: g for g in context.minecraft.games(mc.MODRINTH)}["local:pendente"]
    assert pending.install_status == "not_installed"
    rec = context.minecraft.record(mc.CURSEFORGE, CF_GUID)
    assert rec.details == "1.21.1 · NeoForge 21.1.224"


def test_sync_keeps_existing_games_and_data(context, platforms):
    other = context.library.save_game(Game(title="Jogo comum", launch_type="url",
                                           launch_target="https://example.com/jogo"))
    sync_all(context)
    assert context.library.get(other.id).title == "Jogo comum"
    game = context.minecraft.games(mc.CURSEFORGE)[0]
    context.library.set_favorite([game.id], True)
    game = context.library.get(game.id)
    game.title = "Meu modpack"
    context.library.games.update(game)
    sync_all(context)
    kept = context.library.get(game.id)
    assert kept.title == "Meu modpack" and kept.is_favorite        # nome e favorito do usuário mantidos


def test_missing_instance_is_flagged_not_removed(context, platforms):
    sync_all(context)
    game = next(g for g in context.minecraft.games(mc.CURSEFORGE) if g.external_id == CF_GUID)
    meta = platforms["cf_inst"] / "minecraftinstance.json"
    saved = meta.read_bytes()
    meta.unlink()
    context.minecraft.apply(context.minecraft.scan(mc.CURSEFORGE))
    still = context.library.get(game.id)
    assert still is not None and still.install_status == "not_installed"
    rec = context.minecraft.record(mc.CURSEFORGE, CF_GUID)
    assert not rec.available and rec.problem
    assert (platforms["cf_inst"] / "mods" / "mod.jar").is_file()   # nada apagado
    meta.write_bytes(saved)
    context.minecraft.apply(context.minecraft.scan(mc.CURSEFORGE))
    assert context.library.get(game.id).install_status == "installed"


def test_read_error_changes_nothing(context, platforms):
    sync_all(context)
    before = {g.id: g.install_status for g in context.minecraft.games(mc.MODRINTH)}
    report = context.minecraft.apply(mc.PlatformScan(mc.MODRINTH, True, error="falha"))
    assert report.unavailable == 0
    assert {g.id: g.install_status for g in context.minecraft.games(mc.MODRINTH)} == before


def test_removed_by_user_is_not_added_back(context, platforms):
    sync_all(context)
    service = context.minecraft
    game = next(g for g in service.games(mc.MODRINTH) if g.external_id == MR_ID)
    context.library.remove_games([game.id])
    sync_all(context)
    assert all(g.external_id != MR_ID for g in service.games(mc.MODRINTH))
    assert [r.external_id for r in service.removed(mc.MODRINTH)] == [MR_ID]
    assert (platforms["mr_dir"] / "profiles" / "Undertale" / "options.txt").is_file()
    assert service.add_back(mc.MODRINTH) == 1
    assert any(g.external_id == MR_ID for g in service.games(mc.MODRINTH))
    assert service.removed(mc.MODRINTH) == []


def test_install_status_delegates_to_platform(context, platforms):
    sync_all(context)
    java = next(g for g in context.minecraft.games(mc.JAVA) if g.external_id == "forge1")
    assert compute_install_status(java) == "installed"
    java.external_id = "nao-existe"
    assert compute_install_status(java) == "not_installed"


# ======================================================================= abertura
def test_curseforge_launch_uses_official_link(context, platforms):
    sync_all(context)
    game = next(g for g in context.minecraft.games(mc.CURSEFORGE) if g.external_id == CF_GUID)
    handle = core_mc.start_minecraft(game)
    assert platforms["opened"] == [mc.curseforge_launch_url(CF_GUID)]
    assert handle.pid is None and handle.cmdline_match == {"--gameDir": str(platforms["cf_inst"])}


def test_modrinth_launch_uses_official_link(context, platforms):
    sync_all(context)
    game = next(g for g in context.minecraft.games(mc.MODRINTH) if g.external_id == MR_ID)
    core_mc.start_minecraft(game)
    assert platforms["opened"] == [mc.modrinth_launch_url(MR_ID)]


def test_launch_errors_are_clear(context, platforms):
    sync_all(context)
    bedrock = context.minecraft.games(mc.BEDROCK)[0]
    cf = next(g for g in context.minecraft.games(mc.CURSEFORGE) if g.external_id == CF_GUID)
    platforms["packages"].clear()
    with pytest.raises(LaunchError, match="não está instalado"):
        core_mc.start_minecraft(bedrock)
    (platforms["cf_inst"] / "minecraftinstance.json").unlink()
    mc._cf_cache.clear()
    with pytest.raises(LaunchError, match="não existe mais"):
        core_mc.start_minecraft(cf)
    assert platforms["opened"] == []


def test_bedrock_launch(context, platforms):
    sync_all(context)
    handle = core_mc.start_minecraft(context.minecraft.games(mc.BEDROCK)[0])
    assert platforms["opened"] == [r"shell:AppsFolder\Microsoft.MinecraftUWP_8wekyb3d8bbwe!Game"]
    assert handle.pid is None


def test_java_launch_without_preselect_changes_nothing(context, platforms):
    sync_all(context)
    profiles_file = platforms["work"] / "launcher_profiles.json"
    before = profiles_file.read_bytes()
    game = next(g for g in context.minecraft.games(mc.JAVA) if g.external_id == "forge1")
    handle = core_mc.start_minecraft(game, preselect=False)
    assert platforms["opened"] == [r"shell:AppsFolder\Microsoft.4297127D64EC6_8wekyb3d8bbwe!Minecraft"]
    assert profiles_file.read_bytes() == before
    assert "Forge Pack" in handle.notice and "Jogar" in handle.notice
    assert handle.cmdline_match == {"--gameDir": str(platforms["base"] / "packs" / "forge"),
                                    "--version": "1.20.1-forge-47.2.0"}


def test_java_preselect_only_changes_last_used(context, platforms, tmp_path):
    sync_all(context)
    profiles_file = platforms["work"] / "launcher_profiles.json"
    original = profiles_file.read_bytes()
    game = next(g for g in context.minecraft.games(mc.JAVA) if g.external_id == "forge1")
    backup = tmp_path / "backup"
    handle = core_mc.start_minecraft(game, preselect=True, backup_dir=backup)
    assert "já está selecionada" in handle.notice
    assert (backup / "launcher_profiles.json.bak").read_bytes() == original
    old, new = json.loads(original), json.loads(profiles_file.read_text("utf-8"))
    assert new["profiles"]["forge1"]["lastUsed"] > max(p["lastUsed"] for p in old["profiles"].values())
    new["profiles"]["forge1"]["lastUsed"] = old["profiles"]["forge1"]["lastUsed"]
    assert new == old                                       # nada além de lastUsed mudou
    assert not list(platforms["work"].glob("*.nexusplay-tmp"))


def test_java_preselect_skipped_while_launcher_open(context, platforms):
    sync_all(context)
    platforms["running"] = True
    profiles_file = platforms["work"] / "launcher_profiles.json"
    before = profiles_file.read_bytes()
    game = next(g for g in context.minecraft.games(mc.JAVA) if g.external_id == "fabric1")
    handle = core_mc.start_minecraft(game, preselect=True)
    assert profiles_file.read_bytes() == before
    assert "já estava aberto" in handle.notice


def test_java_removed_installation(context, platforms):
    sync_all(context)
    game = next(g for g in context.minecraft.games(mc.JAVA) if g.external_id == "fabric1")
    game.external_id = "apagada"
    with pytest.raises(LaunchError, match="não existe mais"):
        core_mc.start_minecraft(game)


def test_service_start_respects_setting(context, platforms):
    sync_all(context)
    profiles_file = platforms["work"] / "launcher_profiles.json"
    before = profiles_file.read_bytes()
    game = next(g for g in context.minecraft.games(mc.JAVA) if g.external_id == "forge1")
    context.minecraft.start(game)                          # sem autorização (None)
    assert profiles_file.read_bytes() == before
    context.settings.set(core_mc.PRESELECT_SETTING, True)
    context.minecraft.start(game)
    assert profiles_file.read_bytes() != before


def test_session_tracks_java_by_game_dir(context, platforms):
    sync_all(context)
    game = next(g for g in context.minecraft.games(mc.CURSEFORGE) if g.external_id == CF_GUID)
    sessions = context.sessions
    procs: dict[int, ProcInfo] = {}
    sessions._snapshot = lambda **_kw: procs
    sessions.poll_interval = 0.05
    try:
        result = sessions.launch(game.id)
        assert result.tracked and sessions.is_running(game.id)
        gamedir = str(platforms["cf_inst"]).upper().replace("\\", "/") + "/"
        procs[500] = ProcInfo(500, 1, "javaw.exe", time.time(),
                              cmdline=("javaw.exe", "-Xmx4G", "--gameDir", gamedir, "--version", "x"))
        procs[501] = ProcInfo(501, 1, "javaw.exe", time.time(),
                              cmdline=("javaw.exe", "--gameDir", r"C:\outra\instancia"))
        watcher = next(a.watcher for a in sessions._active.values() if a.game_id == game.id)
        deadline = time.time() + 5
        while not watcher.monitor_seen and time.time() < deadline:
            time.sleep(0.05)
        assert watcher.monitor_seen and 500 in watcher.known and 501 not in watcher.known
    finally:
        sessions.shutdown()


def test_cmdline_matching():
    args = ("javaw.exe", "--gameDir", r"c:/Users/X/Instances/ATM/", "--version", "1.21.1-forge")
    assert cmdline_has(args, {"--gamedir": mc.normalize_arg(r"C:\Users\x\instances\atm")})
    assert not cmdline_has(args, {"--gamedir": mc.normalize_arg(r"C:\Users\x\instances\outra")})
    assert not cmdline_has(("javaw.exe",), {"--gamedir": "x"})
    watcher = ProcessWatcher(None, cmdline_match={"--gameDir": r"C:\Users\X\Instances\ATM",
                                                  "--version": "1.21.1-forge"},
                             started_at=0.0, appear_timeout=60)
    assert watcher.trackable and watcher.needs_cmdline and not watcher.needs_exe
    assert watcher.update({}, now=10.0)                    # ainda esperando o jogo abrir
    procs = {7: ProcInfo(7, 1, "javaw.exe", 20.0, cmdline=args)}
    assert watcher.update(procs, now=30.0) and watcher.alive_pids == {7}
    assert not watcher.update({}, now=40.0)
    assert watcher.duration() == 30


# =================================================================== banco e atalhos
def test_migration_and_trigger(context, platforms):
    assert context.db.schema_version() >= 5
    sync_all(context)
    game = context.minecraft.games(mc.BEDROCK)[0]
    context.library.remove_games([game.id])
    row = context.db.query_one("SELECT game_id, removed_by_user FROM minecraft_instances WHERE source = ?",
                               (mc.BEDROCK,))
    assert row["game_id"] is None and row["removed_by_user"] == 1


def test_minecraft_shortcut_does_not_override_custom_key():
    assert shortcut_defs.effective({})["page.minecraft"] == "Ctrl+7"
    keys = shortcut_defs.effective({"page.stats": "Ctrl+7"})
    assert keys["page.stats"] == "Ctrl+7" and keys["page.minecraft"] == ""


# ====================================================================== interface
@pytest.fixture
def window(qtbot, qapp, context):
    from nexus_play.ui.main_window import MainWindow
    from nexus_play.ui.theme import apply_theme

    apply_theme(qapp)
    win = MainWindow(context)
    qtbot.addWidget(win)
    win.resize(1280, 820)
    win.show()
    yield win
    context.sessions.shutdown()


def _wait_scans(qtbot, page):
    qtbot.waitUntil(lambda: not page._tasks, timeout=10000)


def test_page_without_platforms(window, qtbot):
    window.navigate("minecraft")
    page = window.pages["minecraft"]
    _wait_scans(qtbot, page)
    assert page.java_panel.stack.currentWidget() is page.java_panel.missing_state
    page.show_tab("curseforge")
    _wait_scans(qtbot, page)
    assert page.curseforge_panel.stack.currentWidget() is page.curseforge_panel.missing_state
    page.show_tab("modrinth")
    _wait_scans(qtbot, page)
    assert page.modrinth_panel.stack.currentWidget() is page.modrinth_panel.missing_state
    page.show_edition(mc.BEDROCK)
    assert not page.bedrock_panel.play_btn.isEnabled()
    assert window.context.library.count() == 0


def test_page_lists_and_launches(window, qtbot, platforms, monkeypatch):
    from nexus_play.ui.dialogs import confirm

    asked = []
    monkeypatch.setattr(confirm, "ask", lambda *a, **kw: asked.append(a[1]) or False)
    context = window.context
    context.sessions._snapshot = lambda **_kw: {}
    context.sessions.poll_interval = 0.05
    window.navigate("minecraft")
    page = window.pages["minecraft"]
    _wait_scans(qtbot, page)
    java = page.java_panel
    assert java.stack.currentWidget() is java.grid and java.model.rowCount() == 3
    assert "Minecraft Launcher 2.6.2.0" in java.info_label.text()
    assert java.selected_game() is not None and java.play_btn.isEnabled()
    # Ao jogar pela primeira vez, a pré-seleção é perguntada (resposta: agora não).
    target = next(g for g in java.model.games() if g.external_id == "forge1")
    java.grid.select_ids([target.id])
    before = (platforms["work"] / "launcher_profiles.json").read_bytes()
    java.play(target.id)
    assert asked and "Pré-selecionar" in asked[0]
    assert context.settings.get(core_mc.PRESELECT_SETTING) is False
    assert (platforms["work"] / "launcher_profiles.json").read_bytes() == before
    assert platforms["opened"][-1].endswith("!Minecraft")
    assert context.sessions.is_running(target.id)
    assert java.play_btn.text() == "Em execução" and not java.play_btn.isEnabled()

    page.show_tab("curseforge")
    _wait_scans(qtbot, page)
    cf = page.curseforge_panel
    assert cf.model.rowCount() == 2
    assert cf._subtitle(next(g for g in cf.model.games() if g.external_id == CF_GUID)) == "1.21.1 · NeoForge 21.1.224"
    page.show_tab("modrinth")
    _wait_scans(qtbot, page)
    mr = page.modrinth_panel
    pending = next(g for g in mr.model.games() if g.external_id == "local:pendente")
    mr.grid.select_ids([pending.id])
    assert not mr.play_btn.isEnabled()
    page.show_tab("launcher")
    page.show_edition(mc.BEDROCK)
    assert page.bedrock_panel.play_btn.isEnabled()
    assert "1.21.5001.0" in page.bedrock_panel.version_label.text()
    # O resto da biblioteca continua igual; os jogos do Minecraft são jogos comuns.
    assert context.library.count() == 8


def test_page_remove_and_add_back(window, qtbot, platforms, monkeypatch):
    from nexus_play.ui.dialogs import confirm

    monkeypatch.setattr(confirm, "ask", lambda *a, **kw: True)
    window.navigate("minecraft")
    page = window.pages["minecraft"]
    page.show_tab("modrinth")
    _wait_scans(qtbot, page)
    panel = page.modrinth_panel
    game = next(g for g in panel.model.games() if g.external_id == MR_ID)
    menu = page.build_context_menu(game, panel)
    assert any(a.text() == "Remover do Nexus Play…" for a in menu.actions())
    page.remove_game(game)
    assert panel.model.rowCount() == 1 and not panel.removed_bar.isHidden()
    assert (platforms["mr_dir"] / "profiles" / "Undertale" / "options.txt").is_file()
    panel.add_back()
    assert panel.model.rowCount() == 2 and panel.removed_bar.isHidden()


def test_details_and_dialog_for_minecraft_game(window, qtbot, platforms):
    from nexus_play.ui.dialogs.game_dialog import GameDialog

    sync_all(window.context)
    game = next(g for g in window.context.minecraft.games(mc.CURSEFORGE) if g.external_id == CF_GUID)
    window.show_game(game.id)
    details = window.pages["details"]
    texts = [details.info_grid.itemAt(i).widget().text() for i in range(details.info_grid.count())]
    assert "Loader" in texts and "NeoForge 21.1.224" in texts and "Instância do CurseForge" in texts
    dialog = GameDialog(window.context.library, game, window)
    assert not dialog.type_combo.isEnabled() and dialog.target_edit.isReadOnly()
    dialog.target_edit.setText("curseforge://outra-coisa")
    collected = dialog.collect()
    assert collected.launch_target == game.launch_target and collected.install_dir == game.install_dir
    dialog.close()


def test_brand_icons_render(qapp):
    from nexus_play.ui import minecraft_icons

    for name in minecraft_icons.NAMES:
        pm = minecraft_icons.pixmap(name, 32)
        assert not pm.isNull() and not pm.toImage().isNull()


# ============================================================ separação (biblioteca × Minecraft)
def test_minecraft_stays_out_of_main_library(context, platforms):
    from nexus_play.core.models import MINECRAFT_SOURCES, GameQuery

    assert set(MINECRAFT_SOURCES) == set(mc.SOURCES)
    lib = context.library
    steam = lib.platforms.get_or_create("Steam", "store")
    normal = lib.save_game(Game(title="Jogo normal", launch_type="protocol", launch_target="steam://rungameid/1",
                                source="steam", external_id="1", platform_id=steam.id))
    sync_all(context)
    # Nada foi apagado: todos os registros continuam no banco.
    assert lib.count() == 9 and context.db.query_one("SELECT COUNT(*) FROM minecraft_instances")[0] == 8
    # Biblioteca principal, Início e bandeja: só o jogo convencional.
    assert [g.id for g in lib.query(GameQuery(pinned_first=True))] == [normal.id]
    assert [g.id for g in lib.query(GameQuery(view="all", sort="last_played", limit=10))] == [normal.id]
    assert lib.count_library() == 1
    assert lib.query(GameQuery(text="fabric")) == []          # busca também não acha o Minecraft
    platforms_used = {p.name for p in lib.list_platforms() if p.game_count > 0}
    assert platforms_used == {"Steam"}                        # filtro de plataformas sem as do Minecraft
    # Favoritos, categorias e fixação de instâncias não as trazem para a biblioteca.
    cf_game = next(g for g in context.minecraft.games(mc.CURSEFORGE) if g.external_id == CF_GUID)
    lib.set_favorite([cf_game.id], True)
    lib.set_pinned([cf_game.id], True)
    assert [g.id for g in lib.query(GameQuery(view="favorites"))] == []
    assert [g.id for g in lib.query(GameQuery(pinned_first=True))] == [normal.id]
    # Cada aba do Minecraft continua com as próprias instâncias (fixadas primeiro, sem misturar).
    assert context.minecraft.games(mc.CURSEFORGE)[0].id == cf_game.id
    assert {g.source for g in context.minecraft.games(mc.MODRINTH)} == {mc.MODRINTH}
    assert all(g.id != cf_game.id for g in context.minecraft.games(mc.MODRINTH))
    assert len(context.minecraft.games(mc.JAVA)) == 3 and len(context.minecraft.games(mc.BEDROCK)) == 1


def test_library_page_shows_only_conventional_games(window, qtbot, platforms):
    from nexus_play.core.models import MINECRAFT_SOURCES

    context = window.context
    lib = context.library
    normal = lib.save_game(Game(title="Jogo normal", launch_type="url", launch_target="https://example.com/j"))
    sync_all(context)
    window.navigate("library")
    page = window.pages["library"]
    page.reload()
    assert [g.id for g in page.model.games()] == [normal.id]
    assert "1 jogo" in page.subtitle_label.text()
    texts = [page.platform_combo.itemText(i) for i in range(page.platform_combo.count())]
    assert not any(name in texts for name in ("Minecraft Java", "CurseForge", "Modrinth", "Minecraft Bedrock"))
    window.navigate("home")
    home = window.pages["home"]
    home.refresh()
    shown = {g.source for shelf in (home.shelf_recent, home.shelf_favorites, home.shelf_most, home.shelf_added)
             for g in shelf.model.games()}
    assert not shown & set(MINECRAFT_SOURCES)
    # A página Minecraft continua com tudo.
    window.navigate("minecraft")
    mpage = window.pages["minecraft"]
    qtbot.waitUntil(lambda: not mpage._tasks, timeout=10000)
    assert mpage.java_panel.model.rowCount() == 3
    mpage.show_tab("curseforge")
    qtbot.waitUntil(lambda: not mpage._tasks, timeout=10000)
    assert mpage.curseforge_panel.model.rowCount() == 2
    mpage.show_tab("modrinth")
    qtbot.waitUntil(lambda: not mpage._tasks, timeout=10000)
    assert mpage.modrinth_panel.model.rowCount() == 2
