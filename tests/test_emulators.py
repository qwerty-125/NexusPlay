"""Etapa 6: emuladores e players (predefinições, linha de comando, abertura,
ROMs e telas)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from nexus_play.core import emulators as emu
from nexus_play.core.launcher import LaunchError, start_game
from nexus_play.core.library import LibraryError
from nexus_play.core.models import Game, Platform
from nexus_play.core.validation import validate_game
from nexus_play.ui.dialogs import confirm

PYTHONW = Path(sys.executable).with_name("pythonw.exe")
FAKE_EMULATOR = PYTHONW if PYTHONW.is_file() else Path(sys.executable)


def make_exe(folder: Path, name: str = "emulador.exe") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    exe = folder / name
    exe.write_bytes(b"MZ")
    return exe


# ------------------------------------------------------------- extensões
def test_parse_extensions():
    assert emu.parse_extensions(".SFC, smc;*.zip  .sfc") == [".sfc", ".smc", ".zip"]
    assert emu.parse_extensions("") == []
    with pytest.raises(emu.EmulatorError, match="programas do Windows"):
        emu.parse_extensions(".nds .exe")
    with pytest.raises(emu.EmulatorError, match="inválida"):
        emu.parse_extensions(".s/fc")


# ------------------------------------------------- modelo de argumentos
@pytest.mark.parametrize("template, message", [
    ("-b -e", "precisam ter {rom}"),
    ('"{rom}" {jogo}', "Marcador desconhecido"),
    ('-L "{core}" "{rom}"', "núcleo"),
    ("-e {rom}", "entre aspas"),
    ('"{rom}', "aspas sem fechar"),
    ('"{rom}" }', "chaves"),
    ('"{rom}"\n-x', "única linha"),
])
def test_template_errors(template, message):
    with pytest.raises(emu.EmulatorError, match=message):
        emu.validate_template(template)


def test_all_presets_are_valid_except_retroarch_core():
    for p in emu.PRESETS:
        if p.key == "retroarch":
            emu.validate_template(p.args.replace("{core}", r"C:\RA\cores\snes9x_libretro.dll"))
        else:
            emu.validate_template(p.args)
        assert p.kind in emu.PLAYER_KINDS
        assert all(e.startswith(".") for e in p.extensions)


def test_fill_template_placeholders():
    text = emu.fill_template('-x "{rom_dir}" {rom_name} "{rom}" "{emu_dir}"', r"D:\ROMs SNES\Jogo (USA).sfc",
                             r"C:\Emu")
    assert text == r'-x "D:\ROMs SNES" Jogo (USA) "D:\ROMs SNES\Jogo (USA).sfc" "C:\Emu"'
    # Pasta raiz: a barra final é dobrada para não escapar as aspas.
    assert emu.fill_template('"{rom_dir}"', r"D:\jogo.iso", "C:/") == '"D:\\\\"'


# ------------------------------------------------------- linha de comando
@pytest.mark.parametrize("key, expected_args", [
    ("dolphin", '-b -e "{rom}"'),
    ("pcsx2", '-batch -- "{rom}"'),
    ("duckstation", '-batch -- "{rom}"'),
    ("cemu", '-g "{rom}"'),
    ("ppsspp", '"{rom}"'),
    ("firefox", '-new-window "{rom}"'),
    ("chrome", '--new-window "{rom}"'),
])
def test_build_command_presets(tmp_path, key, expected_args):
    exe = make_exe(tmp_path / "Meus Emuladores" / key)
    rom = tmp_path / "Meus Jogos" / "Jogo (USA).iso"
    platform = Platform(name=key, kind=emu.preset(key).kind, executable=str(exe), args_template=emu.preset(key).args)
    cmd = emu.build_command(platform, rom)
    assert cmd.line == subprocess.list2cmdline([str(exe)]) + " " + expected_args.replace("{rom}", str(rom))
    assert cmd.cwd == str(exe.parent)
    # O Windows separa os argumentos como esperado (caminhos com espaço inteiros).
    argv = _split_windows(cmd.line)
    assert argv[0] == str(exe) and argv[-1] == str(rom)


def _split_windows(line: str) -> list[str]:
    import ctypes
    from ctypes import wintypes

    shell32 = ctypes.windll.shell32
    shell32.CommandLineToArgvW.restype = ctypes.POINTER(wintypes.LPWSTR)
    argc = ctypes.c_int()
    argv = shell32.CommandLineToArgvW(line, ctypes.byref(argc))
    try:
        return [argv[i] for i in range(argc.value)]
    finally:
        ctypes.windll.kernel32.LocalFree(argv)


def test_build_command_retroarch_core_and_workdir(tmp_path):
    exe = make_exe(tmp_path / "RetroArch", "retroarch.exe")
    core = exe.parent / "cores" / "snes9x_libretro.dll"
    core.parent.mkdir()
    core.write_bytes(b"MZ")
    assert emu.retroarch_cores(exe) == [core] and emu.core_label(core) == "snes9x"
    wd = tmp_path / "trabalho"
    wd.mkdir()
    platform = Platform(name="SNES", kind="emulator", executable=str(exe), working_dir=str(wd),
                        args_template=f'-L "{core}" "{{rom}}"')
    cmd = emu.build_command(platform, tmp_path / "a b.sfc")
    assert _split_windows(cmd.line)[1:] == ["-L", str(core), str(tmp_path / "a b.sfc")]
    assert cmd.cwd == str(wd)


def test_build_command_errors(tmp_path):
    with pytest.raises(emu.EmulatorError, match="não tem um emulador"):
        emu.build_command(Platform(name="X", kind="emulator"), tmp_path / "r.sfc")
    with pytest.raises(emu.EmulatorError, match="não foi encontrado"):
        emu.build_command(Platform(name="X", kind="emulator", executable=str(tmp_path / "nada.exe")),
                          tmp_path / "r.sfc")
    exe = make_exe(tmp_path)
    with pytest.raises(emu.EmulatorError, match="pasta de trabalho"):
        emu.build_command(Platform(name="X", kind="emulator", executable=str(exe),
                                   working_dir=str(tmp_path / "nao")), tmp_path / "r.sfc")


def test_guess_preset():
    assert emu.guess_preset(r"C:\x\Dolphin.exe").key == "dolphin"
    assert emu.guess_preset(r"C:\x\PPSSPPWindows64.exe").key == "ppsspp"
    assert emu.guess_preset(r"C:\x\outro.exe") is None


# ---------------------------------------------------------------- abertura
def test_start_emulator_game_really_runs(tmp_path):
    """Usa o Python como "emulador": ele grava os argumentos recebidos."""
    script = tmp_path / "Pasta Emulador" / "emu.py"
    script.parent.mkdir()
    out = tmp_path / "saida.txt"
    script.write_text(
        "import sys, os, pathlib\n"
        f"pathlib.Path(r'{out}').write_text('\\n'.join(sys.argv[1:] + [os.getcwd()]), 'utf-8')\n",
        "utf-8")
    rom = tmp_path / "Jogos SNES" / "Jogo (USA) [!].sfc"
    rom.parent.mkdir()
    rom.write_bytes(b"rom")
    platform = Platform(id=7, name="SNES", kind="emulator", executable=str(FAKE_EMULATOR),
                        args_template=f'"{script}" --rom "{{rom}}" "{{rom_name}}"', working_dir=str(script.parent))
    game = Game(title="Jogo", launch_type="emulator", launch_target=str(rom), platform_id=7)
    handle = start_game(game, platforms=lambda pid: platform if pid == 7 else None)
    assert handle.pid and handle.popen is not None
    assert handle.popen.wait(timeout=30) == 0
    assert out.read_text("utf-8").split("\n") == ["--rom", str(rom), "Jogo (USA) [!]", str(script.parent)]


def test_start_emulator_errors(tmp_path):
    rom = tmp_path / "r.sfc"
    game = Game(title="J", launch_type="emulator", launch_target=str(rom), platform_id=1)
    with pytest.raises(LaunchError) as info:
        start_game(game, platforms=lambda pid: None)
    assert info.value.missing_file          # a ROM não existe
    rom.write_bytes(b"x")
    with pytest.raises(LaunchError, match="não tem um emulador ou player definido"):
        start_game(game, platforms=lambda pid: None)
    broken = Platform(id=1, name="SNES", kind="emulator", executable=str(tmp_path / "sumiu.exe"),
                      args_template='"{rom}"')
    with pytest.raises(LaunchError, match="não foi encontrado") as info:
        start_game(game, platforms=lambda pid: broken)
    assert not info.value.missing_file      # o problema é o emulador, não o jogo


def test_validation_of_emulator_games(tmp_path):
    ok = validate_game(Game(title="J", launch_type="emulator", launch_target=str(tmp_path / "j.sfc")))
    assert ok.ok and "launch_target" in ok.warnings
    bad = validate_game(Game(title="J", launch_type="emulator", launch_target=str(tmp_path / "snes9x.exe")))
    assert "não o programa" in bad.errors["launch_target"]
    assert "launch_target" in validate_game(Game(title="J", launch_type="emulator", launch_target="")).errors


# ------------------------------------------------------------- plataformas
def test_save_player_validation_and_names(context, tmp_path):
    lib = context.library
    exe = make_exe(tmp_path / "Snes9x", "snes9x-x64.exe")
    with pytest.raises(LibraryError, match="caminho completo"):
        lib.save_player(Platform(name="SNES", kind="emulator", executable="snes9x.exe", args_template='"{rom}"'))
    with pytest.raises(LibraryError, match="não foi encontrado"):
        lib.save_player(Platform(name="SNES", kind="emulator", executable=str(tmp_path / "x.exe"),
                                 args_template='"{rom}"'))
    with pytest.raises(LibraryError, match="{rom}"):
        lib.save_player(Platform(name="SNES", kind="emulator", executable=str(exe), args_template="-x"))
    with pytest.raises(LibraryError, match="Windows e Navegador|Já existe"):
        lib.save_player(Platform(name="Windows", kind="emulator", executable=str(exe), args_template='"{rom}"'))

    # Plataforma criada antes só com o nome (ex.: por importação) recebe o programa.
    old = lib.platforms.get_or_create("Super Nintendo", "other")
    saved = lib.save_player(Platform(name="super  nintendo", kind="emulator", executable=str(exe),
                                     args_template='"{rom}"', extensions="SFC, smc", preset="snes9x"))
    assert saved.id == old.id and saved.extensions == ".sfc .smc" and saved.preset == "snes9x"
    assert [p.name for p in lib.list_players()] == ["super nintendo"]
    with pytest.raises(LibraryError, match="Já existe"):
        lib.save_player(Platform(name="Super Nintendo", kind="emulator", executable=str(exe),
                                 args_template='"{rom}"'))
    saved.name = "SNES (Snes9x)"
    assert lib.save_player(saved).name == "SNES (Snes9x)"


def test_remove_platform_keeps_games(context, tmp_path):
    lib = context.library
    exe = make_exe(tmp_path)
    platform = lib.save_player(Platform(name="PSP", kind="emulator", executable=str(exe), args_template='"{rom}"'))
    rom = tmp_path / "jogo.iso"
    rom.write_bytes(b"x")
    game = lib.save_game(Game(title="J", launch_type="emulator", launch_target=str(rom)), platform_name="PSP")
    assert game.platform_id == platform.id and lib.get(game.id).install_status == "installed"
    assert lib.platforms.game_counts(platform.id) == {"emulator": 1}
    lib.remove_platform(platform.id)
    assert lib.get(game.id) is not None and lib.get(game.id).platform_id is None
    windows = lib.platforms.get_by_name("Windows")
    with pytest.raises(LibraryError, match="não podem ser removidas"):
        lib.remove_platform(windows.id)


# ---------------------------------------------------------------------- ROMs
def make_roms(root: Path) -> Path:
    (root / "SNES" / "RPG").mkdir(parents=True)
    (root / "SNES" / "Chrono Trigger (USA).sfc").write_bytes(b"x")
    (root / "SNES" / "RPG" / "Earthbound (USA).smc").write_bytes(b"x")
    (root / "SNES" / "leiame.txt").write_text("x")
    (root / "PS1" / "Jogo Dois Discos").mkdir(parents=True)
    disc = root / "PS1" / "Jogo Dois Discos"
    (disc / "Jogo (Disc 1).cue").write_text('FILE "Jogo (Disc 1).bin" BINARY\n  TRACK 01 MODE2/2352\n')
    (disc / "Jogo (Disc 1).bin").write_bytes(b"x")
    (disc / "Jogo (Disc 2).cue").write_text('FILE "Jogo (Disc 2).bin" BINARY\n')
    (disc / "Jogo (Disc 2).bin").write_bytes(b"x")
    (disc / "Jogo.m3u").write_text("Jogo (Disc 1).cue\nJogo (Disc 2).cue\n")
    (root / "PS1" / "Avulso.bin").write_bytes(b"x")
    return root


def test_scan_roms_extensions_and_multidisc(tmp_path):
    root = make_roms(tmp_path / "roms")
    snes = emu.scan_roms(root, [".sfc", ".smc"])
    assert [p.name for p in snes.roms] == ["Chrono Trigger (USA).sfc", "Earthbound (USA).smc"]
    ps1 = emu.scan_roms(root / "PS1", [".cue", ".bin", ".m3u"])
    # Os .cue citados no .m3u e os .bin citados nos .cue ficam de fora.
    assert [p.name for p in ps1.roms] == ["Avulso.bin", "Jogo.m3u"]
    assert emu.scan_roms(root, []).errors and emu.scan_roms(tmp_path / "nao", [".sfc"]).errors


def test_import_roms_no_duplicates(context, tmp_path):
    lib = context.library
    exe = make_exe(tmp_path / "emu")
    platform = lib.save_player(Platform(name="Super Nintendo", kind="emulator", executable=str(exe),
                                        args_template='"{rom}"', extensions=".sfc .smc"))
    root = make_roms(tmp_path / "roms")
    candidates, errors = context.importer.scan_roms(platform, root / "SNES")
    assert not errors and [c.title for c in candidates] == ["Chrono Trigger", "Earthbound"]
    classified = context.importer.classify(candidates)
    report = context.importer.import_candidates(classified)
    assert len(report.added) == 2 and not report.errors
    game = lib.get(report.added[0].id)
    assert game.launch_type == "emulator" and game.platform_id == platform.id
    assert game.platform_name == "Super Nintendo" and game.install_status == "installed"
    again = context.importer.classify(context.importer.scan_roms(platform, root / "SNES")[0])
    assert all(not c.is_new for c in again)


# --------------------------------------------------------------- interface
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


def test_emulator_dialog_presets_and_preview(qtbot, context, tmp_path):
    from nexus_play.ui.dialogs.emulator_dialog import EmulatorDialog

    exe = make_exe(tmp_path / "Dolphin Emu", "Dolphin.exe")
    dlg = EmulatorDialog(context.library, detected={"dolphin": str(exe)})
    qtbot.addWidget(dlg)
    # A predefinição encontrada no computador vem escolhida e preenchida.
    assert dlg.preset().key == "dolphin"
    assert dlg.exe_edit.text() == str(exe) and dlg.args_edit.text() == '-b -e "{rom}"'
    assert dlg.name_edit.text() == "GameCube / Wii (Dolphin)" and ".rvz" in dlg.extensions.values()
    assert dlg.preview_label.text().startswith(subprocess.list2cmdline([str(exe)]) + ' -b -e "')
    dlg.args_edit.setText("-e {rom}")
    assert "aspas" in dlg.preview_label.text()
    assert dlg.try_save() is False and "aspas" in dlg.error_label.text()
    dlg.set_preset("ppsspp")       # args mexidos pelo usuário não são apagados
    assert dlg.args_edit.text() == "-e {rom}"
    dlg.args_edit.setText('-e "{rom}"')
    assert dlg.try_save() is True
    assert dlg.saved.preset == "ppsspp" and dlg.saved.executable == str(exe)


def test_emulator_dialog_retroarch_cores(qtbot, context, tmp_path):
    from nexus_play.ui.dialogs.emulator_dialog import EmulatorDialog

    exe = make_exe(tmp_path / "RetroArch", "retroarch.exe")
    (exe.parent / "cores").mkdir()
    for name in ("snes9x", "mgba"):
        (exe.parent / "cores" / f"{name}_libretro.dll").write_bytes(b"MZ")
    dlg = EmulatorDialog(context.library, detected={})
    qtbot.addWidget(dlg)
    assert dlg.preset().key == "custom"
    dlg.exe_edit.setText(str(exe))        # reconhece o RetroArch pelo nome do programa
    assert dlg.preset().key == "retroarch" and dlg.core_combo.isVisibleTo(dlg)
    assert [dlg.core_combo.itemText(i) for i in range(dlg.core_combo.count())][1:] == ["mgba", "snes9x"]
    assert dlg.try_save() is False and "núcleo" in dlg.error_label.text()
    dlg.core_combo.setCurrentIndex(2)
    core = str(exe.parent / "cores" / "snes9x_libretro.dll")
    assert dlg.args_edit.text() == f'-L "{core}" "{{rom}}"'
    dlg.name_edit.setText("Super Nintendo (RetroArch)")
    dlg.extensions.set_values([".sfc", ".smc"])
    assert dlg.try_save() is True
    edit = EmulatorDialog(context.library, platform=dlg.saved, detected={})
    qtbot.addWidget(edit)
    assert edit.core_combo.currentData() == core and edit.preset().key == "retroarch"


def test_platforms_page_emulators(qtbot, window, context, tmp_path, monkeypatch):
    page = window.pages["platforms"]
    window.navigate("platforms")
    assert page.emu_empty.isVisibleTo(page) and not page.emu_rows
    exe = make_exe(tmp_path / "PPSSPP", "PPSSPPWindows64.exe")
    platform = context.library.save_player(Platform(name="PSP (PPSSPP)", kind="emulator", executable=str(exe),
                                                    args_template='"{rom}"', extensions=".iso .cso"))
    assert platform.id in page.emu_rows and not page.emu_empty.isVisibleTo(page)
    assert str(exe) in page.emu_rows[platform.id].description_label.text()

    # Adicionar jogos: procura na pasta escolhida e abre a revisão.
    roms = tmp_path / "PSP"
    roms.mkdir()
    (roms / "Jogo A.iso").write_bytes(b"x")
    calls = []
    monkeypatch.setattr(window, "open_import", lambda **kw: calls.append(kw) or 1)
    assert page.add_roms(platform.id, str(roms)) == 1
    assert calls[0]["roms"][0].id == platform.id and calls[0]["roms"][1] == str(roms)

    exe.unlink()
    page.refresh_emulators()
    assert "não encontrado" in page.emu_rows[platform.id].description_label.text()

    monkeypatch.setattr(confirm, "ask", lambda *a, **k: False)
    assert page.remove_emulator(platform.id) is False
    monkeypatch.setattr(confirm, "ask", lambda *a, **k: True)
    assert page.remove_emulator(platform.id) is True
    assert not context.library.list_players() and not page.emu_rows


def test_import_dialog_scans_roms(qtbot, context, tmp_path):
    from nexus_play.ui.dialogs.import_dialog import ImportDialog

    exe = make_exe(tmp_path / "emu")
    platform = context.library.save_player(Platform(name="Super Nintendo", kind="emulator", executable=str(exe),
                                                    args_template='"{rom}"', extensions=".sfc .smc"))
    root = make_roms(tmp_path / "roms")
    dlg = ImportDialog(context)
    qtbot.addWidget(dlg)
    dlg.scan_roms(platform, str(root))
    qtbot.waitUntil(lambda: dlg.pages.currentWidget() is dlg.review_page, timeout=10000)
    assert [c.title for c in dlg.candidates] == ["Chrono Trigger", "Earthbound"]
    assert dlg.import_selected()
    assert {g.platform_name for g in dlg.report.added} == {"Super Nintendo"}


def test_game_dialog_emulator_type(qtbot, context, tmp_path):
    from nexus_play.ui.dialogs.game_dialog import GameDialog

    lib = context.library
    rom = tmp_path / "Super Metroid (USA).sfc"
    rom.write_bytes(b"x")
    dlg = GameDialog(lib)
    qtbot.addWidget(dlg)
    dlg.type_combo.setCurrentIndex(dlg.type_combo.findData("emulator"))
    form, holder = dlg._rows["emulator"]
    assert form.isRowVisible(holder) and not dlg._rows["platform"][0].isRowVisible(dlg._rows["platform"][1])
    dlg.target_edit.setText(str(rom))
    dlg._suggest_from_target(str(rom))
    assert dlg.title_edit.text() == "Super Metroid"
    assert dlg.try_save() is False and "Configure um emulador" in dlg._field_errors["emulator"].text()

    exe = make_exe(tmp_path / "emu")
    platform = lib.save_player(Platform(name="Super Nintendo", kind="emulator", executable=str(exe),
                                        args_template='"{rom}"', extensions=".sfc"))
    dlg2 = GameDialog(lib)
    qtbot.addWidget(dlg2)
    dlg2.type_combo.setCurrentIndex(dlg2.type_combo.findData("emulator"))
    dlg2.target_edit.setText(str(rom))
    dlg2.title_edit.setText("Super Metroid")
    assert dlg2.try_save() is False and "Escolha o emulador" in dlg2._field_errors["emulator"].text()
    dlg2.emulator_combo.setCurrentIndex(dlg2.emulator_combo.findData(platform.id))
    assert dlg2.try_save() is True
    saved = lib.get(dlg2.saved_game.id)
    assert saved.launch_type == "emulator" and saved.platform_id == platform.id

    edit = GameDialog(lib, saved)
    qtbot.addWidget(edit)
    assert edit.launch_type() == "emulator" and edit.emulator_combo.currentData() == platform.id


def test_emulator_game_launch_through_sessions(qtbot, context, tmp_path):
    """Do botão Jogar até o fim: a sessão acompanha o processo do emulador."""
    script = tmp_path / "emu.py"
    script.write_text("import time; time.sleep(0.5)\n", "utf-8")
    platform = context.library.save_player(Platform(
        name="Teste", kind="emulator", executable=str(FAKE_EMULATOR), args_template=f'"{script}" "{{rom}}"'))
    rom = tmp_path / "jogo.rom"
    rom.write_bytes(b"x")
    game = context.library.save_game(Game(title="J", launch_type="emulator", launch_target=str(rom)),
                                     platform_name=platform.name)
    result = context.sessions.launch(game.id)
    assert result.tracked
    qtbot.waitUntil(lambda: not context.sessions.is_running(game.id), timeout=20000)


@pytest.mark.skipif(not Path("C:/RetroArch-Win64/retroarch.exe").is_file(),
                    reason="RetroArch não instalado em C:\\RetroArch-Win64")
def test_real_retroarch_cores_read_only():
    cores = emu.retroarch_cores("C:/RetroArch-Win64/retroarch.exe")
    assert cores and all(c.name.endswith("_libretro.dll") for c in cores)


def test_migration_adds_emulator_columns(context):
    cols = {r[1] for r in context.db.query_all("PRAGMA table_info(platforms)")}
    assert {"extensions", "preset"} <= cols
    assert context.db.schema_version() >= 4


# ------------------------------------------------- várias extensões por emulador
def test_normalize_and_validate_extension_fields():
    assert emu.normalize_extension("SMC") == ".smc" and emu.normalize_extension("*.Sfc") == ".sfc"
    assert emu.validate_extension_fields([".smc", "SFC", "", "smc", ".s/fc", ".exe"]) == [
        None, None, "Preencha ou remova este campo.", "A extensão .smc já foi adicionada.",
        "Extensão inválida: .s/fc. Use letras e números (ex.: .sfc).",
        "A extensão .exe é de programas do Windows, não de jogos de emulador."]
    assert emu.parse_extensions([".smc", "sfc", ".SMC"]) == [".smc", ".sfc"]
    # Formato antigo (um texto só) continua sendo lido.
    legacy = Platform(name="X", kind="emulator", extensions=".sfc .smc")
    assert emu.extensions_of(legacy) == [".sfc", ".smc"]
    assert emu.extensions_of(Platform(name="X", kind="emulator", extensions="lixo/!")) == []


def test_players_for_file_recognizes_any_extension(tmp_path):
    exe = make_exe(tmp_path)
    snes = Platform(name="SNES", kind="emulator", executable=str(exe), extensions=".smc .sfc .fig")
    gba = Platform(name="GBA", kind="emulator", executable=str(exe), extensions=".gba")
    for name in ("a.smc", "b.SFC", "c.fig"):
        assert emu.players_for_file([gba, snes], tmp_path / name) == [snes]
    assert emu.players_for_file([gba, snes], tmp_path / "d.gba") == [gba]
    assert emu.players_for_file([gba, snes], tmp_path / "e.txt") == []


def test_extensions_editor_add_edit_remove(qtbot):
    from nexus_play.ui.dialogs.emulator_dialog import ExtensionsEditor

    ed = ExtensionsEditor()
    qtbot.addWidget(ed)
    ed.show()
    assert not ed.rows and ed.empty_label.isVisible()
    ed.add_btn.click()
    ed.add_btn.click()
    ed.add_btn.click()
    assert [r[1].text() for r in ed.rows] == ["Tipo de arquivo 1:", "Tipo de arquivo 2:", "Tipo de arquivo 3:"]
    assert not ed.empty_label.isVisible()
    for row, text in zip(ed.rows, ("SMC", "sfc", "")):
        row[2].setText(text)
        row[2].editingFinished.emit()
    assert ed.texts() == [".smc", ".sfc", ""]       # padronizadas com ponto
    assert ed.validate() is False and not ed.rows[2][3].isHidden()
    ed.rows[2][2].setText(".SMC")
    assert ed.rows[2][3].isHidden()                  # o erro some ao editar
    assert ed.validate() is False and "já foi adicionada" in ed.rows[2][3].text()
    ed.remove_field(ed.rows[2][0])                   # remover individualmente
    assert ed.validate() is True and ed.values() == [".smc", ".sfc"]
    ed.remove_field(ed.rows[0][0])
    assert [r[1].text() for r in ed.rows] == ["Tipo de arquivo 1:"] and ed.values() == [".sfc"]


def test_dialog_saves_multiple_extensions_and_reopens(qtbot, context, tmp_path):
    from nexus_play.ui.dialogs.emulator_dialog import EmulatorDialog

    exe = make_exe(tmp_path / "RetroArch", "retroarch.exe")
    core = exe.parent / "cores" / "snes9x_libretro.dll"
    core.parent.mkdir()
    core.write_bytes(b"MZ")
    dlg = EmulatorDialog(context.library, detected={})
    qtbot.addWidget(dlg)
    dlg.show()
    dlg.exe_edit.setText(str(exe))
    dlg.core_combo.setCurrentIndex(1)
    dlg.name_edit.setText("SNES (RetroArch)")
    for text in ("smc", ".sfc", "FIG"):
        dlg.extensions.add_field(text)
    dlg.extensions.add_btn.click()                       # campo vazio
    assert dlg.try_save() is False and "Corrija os tipos" in dlg.error_label.text()
    dlg.extensions.add_field("sfc")                      # repetida
    dlg.extensions.remove_field(dlg.extensions.rows[3][0])
    assert dlg.try_save() is False and "já foi adicionada" in dlg.extensions.rows[3][3].text()
    dlg.extensions.remove_field(dlg.extensions.rows[3][0])
    assert dlg.try_save() is True
    assert dlg.saved.extensions == ".smc .sfc .fig"
    # Persistência: lida de novo do banco, em outra janela.
    stored = context.library.platforms.get(dlg.saved.id)
    assert stored.extensions == ".smc .sfc .fig"
    edit = EmulatorDialog(context.library, platform=stored, detected={})
    qtbot.addWidget(edit)
    assert edit.extensions.values() == [".smc", ".sfc", ".fig"] and len(edit.extensions.rows) == 3
    assert len(context.library.list_players()) == 1      # sem entradas duplicadas


def test_legacy_extensions_are_kept_when_editing(qtbot, context, tmp_path):
    """Plataforma salva no formato antigo abre com um campo por extensão e não perde nada."""
    from nexus_play.ui.dialogs.emulator_dialog import EmulatorDialog

    exe = make_exe(tmp_path)
    context.db.execute("INSERT INTO platforms (name, kind, executable, args_template, extensions, created_at, "
                       "updated_at) VALUES ('Antigo', 'emulator', ?, '\"{rom}\"', '.gba .gb,.gbc', 'x', 'x')",
                       (str(exe),))
    old = context.library.platforms.get_by_name("Antigo")
    dlg = EmulatorDialog(context.library, platform=old, detected={})
    qtbot.addWidget(dlg)
    assert dlg.extensions.values() == [".gba", ".gb", ".gbc"]
    assert dlg.try_save() is True and dlg.saved.extensions == ".gba .gb .gbc"
    assert len(context.library.list_players()) == 1


def test_import_files_recognized_by_any_extension(context, tmp_path):
    lib = context.library
    exe = make_exe(tmp_path / "emu")
    platform = lib.save_player(Platform(name="Super Nintendo", kind="emulator", executable=str(exe),
                                        args_template='"{rom}"', extensions=".smc .sfc .fig"))
    files = []
    for name in ("A (USA).smc", "B.sfc", "C.FIG"):
        f = tmp_path / "roms" / name
        f.parent.mkdir(exist_ok=True)
        f.write_bytes(b"x")
        files.append(str(f))
    candidates, errors = context.importer.scan_paths(files)
    assert not errors and [c.title for c in candidates] == ["A", "B", "C"]
    assert all(c.launch_type == "emulator" and c.platform_name == "Super Nintendo" for c in candidates)
    report = context.importer.import_candidates(context.importer.classify(candidates))
    assert len(report.added) == 3 and {g.platform_id for g in report.added} == {platform.id}


def test_game_dialog_suggests_emulator_by_extension(qtbot, context, tmp_path):
    from nexus_play.ui.dialogs.game_dialog import GameDialog

    lib = context.library
    exe = make_exe(tmp_path / "emu")
    gba = lib.save_player(Platform(name="GBA", kind="emulator", executable=str(exe), args_template='"{rom}"', extensions=".gba"))
    snes = lib.save_player(Platform(name="SNES", kind="emulator", executable=str(exe),
                                    args_template='"{rom}"', extensions=".smc .sfc .fig"))
    rom = tmp_path / "Jogo.fig"
    rom.write_bytes(b"x")
    dlg = GameDialog(lib)
    qtbot.addWidget(dlg)
    dlg.type_combo.setCurrentIndex(dlg.type_combo.findData("emulator"))
    dlg.target_edit.setText(str(rom))
    dlg._suggest_from_target(str(rom))
    assert dlg.emulator_combo.currentData() == snes.id and gba.id != snes.id

