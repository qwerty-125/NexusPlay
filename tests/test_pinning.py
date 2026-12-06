"""Jogos e instâncias fixados no topo (sistema único para todos os tipos de jogo)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt

from nexus_play.core.models import Game, GameQuery
from nexus_play.core.settings import DEFAULTS, SettingsService
from nexus_play.data.database import Database
from nexus_play.integrations import minecraft as mc
from nexus_play.ui.widgets import game_views


def _add(library, title: str, **kw) -> Game:
    kw.setdefault("launch_type", "url")
    kw.setdefault("launch_target", f"https://example.com/{title.replace(' ', '-')}")
    return library.save_game(Game(title=title, **kw))


@pytest.fixture
def games(context, tmp_path):
    lib = context.library
    exe = tmp_path / "jogo.exe"
    exe.write_bytes(b"MZ")
    rom = tmp_path / "jogo.sfc"
    rom.write_bytes(b"rom")
    return {
        "alpha": _add(lib, "Alpha"),
        "bravo": _add(lib, "Bravo", launch_type="executable", launch_target=str(exe)),
        "charlie": _add(lib, "Charlie", launch_type="flashpoint", source="flashpoint",
                        launch_target="11111111-2222-3333-4444-555555555555",
                        external_id="11111111-2222-3333-4444-555555555555"),
        "delta": _add(lib, "Delta", launch_type="emulator", launch_target=str(rom)),
        "echo": _add(lib, "Echo", launch_type="protocol", launch_target="curseforge://launch-game?instanceId=x",
                     source=mc.CURSEFORGE, external_id="0a1b2c3d-1111-2222-3333-444455556666"),
        "echo2": _add(lib, "Echo"),        # mesmo nome: identificado pelo id, não pelo nome
    }


def titles(library, **kw) -> list[str]:
    return [g.title for g in library.query(GameQuery(pinned_first=True, **kw))]


def test_migration_adds_column_without_touching_data(context, games):
    cols = {r[1] for r in context.db.query_all("PRAGMA table_info(games)")}
    assert "pinned_order" in cols
    assert context.db.schema_version() >= 6
    assert all(not g.is_pinned for g in context.library.games.list_all())


def test_pin_moves_to_top_in_pin_order(context, games):
    lib = context.library
    lib.set_pinned([games["delta"].id], True)
    lib.set_pinned([games["bravo"].id], True)
    assert titles(lib)[:2] == ["Delta", "Bravo"]
    # Um novo fixado vai para o fim da fila dos fixados, sem mexer nos anteriores.
    lib.set_pinned([games["echo2"].id], True)
    assert titles(lib)[:3] == ["Delta", "Bravo", "Echo"]
    # Os demais seguem a ordenação escolhida.
    assert titles(lib, sort="title_desc")[3:] == ["Charlie", "Alpha"]
    # Instância do CurseForge fixada continua fora da biblioteca principal.
    lib.set_pinned([games["echo"].id], True)
    assert titles(lib) == ["Delta", "Bravo", "Echo", "Alpha", "Charlie"]
    # Fixar de novo um item já fixado não muda a ordem.
    lib.set_pinned([games["delta"].id], True)
    assert titles(lib)[:3] == ["Delta", "Bravo", "Echo"]


def test_same_name_items_are_independent(context, games):
    lib = context.library
    lib.set_pinned([games["echo2"].id], True)
    assert lib.get(games["echo2"].id).is_pinned and not lib.get(games["echo"].id).is_pinned


def test_unpin_returns_to_normal_order(context, games):
    lib = context.library
    lib.set_pinned([games["charlie"].id, games["alpha"].id], True)
    lib.set_pinned([games["charlie"].id], False)
    assert titles(lib) == ["Alpha", "Bravo", "Charlie", "Delta", "Echo"]
    assert lib.get(games["charlie"].id) is not None           # desafixar não remove


def test_filters_and_search_still_apply(context, games):
    lib = context.library
    lib.set_pinned([games["delta"].id, games["alpha"].id], True)
    lib.set_favorite([games["bravo"].id], True)
    assert titles(lib, text="bra") == ["Bravo"]                 # fixados fora da busca não aparecem
    assert titles(lib, view="favorites") == ["Bravo"]
    lib.set_favorite([games["alpha"].id], True)
    assert titles(lib, view="favorites") == ["Alpha", "Bravo"]
    # Sem pinned_first (Início, estatísticas), a ordem continua a de antes.
    assert [g.title for g in lib.query(GameQuery())][:2] == ["Alpha", "Bravo"]


def test_edit_keeps_pin_and_all_kinds_supported(context, games):
    lib = context.library
    lib.set_pinned([g.id for g in games.values()], True)
    game = lib.get(games["charlie"].id)
    game.title = "Charlie editado"
    lib.games.update(game)
    assert all(lib.get(g.id).is_pinned for g in games.values())


def test_pins_persist_after_reopening(app_paths, context, games):
    context.library.set_pinned([games["delta"].id, games["alpha"].id], True)
    context.settings.set("ui.pin_color", "#22D3EE")
    db = Database(app_paths.database, app_paths.backups).open()
    try:
        order = [r["title"] for r in db.query_all(
            "SELECT title FROM games WHERE pinned_order IS NOT NULL ORDER BY pinned_order")]
        assert order == ["Delta", "Alpha"]
        assert SettingsService(db).get("ui.pin_color") == "#22D3EE"
    finally:
        db.close()


def test_minecraft_section_pinned_first(context, games):
    context.library.set_pinned([games["echo"].id], True)
    other = _add(context.library, "Aaa", launch_type="protocol", launch_target="curseforge://x",
                 source=mc.CURSEFORGE, external_id="9f8e7d6c-aaaa-bbbb-cccc-ddddeeeeffff")
    assert [g.id for g in context.minecraft.games(mc.CURSEFORGE)] == [games["echo"].id, other.id]


def test_default_color_is_yellow():
    assert DEFAULTS["ui.pin_color"].upper() == game_views.DEFAULT_PIN_COLOR.upper() == "#FACC15"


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
    qtbot.waitExposed(win)
    yield win
    context.sessions.shutdown()
    game_views.set_pin_color(None)


def _pin_point(view, game_id) -> QPoint:
    row = view.model().row_of(game_id)
    rect = view.visualRect(view.model().index(row, 0))
    return view.card_delegate.pin_rect(rect).center().toPoint()


def test_card_pin_button_toggles_and_reorders(window, qtbot, games):
    window.navigate("library")
    page = window.pages["library"]
    page.set_view_mode("grid")
    grid = page.grid
    target = games["delta"].id
    opened = []
    window.show_game = lambda gid: opened.append(gid)
    grid.activated_game.disconnect()
    grid.activated_game.connect(lambda gid: opened.append(gid))
    point = _pin_point(grid, target)
    qtbot.mouseMove(grid.viewport(), point)
    qtbot.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert window.context.library.get(target).is_pinned
    assert page.model.game_at(0).id == target                    # foi para o topo
    assert opened == []                                          # não abriu o jogo
    # Duplo clique no alfinete não abre os detalhes.
    point = _pin_point(grid, target)
    qtbot.mouseDClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert opened == []
    # Clique de novo: desafixa e volta à ordem normal.
    state = window.context.library.get(target).is_pinned
    point = _pin_point(grid, target)
    qtbot.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert window.context.library.get(target).is_pinned != state
    if not window.context.library.get(target).is_pinned:
        assert [g.title for g in page.model.games()][:4] == ["Alpha", "Bravo", "Charlie", "Delta"]
    # Clique fora do alfinete continua selecionando normalmente.
    rect = grid.visualRect(page.model.index(page.model.row_of(games["alpha"].id), 0))
    qtbot.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    assert grid.selected_ids() == [games["alpha"].id]
    assert not window.context.library.get(games["alpha"].id).is_pinned


def test_context_menus_offer_pin(window, games):
    window.navigate("library")
    page = window.pages["library"]
    menu = page.build_context_menu([games["alpha"].id])
    action = next(a for a in menu.actions() if a.text() == "Fixar no topo")
    action.trigger()
    assert window.context.library.get(games["alpha"].id).is_pinned
    menu = page.build_context_menu([games["alpha"].id])
    assert any(a.text() == "Desafixar" for a in menu.actions())
    home = window.pages["home"]
    assert any(a.text() == "Desafixar" for a in home.build_game_menu(games["alpha"].id).actions())


def test_pin_color_setting_applies_immediately(window, qtbot, games):
    window.context.library.set_pinned([games["alpha"].id], True)
    window.navigate("settings")
    page = window.pages["settings"]
    page.refresh_info()
    assert "Amarelo (padrão)" in page.pin_color_row.description_label.text()
    assert page.pin_color_reset_btn.isHidden()
    assert page.set_pin_color("#22d3ee")
    assert game_views.pin_color().name().upper() == "#22D3EE"     # sem reiniciar
    assert window.context.settings.get("ui.pin_color") == "#22D3EE"
    assert "#22D3EE" in page.pin_color_preview.styleSheet()
    assert not page.pin_color_reset_btn.isHidden()
    page.set_pin_color(None)
    assert window.context.settings.get("ui.pin_color") == "#FACC15"
    assert game_views.pin_color().name().upper() == "#FACC15"


def test_pinned_card_draws_outline(window, qtbot, games):
    window.navigate("library")
    page = window.pages["library"]
    page.set_view_mode("grid")
    window.context.settings.set("ui.pin_color", "#FF00FF")
    window.context.library.set_pinned([games["alpha"].id], True)
    qtbot.wait(50)
    grid = page.grid
    rect = grid.visualRect(page.model.index(page.model.row_of(games["alpha"].id), 0))
    cover = grid.card_delegate.cover_rect(rect)
    image = grid.viewport().grab().toImage()
    ratio = image.devicePixelRatio()
    # Pixel na borda esquerda da capa, a meia altura: cor do contorno.
    color = image.pixelColor(int((cover.left() + 0.5) * ratio), int(cover.center().y() * ratio))
    assert color.red() > 200 and color.blue() > 200 and color.green() < 80


def test_bedrock_panel_pin_button(window, qtbot, context):
    bedrock = _add(context.library, "Minecraft Bedrock Edition", launch_type="protocol",
                   launch_target=r"shell:AppsFolder\Microsoft.MinecraftUWP_8wekyb3d8bbwe!Game",
                   source=mc.BEDROCK, external_id=mc.BEDROCK_KEY)
    window.navigate("minecraft")
    page = window.pages["minecraft"]
    page.show_edition(mc.BEDROCK)
    panel = page.bedrock_panel
    panel.refresh_view()
    assert panel.pin_btn.text() == "Fixar"
    panel.pin_btn.click()
    assert context.library.get(bedrock.id).is_pinned
    assert panel.pin_btn.text() == "Desafixar" and "border" in panel.card.styleSheet()
