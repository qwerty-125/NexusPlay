import sys
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage

from nexus_play.core.library import KEEP, REMOVE, LibraryError
from nexus_play.core.models import Game, GameQuery
from nexus_play.core.text import format_duration, format_release, normalize, sort_key
from nexus_play.core.validation import normalize_release_date, parse_genres, validate_game
from nexus_play.data.repositories.categories import CategoryError
from nexus_play.integrations.exe_info import read_version_info, suggest_title

PYTHON_EXE = Path(sys.executable)


def make_image(path: Path, w: int, h: int, color: str = "#336699") -> Path:
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    assert img.save(str(path))
    return path


def url_game(title: str, **kw) -> Game:
    return Game(title=title, launch_type="url", launch_target=kw.pop("url", "https://exemplo.com/jogo"), **kw)


@pytest.fixture
def lib(context, qapp):
    return context.library


# ------------------------------------------------------------------- texto
def test_normalize_and_sort_key():
    assert normalize("  Pokémon   AÇÃO ") == "pokemon acao"
    assert sort_key("The Witcher 3") == "witcher 3"
    assert sort_key("O Senhor dos Anéis") == "senhor dos aneis"
    assert sort_key("A") == "a"


def test_format_helpers():
    assert format_duration(0) == "Nunca jogado"
    assert format_duration(59) == "menos de 1 min"
    assert format_duration(3600 + 5 * 60) == "1 h 5 min"
    assert format_release("2004-05-17") == "17/05/2004"


# --------------------------------------------------------------- validação
@pytest.mark.parametrize("text,expected", [
    ("2004", "2004"), ("05/2004", "2004-05"), ("17/05/2004", "2004-05-17"),
    ("2004-5-7", "2004-05-07"), ("", None), (None, None),
])
def test_release_date_normalization(text, expected):
    assert normalize_release_date(text) == expected


@pytest.mark.parametrize("text", ["31/02/2004", "13/2004", "1800", "ontem", "2004/05"])
def test_release_date_invalid(text):
    with pytest.raises(ValueError):
        normalize_release_date(text)


def test_parse_genres_dedup():
    assert parse_genres("Ação, aventura; ação ,  , RPG") == ["Ação", "aventura", "RPG"]


def test_validate_game_rules(tmp_path):
    assert "title" in validate_game(url_game("  ")).errors
    assert "launch_target" in validate_game(url_game("X", url="ftp://x")).errors
    assert validate_game(url_game("X")).ok
    proto = Game(title="TF2", launch_type="protocol", launch_target="steam://rungameid/440")
    assert validate_game(proto).ok
    bad_proto = Game(title="X", launch_type="protocol", launch_target="https://x.com")
    assert "launch_target" in validate_game(bad_proto).errors
    rel = Game(title="X", launch_type="executable", launch_target="jogo.exe")
    assert "launch_target" in validate_game(rel).errors
    txt = Game(title="X", launch_type="executable", launch_target=str(tmp_path / "a.txt"))
    assert "launch_target" in validate_game(txt).errors
    missing = Game(title="X", launch_type="executable", launch_target=str(tmp_path / "nao.exe"))
    result = validate_game(missing)
    assert result.ok and "launch_target" in result.warnings
    ok = Game(title="X", launch_type="executable", launch_target=str(PYTHON_EXE))
    assert validate_game(ok).ok and not validate_game(ok).warnings
    assert "release_date" in validate_game(url_game("X", release_date="99/99/9999")).errors


# -------------------------------------------------------------- repositório
def test_add_get_update(lib):
    game = lib.save_game(url_game("Jogo Web", developer="Estúdio", genres=["Puzzle"]), platform_name=None)
    assert game.id and game.platform_name == "Navegador"
    assert game.genres == ["Puzzle"] and game.added_at
    game.title = "Jogo Web 2"
    game.genres = ["Ação", "Puzzle"]
    updated = lib.save_game(game)
    assert updated.title == "Jogo Web 2" and updated.genres == ["Ação", "Puzzle"]
    assert lib.count() == 1


def test_executable_game_status_and_icon(lib):
    game = lib.save_game(Game(title="Python", launch_type="executable", launch_target=str(PYTHON_EXE)))
    assert game.install_status == "installed"
    assert game.platform_name == "Windows"
    assert game.icon_path and lib.assets.exists(game.icon_path)


def test_missing_executable_marked(lib, tmp_path):
    game = lib.save_game(Game(title="Sumido", launch_type="executable", launch_target=str(tmp_path / "x.exe")))
    assert game.install_status == "missing"


def test_invalid_game_rejected(lib):
    with pytest.raises(LibraryError):
        lib.save_game(url_game(""))
    assert lib.count() == 0


def test_search_accent_insensitive_and_multiword(lib):
    lib.save_game(url_game("Pokémon Aventura", developer="Game Freak"))
    lib.save_game(url_game("Corrida Maluca", genres=["Corrida"]))
    titles = lambda q: [g.title for g in lib.query(GameQuery(text=q))]  # noqa: E731
    assert titles("pokemon") == ["Pokémon Aventura"]
    assert titles("POKÉ freak") == ["Pokémon Aventura"]
    assert titles("corrida") == ["Corrida Maluca"]
    assert titles("50%") == []


def test_sorting_and_views(lib):
    a = lib.save_game(url_game("The Beta"))
    b = lib.save_game(url_game("Alpha", release_date="2010"))
    c = lib.save_game(url_game("Gama", release_date="2015"))
    assert [g.title for g in lib.query(GameQuery(sort="title"))] == ["Alpha", "The Beta", "Gama"]
    assert [g.title for g in lib.query(GameQuery(sort="title_desc"))] == ["Gama", "The Beta", "Alpha"]
    assert [g.title for g in lib.query(GameQuery(sort="release"))][:2] == ["Gama", "Alpha"]
    lib.set_favorite([b.id], True)
    lib.set_hidden([c.id], True)
    assert [g.title for g in lib.query(GameQuery(view="favorites"))] == ["Alpha"]
    assert [g.title for g in lib.query(GameQuery(view="hidden"))] == ["Gama"]
    assert c.id not in [g.id for g in lib.query()]
    assert a.id in [g.id for g in lib.query(GameQuery(view="never_played"))]


def test_platform_and_genre_filters(lib):
    lib.save_game(url_game("A", genres=["RPG"]), platform_name="Minha Plataforma")
    lib.save_game(url_game("B", genres=["Ação"]))
    plat = next(p for p in lib.list_platforms() if p.name == "Minha Plataforma")
    assert [g.title for g in lib.query(GameQuery(platform_id=plat.id))] == ["A"]
    assert [g.title for g in lib.query(GameQuery(genre="rpg"))] == ["A"]
    assert lib.list_genres() == ["Ação", "RPG"]


def test_categories_crud_and_membership(lib):
    cat = lib.add_category("Favoritos de infância")
    assert cat.color
    with pytest.raises(CategoryError):
        lib.add_category("favoritos DE infância")
    with pytest.raises(CategoryError):
        lib.add_category("   ")
    g1 = lib.save_game(url_game("A", category_ids=[cat.id]))
    g2 = lib.save_game(url_game("B"))
    lib.set_category_membership([g2.id], cat.id, True)
    assert [g.title for g in lib.query(GameQuery(category_id=cat.id))] == ["A", "B"]
    assert lib.list_categories()[0].game_count == 2
    lib.update_category(cat.id, "Clássicos", "#ff0000")
    assert lib.list_categories()[0].name == "Clássicos"
    assert lib.list_categories()[0].color == "#FF0000"
    lib.delete_category(cat.id)
    assert lib.list_categories() == []
    assert lib.get(g1.id).category_ids == []  # jogo permanece
    assert lib.count() == 2


def test_category_ordering(lib):
    a = lib.add_category("A")
    b = lib.add_category("B")
    lib.move_category(b.id, -1)
    assert [c.name for c in lib.list_categories()] == ["B", "A"]
    lib.move_category(b.id, -1)  # já é o primeiro
    assert [c.name for c in lib.list_categories()] == ["B", "A"]
    assert a.id


def test_duplicates(lib):
    g = lib.save_game(url_game("A", url="https://x.com/j"))
    assert [d.id for d in lib.duplicates_of(url_game("B", url="HTTPS://X.COM/j"))] == [g.id]
    assert lib.duplicates_of(g) == []


# ------------------------------------------------------------------ imagens
def test_cover_import_replace_remove(lib, tmp_path):
    big = make_image(tmp_path / "capa.png", 1600, 2400)
    game = lib.save_game(url_game("Com capa"), cover=big)
    first = lib.assets.absolute(game.cover_path)
    assert first.is_file() and first.suffix in (".webp", ".png")
    stored = QImage(str(first))
    assert stored.width() <= 800 and stored.height() <= 1200
    assert big.is_file()  # original intacto

    other = make_image(tmp_path / "capa2.png", 300, 450, "#990000")
    game = lib.save_game(game, cover=other)
    assert not first.exists()  # a antiga foi apagada
    second = lib.assets.absolute(game.cover_path)
    game = lib.save_game(game, cover=REMOVE)
    assert game.cover_path is None and not second.exists()
    game = lib.save_game(game, cover=KEEP)
    assert game.cover_path is None


def test_invalid_image_rejected(lib, tmp_path):
    fake = tmp_path / "falsa.png"
    fake.write_bytes(b"nao e imagem")
    with pytest.raises(LibraryError):
        lib.save_game(url_game("X"), cover=fake)
    assert lib.count() == 0


def test_remove_games_cleans_assets_only(lib, tmp_path):
    cover = make_image(tmp_path / "c.png", 200, 300)
    game = lib.save_game(Game(title="Py", launch_type="executable", launch_target=str(PYTHON_EXE)), cover=cover)
    files = [lib.assets.absolute(game.cover_path), lib.assets.absolute(game.icon_path)]
    lib.assets.load_thumbnail(game.cover_path, 100, 150)
    removed = lib.remove_games([game.id])
    assert [g.id for g in removed] == [game.id]
    assert all(not f.exists() for f in files)
    assert list(lib.assets.paths.thumbs.iterdir()) == []
    assert PYTHON_EXE.exists()  # o executável nunca é tocado
    assert cover.exists()


def test_thumbnail_crop_and_cache(lib, tmp_path):
    rel = lib.assets.import_image(make_image(tmp_path / "w.png", 1000, 500), "cover")
    thumb = lib.assets.load_thumbnail(rel, 200, 300)
    assert (thumb.width(), thumb.height()) == (200, 300)
    assert len(list(lib.assets.paths.thumbs.iterdir())) == 1
    again = lib.assets.load_thumbnail(rel, 200, 300)
    assert (again.width(), again.height()) == (200, 300)
    assert lib.assets.load_thumbnail("../../fora.png", 10, 10).isNull()


def test_asset_path_traversal_blocked(lib):
    assert lib.assets.absolute("../nexus.db") is None


# ------------------------------------------------------------------ exe info
def test_exe_version_info():
    info = read_version_info(PYTHON_EXE)
    assert info.get("CompanyName") == "Python Software Foundation"
    assert suggest_title(PYTHON_EXE, info) == "Python"
    assert read_version_info(Path("C:/nao/existe.exe")) == {}


def test_suggest_title_falls_back_to_folder(tmp_path):
    exe = tmp_path / "Meu Jogo" / "game.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    assert suggest_title(exe, {}) == "Meu Jogo"


def test_migration_0002_backfills_search(database, context, qapp):
    database.execute(
        "INSERT INTO games (title, launch_type, launch_target, added_at, updated_at, search_text)"
        " VALUES ('Ação Total', 'url', 'https://a.b', 'now', 'now', '')"
    )
    from nexus_play.core.library import LibraryService

    service = LibraryService(database, context.assets)
    assert [g.title for g in service.query(GameQuery(text="acao"))] == ["Ação Total"]
