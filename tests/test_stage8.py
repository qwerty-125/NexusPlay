"""Etapa 8 — recursos adicionais: backup completo e restauração, exportação e
importação da lista (JSON/CSV), estatísticas, temas, atalhos, bandeja,
iniciar com o Windows, desempenho e visualizador de logs."""

from __future__ import annotations

import json
import subprocess
import sys
import uuid
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage

from nexus_play.core import backup as fb
from nexus_play.core import library_io as lio
from nexus_play.core import logs, stats
from nexus_play.core.models import Game, Platform
from nexus_play.core.performance import PriorityController, folder_size, prune_thumbnails
from nexus_play.integrations import windows
from nexus_play.ui import shortcuts as sc
from nexus_play.ui.theme import DARK, THEMES, accent_problem, build_palette, contrast_ratio, text_on


# ============================================================== utilidades
def make_image(path: Path, color: str = "#3366CC", size=(64, 96)) -> Path:
    image = QImage(size[0], size[1], QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    assert image.save(str(path))
    return path


def add_game(context, title: str, target: str | None = None, **fields) -> Game:
    launch_type = fields.pop("launch_type", "url")
    game = Game(title=title, launch_type=launch_type,
                launch_target=target or f"https://example.com/{uuid.uuid4().hex[:8]}", **fields)
    return context.library.save_game(game, extract_icon=False, **_images(fields))


def _images(_fields) -> dict:
    return {}


def local_iso(dt: datetime) -> str:
    """Hora local -> ISO em UTC (como o app grava as sessões)."""
    return dt.astimezone().astimezone(timezone.utc).replace(microsecond=0).isoformat()


def session(start: datetime, seconds: int, reason: str = "normal") -> dict:
    end = start + timedelta(seconds=seconds)
    return {"started_at": local_iso(start), "ended_at": local_iso(end), "duration_seconds": seconds,
            "ended_reason": reason, "exit_code": 0}


def populate(context, tmp_path: Path) -> dict:
    """Biblioteca de exemplo com capa, categoria, emulador e histórico."""
    lib = context.library
    cat = lib.add_category("Favoritos de sábado", "#E5484D")
    emulator = Platform(name="Meu Emulador", kind="emulator", executable=str(tmp_path / "emu" / "emu.exe"),
                        args_template='"{rom}"', extensions=".gba")
    lib.platforms.save_player(emulator)
    cover = make_image(tmp_path / "capa.png", "#AA3311")
    background = make_image(tmp_path / "fundo.png", "#113355", (160, 90))
    first = lib.save_game(
        Game(title="Aventura Azul", launch_type="executable", launch_target=r"C:\Jogos\Azul\azul.exe",
             developer="Estúdio X", genres=["Ação", "Aventura"], rating=4, is_favorite=True,
             description="Um jogo.", notes="=SOMA(1;2)", category_ids=[cat.id], play_count=3),
        cover=cover, background=background, extract_icon=False)
    second = lib.save_game(
        Game(title="Corrida Rom", launch_type="emulator", launch_target=r"D:\Roms\corrida.gba",
             play_count=1),
        platform_name="Meu Emulador", extract_icon=False)
    third = lib.save_game(Game(title="Site Jogo", launch_type="url", launch_target="https://jogo.example.com",
                               is_hidden=True), extract_icon=False)
    repo = context.sessions.repo
    base = datetime(2026, 3, 10, 20, 0)
    repo.import_sessions(first.id, [session(base, 3600), session(base + timedelta(days=1), 1800),
                                    session(base + timedelta(days=2), 5, "too_short")])
    repo.import_sessions(second.id, [session(base + timedelta(days=3), 600, "crash")])
    return {"first": lib.get(first.id), "second": lib.get(second.id), "third": lib.get(third.id),
            "category": cat}


def asset_files(paths) -> dict[str, bytes]:
    result = {}
    for folder in fb.ASSET_DIRS:
        base = paths.assets / folder
        if base.is_dir():
            for f in base.iterdir():
                result[f"{folder}/{f.name}"] = f.read_bytes()
    return result


# ====================================================== backup completo
def test_full_backup_round_trip(context, app_paths, tmp_path, qapp):
    data = populate(context, tmp_path)
    before_files = asset_files(app_paths)
    assert len(before_files) == 2
    archive, manifest = fb.create_full_backup(context.db, app_paths, app_version="t")
    assert archive.parent == app_paths.backups and archive.name.endswith("-completo.nexusbackup")
    assert manifest.games == 3 and manifest.sessions == 4 and manifest.categories == 1
    assert manifest.image_count == 2
    assert not list(app_paths.backups.glob("*.parcial"))
    assert [b.path for b in fb.list_full_backups(app_paths.backups)] == [archive]

    # Muda tudo depois do backup: remove um jogo (e a capa), cria outro, apaga a categoria.
    context.library.remove_games([data["first"].id])
    add_game(context, "Jogo Novo")
    context.library.delete_category(data["category"].id)
    assert asset_files(app_paths) == {}
    (app_paths.thumbs / "velha.webp").write_bytes(b"x")

    result = fb.restore_full_backup(context.db, app_paths, archive, app_version="t")
    assert result.manifest.games == 3
    assert result.safety_backup.is_file() and "pre-restauracao" in result.safety_backup.name

    titles = sorted(g.title for g in context.library.query_all_for_import())
    assert titles == ["Aventura Azul", "Corrida Rom", "Site Jogo"]
    restored = context.library.get(data["first"].id)
    assert restored.playtime_seconds == 5400 and restored.cover_path == data["first"].cover_path
    assert restored.category_ids == [data["category"].id]
    assert [c.name for c in context.library.list_categories()] == ["Favoritos de sábado"]
    assert asset_files(app_paths) == before_files            # imagens idênticas, byte a byte
    assert not (app_paths.thumbs / "velha.webp").exists()    # miniaturas antigas descartadas
    assert not list(app_paths.root.glob(".restauracao-*"))   # pasta temporária apagada
    assert context.db.quick_check()

    # O backup de segurança devolve o estado de antes da restauração.
    fb.restore_full_backup(context.db, app_paths, result.safety_backup)
    titles = sorted(g.title for g in context.library.query_all_for_import())
    assert titles == ["Corrida Rom", "Jogo Novo", "Site Jogo"]
    assert asset_files(app_paths) == {}


def test_full_backup_to_chosen_path_and_verify(context, app_paths, tmp_path, qapp):
    populate(context, tmp_path)
    target = tmp_path / "fora" / "meu backup"
    archive, manifest = fb.create_full_backup(context.db, app_paths, target)
    assert archive.name == "meu backup.nexusbackup" and archive.is_file()
    checked = fb.verify_full_backup(archive, context.db.latest_schema(), tmp_path)
    assert checked.files == manifest.files
    assert not list(tmp_path.glob(".verificacao-*"))
    with zipfile.ZipFile(archive) as z:
        names = set(z.namelist())
        assert names == set(manifest.files) | {"manifest.json"}
        assert all(not n.startswith("assets/thumbs") for n in names)


def _rewrite(archive: Path, out: Path, *, replace: dict[str, bytes] | None = None,
             extra: dict[str, bytes] | None = None, manifest_edit=None) -> Path:
    with zipfile.ZipFile(archive) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "manifest.json" and manifest_edit:
                doc = json.loads(data)
                manifest_edit(doc)
                data = json.dumps(doc).encode()
            elif replace and name in replace:
                data = replace[name]
            dst.writestr(name, data)
        for name, data in (extra or {}).items():
            dst.writestr(name, data)
    return out


def test_restore_rejects_bad_archives_without_touching_data(context, app_paths, tmp_path, qapp):
    populate(context, tmp_path)
    archive, manifest = fb.create_full_backup(context.db, app_paths)
    image = next(n for n in manifest.files if n.startswith("assets/"))
    latest = context.db.latest_schema()

    def add_evil(doc):
        doc["files"]["../../fora.txt"] = {"size": 1, "sha256": "0"}

    def newer(doc):
        doc["schema_version"] = latest + 5

    def newer_format(doc):
        doc["format_version"] = 99

    cases = {
        "danificado": _rewrite(archive, tmp_path / "a.nexusbackup", replace={image: b"outra coisa"}),
        "inesperado": _rewrite(archive, tmp_path / "b.nexusbackup", extra={"../fora.txt": b"x"}),
        "inesperado ": _rewrite(archive, tmp_path / "c.nexusbackup", manifest_edit=add_evil),
        "mais nova": _rewrite(archive, tmp_path / "d.nexusbackup", manifest_edit=newer),
        "mais nova ": _rewrite(archive, tmp_path / "e.nexusbackup", manifest_edit=newer_format),
    }
    not_zip = tmp_path / "f.nexusbackup"
    not_zip.write_bytes(b"nada a ver")
    cases["danificado "] = not_zip
    db_bad = tmp_path / "g.nexusbackup"
    _rewrite(archive, db_bad, replace={"nexus.db": b"SQLite format 3\x00" + b"\x00" * 100},
             manifest_edit=lambda d: d["files"].__setitem__(
                 "nexus.db", {"size": 116, "sha256": __import__("hashlib").sha256(
                     b"SQLite format 3\x00" + b"\x00" * 100).hexdigest()}))
    cases["banco"] = db_bad

    before = sorted(g.title for g in context.library.query_all_for_import())
    files_before = asset_files(app_paths)
    for expected, path in cases.items():
        with pytest.raises(fb.BackupError) as info:
            fb.restore_full_backup(context.db, app_paths, path)
        message = str(info.value).lower()
        assert any(word in message for word in expected.strip().split()) or expected.strip() == "banco", message
    assert not (tmp_path.parent / "fora.txt").exists()
    assert sorted(g.title for g in context.library.query_all_for_import()) == before
    assert asset_files(app_paths) == files_before
    assert not list(app_paths.root.glob(".restauracao-*"))
    # Nenhum backup de segurança é criado quando o arquivo é recusado antes.
    assert [b.reason for b in fb.list_full_backups(app_paths.backups)] == ["completo"]


def test_commit_restore_rolls_back_on_failure(context, app_paths, tmp_path, qapp, monkeypatch):
    populate(context, tmp_path)
    archive, _ = fb.create_full_backup(context.db, app_paths)
    context.library.remove_games([g.id for g in context.library.query_all_for_import()])
    add_game(context, "Só eu")
    cover = make_image(tmp_path / "nova.png", "#22AA22")
    game = context.library.save_game(Game(title="Com capa", launch_type="url",
                                          launch_target="https://capa.example.com"),
                                     cover=cover, extract_icon=False)
    files_before = asset_files(app_paths)
    prepared = fb.prepare_restore(context.db, app_paths, archive)

    def broken(_path):
        raise OSError("disco cheio (simulado)")

    original_restore = context.db.restore
    calls = []

    def restore(path):
        calls.append(path)
        if len(calls) == 1:
            broken(path)
        return original_restore(path)

    monkeypatch.setattr(context.db, "restore", restore)
    with pytest.raises(fb.BackupError, match="nada foi alterado"):
        fb.commit_restore(context.db, app_paths, prepared)
    assert sorted(g.title for g in context.library.query_all_for_import()) == ["Com capa", "Só eu"]
    assert context.library.get(game.id).cover_path
    assert asset_files(app_paths) == files_before
    assert not prepared.staging.exists()


def test_pre_restore_backups_are_rotated(context, app_paths, qapp):
    for i in range(5):
        dest = app_paths.backups / f"nexus-2026010{i + 1}-120000-pre-restauracao.nexusbackup"
        fb.create_full_backup(context.db, app_paths, dest, reason="pre-restauracao")
    kept = [b.path.name for b in fb.list_full_backups(app_paths.backups)]
    assert len(kept) == fb.KEEP_PRE_RESTORE
    assert kept[0].startswith("nexus-20260105")


# ==================================================== exportar / importar
def test_export_import_json_round_trip(context, tmp_path, qapp, app_paths):
    from nexus_play.core.context import AppContext
    from nexus_play.data.database import Database
    from nexus_play.paths import AppPaths

    data = populate(context, tmp_path)
    out = tmp_path / "lista.json"
    summary = lio.export_library(context.library, context.sessions.repo, out, app_version="t")
    assert summary.games == 3 and summary.sessions == 4
    doc = json.loads(out.read_text("utf-8"))
    assert doc["format"] == lio.FORMAT and doc["includes_history"] is True
    assert [p["name"] for p in doc["platforms"]] == ["Meu Emulador"]
    assert doc["categories"] == [{"name": "Favoritos de sábado", "color": "#E5484D"}]
    assert not list(tmp_path.glob("*.parcial"))

    # Importa numa biblioteca vazia (outro computador).
    other_paths = AppPaths(tmp_path / "outro").ensure()
    other_db = Database(other_paths.database, other_paths.backups).open()
    other_db.migrate()
    try:
        other = AppContext.create(other_paths, other_db)
        plan = lio.read_import(out, other.library)
        assert plan.count("new") == 3 and plan.sessions == 4
        result = lio.apply_import(plan, other.library, other.sessions.repo)
        assert (result.added, result.sessions, result.errors) == (3, 4, [])
        games = {g.title: g for g in other.library.query_all_for_import()}
        azul = games["Aventura Azul"]
        original = data["first"]
        for attr in ("launch_type", "launch_target", "developer", "genres", "rating", "is_favorite",
                     "description", "notes", "playtime_seconds", "play_count"):
            assert getattr(azul, attr) == getattr(original, attr), attr
        assert azul.playtime_seconds == 5400            # sessão curta não conta
        assert [other.library.categories.get(c).name for c in azul.category_ids] == ["Favoritos de sábado"]
        assert games["Site Jogo"].is_hidden
        rom = games["Corrida Rom"]
        assert rom.platform_name == "Meu Emulador" and rom.playtime_seconds == 600
        emu = other.library.platforms.get_by_name("Meu Emulador")
        assert emu.kind == "emulator" and emu.executable.endswith("emu.exe") and emu.extensions == ".gba"
        assert other.sessions.repo.stats_for_game(azul.id).sessions == 2

        # Importar de novo: tudo já está na biblioteca, nada duplica.
        again = lio.read_import(out, other.library)
        assert again.count("duplicate") == 3 and again.count("new") == 0
        skipped = lio.apply_import(again, other.library, other.sessions.repo)
        assert skipped.skipped == 3 and other.library.count() == 3
        assert other.sessions.repo.stats_for_game(azul.id).sessions == 2
    finally:
        other_db.close()


def test_import_json_update_existing(context, tmp_path, qapp):
    data = populate(context, tmp_path)
    out = tmp_path / "lista.json"
    lio.export_library(context.library, context.sessions.repo, out)
    doc = json.loads(out.read_text("utf-8"))
    doc["games"][0]["description"] = "Descrição nova"
    doc["games"][0]["categories"] = ["Nova categoria"]
    out.write_text(json.dumps(doc), "utf-8")
    plan = lio.read_import(out, context.library)
    result = lio.apply_import(plan, context.library, context.sessions.repo, update_existing=True)
    assert result.updated == 3 and result.added == 0 and result.sessions == 0
    azul = context.library.get(data["first"].id)
    assert azul.description == "Descrição nova" and azul.playtime_seconds == 5400
    names = sorted(context.library.categories.get(c).name for c in azul.category_ids)
    assert names == ["Favoritos de sábado", "Nova categoria"]


def test_export_selected_games_without_history(context, tmp_path, qapp):
    data = populate(context, tmp_path)
    out = tmp_path / "um.json"
    summary = lio.export_library(context.library, context.sessions.repo, out, [data["second"].id],
                                 include_history=False)
    assert (summary.games, summary.sessions) == (1, 0)
    doc = json.loads(out.read_text("utf-8"))
    assert [g["title"] for g in doc["games"]] == ["Corrida Rom"] and "sessions" not in doc["games"][0]
    assert doc["categories"] == []
    plan = lio.read_import(out, context.library)
    assert any("sem o histórico" in n for n in plan.notes)


def test_csv_round_trip_and_formula_protection(context, tmp_path, qapp):
    data = populate(context, tmp_path)
    out = tmp_path / "lista.csv"
    lio.export_library(context.library, context.sessions.repo, out)
    raw = out.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")                     # UTF-8 com BOM (Excel)
    text = raw.decode("utf-8-sig")
    assert text.splitlines()[0].startswith("Nome;Tipo;Destino")
    assert "'=SOMA(1;2)" in text                               # fórmula neutralizada

    context.library.remove_games([g.id for g in context.library.query_all_for_import()])
    plan = lio.read_import(out, context.library)
    assert plan.format == "csv" and plan.count("new") == 3
    assert any("tempo de jogo do CSV" in n for n in plan.notes)
    result = lio.apply_import(plan, context.library, context.sessions.repo)
    assert result.added == 3
    azul = next(g for g in context.library.query_all_for_import() if g.title == "Aventura Azul")
    assert azul.notes == "=SOMA(1;2)"                          # o apóstrofo sai na volta
    assert azul.genres == data["first"].genres and azul.rating == 4 and azul.is_favorite
    assert azul.playtime_seconds == 0                          # CSV não traz o histórico
    rom = next(g for g in context.library.query_all_for_import() if g.title == "Corrida Rom")
    assert rom.platform_name == "Meu Emulador"


def test_csv_import_from_other_spreadsheet(context, tmp_path, qapp):
    add_game(context, "Já Tenho", "https://ja.example.com")
    path = tmp_path / "planilha.csv"
    rows = [
        "Título,Caminho,Gênero,Favorito,Ano,Coluna Estranha",
        "Jogo Um,C:\\Jogos\\um.exe,RPG; Ação,sim,2019,x",
        "Site,https://site.example.com,,não,,",
        "Loja,steam://rungameid/10,,,,",
        "Já Tenho,https://ja.example.com,,,,",
        "Repetido,C:\\Jogos\\um.exe,,,,",
        ",C:\\sem-nome.exe,,,,",
        "Ruim,C:\\x.exe,,talvez,,",
    ]
    path.write_bytes("\r\n".join(rows).encode("cp1252"))
    plan = lio.read_import(path, context.library)
    by_title = {r.title: r for r in plan.rows}
    assert by_title["Jogo Um"].status == "new" and by_title["Jogo Um"].game.launch_type == "executable"
    assert by_title["Jogo Um"].game.genres == ["RPG", "Ação"] and by_title["Jogo Um"].game.is_favorite
    assert by_title["Jogo Um"].game.release_date.startswith("2019")
    assert by_title["Site"].game.launch_type == "url"
    assert by_title["Loja"].game.launch_type == "protocol"
    assert by_title["Já Tenho"].status == "duplicate"
    assert by_title["Repetido"].status == "invalid"
    assert by_title["(sem nome)"].status == "invalid"
    assert by_title["Ruim"].status == "invalid" and "sim/não" in by_title["Ruim"].message
    assert any("Coluna Estranha" in n for n in plan.notes)
    result = lio.apply_import(plan, context.library, context.sessions.repo)
    assert (result.added, result.skipped, result.invalid) == (3, 1, 3)


def test_import_rejects_wrong_files(context, tmp_path):
    bad_json = tmp_path / "x.json"
    bad_json.write_text('{"format": "outro"}', "utf-8")
    with pytest.raises(lio.LibraryIOError, match="não é uma lista"):
        lio.read_import(bad_json, context.library)
    newer = tmp_path / "n.json"
    newer.write_text(json.dumps({"format": lio.FORMAT, "format_version": 9, "games": []}), "utf-8")
    with pytest.raises(lio.LibraryIOError, match="mais nova"):
        lio.read_import(newer, context.library)
    no_cols = tmp_path / "c.csv"
    no_cols.write_text("a;b\n1;2\n", "utf-8")
    with pytest.raises(lio.LibraryIOError, match="Nome"):
        lio.read_import(no_cols, context.library)
    with pytest.raises(lio.LibraryIOError):
        lio.read_import(tmp_path / "nao-existe.json", context.library)
    with pytest.raises(lio.LibraryIOError):
        lio.export_library(context.library, context.sessions.repo, tmp_path / "x.txt")


# ============================================================ estatísticas
def test_split_by_day_crosses_midnight():
    start = datetime(2026, 3, 10, 23, 0).astimezone()
    assert stats.split_by_day(start, 7200) == [(date(2026, 3, 10), 3600), (date(2026, 3, 11), 3600)]
    assert stats.split_by_day(start, 0) == []


def test_compute_stats_periods(context, qapp):
    repo = context.sessions.repo
    a = add_game(context, "Alfa")
    b = add_game(context, "Beta", is_favorite=True)
    add_game(context, "Nunca jogado")
    today = date(2026, 3, 20)
    repo.import_sessions(a.id, [
        session(datetime(2026, 3, 19, 23, 30), 3600),            # 30 min no dia 19, 30 no dia 20
        session(datetime(2026, 3, 18, 10, 0), 1200),
        session(datetime(2026, 3, 18, 12, 0), 10, "too_short"),   # não conta
        session(datetime(2025, 12, 1, 10, 0), 7200),             # fora de 30 dias
    ])
    repo.import_sessions(b.id, [session(datetime(2026, 3, 20, 9, 0), 2400, "crash")])

    week = stats.compute_stats(repo, "7d", today=today)
    assert week.bucket_kind == "day" and len(week.buckets) == 7
    assert week.total_seconds == 3600 + 1200 + 2400
    assert week.sessions == 3 and week.games_played == 2
    by_day = {bk.start: bk.seconds for bk in week.buckets}
    assert by_day[date(2026, 3, 19)] == 1800 and by_day[date(2026, 3, 20)] == 1800 + 2400
    assert week.best_day == (date(2026, 3, 20), 4200)
    assert [g.title for g in week.top_games] == ["Alfa", "Beta"] and week.top_games[0].seconds == 4800
    assert week.longest_session == 3600 and week.longest_title == "Alfa"
    assert week.average_session == (3600 + 1200 + 2400) // 3
    assert sum(week.weekdays) == week.total_seconds
    assert week.platforms == [("Navegador", 7200)]       # plataforma dos jogos de site
    assert (week.library.games, week.library.played, week.library.favorites) == (3, 2, 1)
    assert week.library.never_played == 1

    year = stats.compute_stats(repo, "12m", today=today)
    assert year.bucket_kind == "month" and len(year.buckets) == 12
    assert year.total_seconds == 7200 + 7200
    assert {bk.label: bk.seconds for bk in year.buckets}["dez"] == 7200

    everything = stats.compute_stats(repo, "all", today=today)
    assert everything.first_session == date(2025, 12, 1)
    assert everything.bucket_kind == "month" and everything.total_seconds == 14400
    with pytest.raises(ValueError):
        stats.compute_stats(repo, "xyz")


def test_compute_stats_empty(context):
    report = stats.compute_stats(context.sessions.repo, "30d", today=date(2026, 1, 31))
    assert report.is_empty and report.first_session is None and len(report.buckets) == 30


# ================================================================== logs
LOG_SAMPLE = """2026-03-01 10:00:00,123 [INFO] nexus.app: Iniciando
2026-03-01 10:00:01,000 [DEBUG] nexus.db: detalhe
2026-03-01 10:00:02,000 [WARNING] nexus.library: Caminho não encontrado
2026-03-01 10:00:03,000 [ERROR] nexus.launcher: Falhou
Traceback (most recent call last):
  File "x.py", line 1
ValueError: ruim
2026-03-01 10:00:04,000 [INFO] nexus.app: Fim
"""


def test_log_parse_filter_and_files(tmp_path):
    entries = logs.parse(LOG_SAMPLE)
    assert [e.level for e in entries] == ["INFO", "DEBUG", "WARNING", "ERROR", "INFO"]
    assert "ValueError: ruim" in entries[3].message and entries[3].source == "nexus.launcher"
    assert len(logs.filter_entries(entries, "INFO")) == 4
    assert [e.level for e in logs.filter_entries(entries, "WARNING")] == ["WARNING", "ERROR"]
    assert len(logs.filter_entries(entries, "DEBUG", "valueerror")) == 1
    assert logs.count_by_level(entries) == {"WARNING": 1, "ERROR": 1}

    (tmp_path / "nexus.log").write_text(LOG_SAMPLE, "utf-8")
    (tmp_path / "nexus.log.2").write_text("b", "utf-8")
    (tmp_path / "nexus.log.1").write_text("a", "utf-8")
    (tmp_path / "outro.txt").write_text("c", "utf-8")
    assert [p.name for p in logs.log_files(tmp_path)] == ["nexus.log", "nexus.log.1", "nexus.log.2"]
    text, cut = logs.read_tail(tmp_path / "nexus.log", max_bytes=60)
    assert cut and text.rstrip().endswith("Fim") and "Iniciando" not in text


def test_log_viewer_dialog(qtbot, qapp, tmp_path):
    from nexus_play.ui.dialogs.log_dialog import LogViewerDialog

    (tmp_path / "nexus.log").write_text(LOG_SAMPLE, "utf-8")
    (tmp_path / "nexus.log.1").write_text("2026-02-01 10:00:00,000 [INFO] nexus.app: Antigo\n", "utf-8")
    dialog = LogViewerDialog(tmp_path)
    qtbot.addWidget(dialog)
    assert dialog.file_combo.count() == 2
    assert len(dialog.visible_entries()) == 4                      # padrão: sem depuração
    assert "5 registros" in dialog.status_label.text() and "1 erro" in dialog.status_label.text()
    dialog.level_combo.setCurrentIndex(3)                           # só erros
    assert "Falhou" in dialog.text.toPlainText() and "Iniciando" not in dialog.text.toPlainText()
    dialog.level_combo.setCurrentIndex(0)
    dialog.search_edit.setText("caminho")
    qtbot.waitUntil(lambda: dialog.text.toPlainText().count("\n") == 0 and "Caminho" in dialog.text.toPlainText())
    dialog.copy_visible()
    from PySide6.QtGui import QGuiApplication
    assert "Caminho não encontrado" in QGuiApplication.clipboard().text()
    dialog.file_combo.setCurrentIndex(1)
    dialog.search_edit.clear()
    dialog.apply_filter()
    assert "Antigo" in dialog.text.toPlainText()
    # "Acompanhar": um registro novo aparece sozinho.
    dialog.file_combo.setCurrentIndex(0)
    dialog.follow_check.setChecked(True)
    with (tmp_path / "nexus.log").open("a", encoding="utf-8") as fh:
        fh.write("2026-03-01 10:00:09,000 [ERROR] nexus.app: Novo erro\n")
    qtbot.waitUntil(lambda: "Novo erro" in dialog.text.toPlainText(), timeout=5000)
    dialog.accept()
    assert not dialog._follow_timer.isActive()


def test_log_viewer_without_logs(qtbot, qapp, tmp_path):
    from nexus_play.ui.dialogs.log_dialog import LogViewerDialog

    dialog = LogViewerDialog(tmp_path)
    qtbot.addWidget(dialog)
    assert dialog.file_combo.count() == 0 and "Nenhum registro" in dialog.status_label.text()


# ============================================================ desempenho
def test_prune_thumbnails_removes_oldest(tmp_path):
    import os

    for i in range(5):
        f = tmp_path / f"t{i}.webp"
        f.write_bytes(b"x" * 1000)
        os.utime(f, (1000 + i, 1000 + i))
    assert folder_size(tmp_path) == 5000
    removed, freed = prune_thumbnails(tmp_path, 2500)
    assert (removed, freed) == (3, 3000)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["t3.webp", "t4.webp"]
    assert prune_thumbnails(tmp_path / "nao-existe", 0) == (0, 0)


def test_priority_controller():
    import psutil

    class FakeProcess:
        def __init__(self):
            self.value = getattr(psutil, "NORMAL_PRIORITY_CLASS", 0)

        def nice(self, value=None):
            if value is None:
                return self.value
            self.value = value

    proc = FakeProcess()
    original = proc.value
    ctl = PriorityController(proc)
    assert ctl.lower() and ctl.lowered and proc.value != original
    assert ctl.lower()                       # idempotente
    ctl.restore()
    assert proc.value == original and not ctl.lowered


def test_cover_memory_setting_limits_caches(qtbot, qapp, context):
    from nexus_play.ui.main_window import MainWindow
    from nexus_play.ui.widgets.cover_cache import CoverCache

    window = MainWindow(context)
    qtbot.addWidget(window)
    context.settings.set("performance.cover_memory", "baixo")
    caches = window.findChildren(CoverCache)
    assert caches and all(c.max_items == 150 for c in caches)


# =============================================================== atalhos
def test_shortcut_rules(qapp):
    assert sc.normalize("ctrl+n") == "Ctrl+N" and sc.normalize("") == ""
    keys = sc.effective({})
    assert keys["page.home"] == "Ctrl+1" and keys["fullscreen"] == "F11"
    assert sc.conflict({}, "game.add", "Ctrl+F")                     # reservado na biblioteca
    assert "Ir para Início" in sc.conflict({}, "game.add", "Ctrl+1")
    assert sc.conflict({}, "page.home", "Ctrl+1") is None
    assert sc.conflict({}, "game.add", "") is None                   # sem atalho é permitido
    custom = sc.with_change({}, "game.add", "Ctrl+Shift+N")
    assert custom == {"game.add": "Ctrl+Shift+N"}
    assert sc.with_change(custom, "game.add", "Ctrl+N") == {}        # voltar ao padrão limpa
    assert sc.effective({"scan": ""})["scan"] == ""


def test_custom_shortcuts_apply_to_window(qtbot, qapp, context):
    from nexus_play.ui.main_window import MainWindow

    window = MainWindow(context)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitExposed(window)
    page = window.pages["settings"]
    assert window.shortcut_keys("page.stats") == "Ctrl+5"
    assert page.set_shortcut("page.stats", "Ctrl+8")
    assert window.shortcut_keys("page.stats") == "Ctrl+8"
    assert "Ctrl+8" in window.sidebar.button("stats").toolTip()
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow, timeout=3000)
    qtbot.keyClick(window, Qt.Key.Key_8, Qt.KeyboardModifier.ControlModifier)
    assert window.current_page_id == "stats"
    qtbot.keyClick(window, Qt.Key.Key_5, Qt.KeyboardModifier.ControlModifier)   # o antigo não vale mais
    assert window.current_page_id == "stats"
    # Conflito: recusado com mensagem, nada muda.
    assert not page.set_shortcut("game.add", "Ctrl+8")
    assert page.shortcut_error.isVisibleTo(page) and "Estatísticas" in page.shortcut_error.text()
    assert window.shortcut_keys("game.add") == "Ctrl+N"
    # Sem atalho.
    assert page.set_shortcut("fullscreen", "")
    assert window.shortcut_keys("fullscreen") == ""
    assert context.settings.get("shortcuts.custom") == {"page.stats": "Ctrl+8", "fullscreen": ""}


# ================================================================= temas
def test_theme_palettes_are_readable():
    for name, palette in THEMES.items():
        assert contrast_ratio(palette.text, palette.window) >= 7, name
        assert contrast_ratio(palette.text_muted, palette.surface) >= 4.5, name
        assert contrast_ratio(palette.accent, palette.surface) >= 3, name
        assert contrast_ratio(text_on(palette.accent), palette.accent) >= 3, name
    assert text_on("#FFE066") == "#0A0B10" and text_on("#1E3A8A") == "#FFFFFF"


def test_accent_validation_and_palette():
    assert accent_problem("#101010") is not None          # escura demais no tema escuro
    assert accent_problem("xyz") == "Cor inválida."
    assert accent_problem("#FF8800") is None
    p = build_palette("esmeralda", "#FF8800")
    assert p.accent == "#FF8800" and p.accent_2 != THEMES["esmeralda"].accent_2
    assert p.window == THEMES["esmeralda"].window
    assert build_palette("nexus", "#101010").accent == DARK.accent      # cor recusada: usa a do tema
    assert build_palette("nao-existe").accent == DARK.accent


def test_theme_change_is_live(qtbot, qapp, context):
    from nexus_play.ui.main_window import MainWindow
    from nexus_play.ui.theme import current_palette

    window = MainWindow(context)
    qtbot.addWidget(window)
    page = window.pages["settings"]
    try:
        index = page.theme_combo.findData("brasa")
        page.theme_combo.setCurrentIndex(index)
        assert context.settings.get("ui.theme") == "brasa"
        assert current_palette().accent == THEMES["brasa"].accent
        assert THEMES["brasa"].accent in qapp.styleSheet()
        assert page.set_accent("#22CCAA")
        assert current_palette().accent == "#22CCAA" and "#22CCAA" in qapp.styleSheet()
        assert page.accent_reset_btn.isVisibleTo(page)
        assert not page.set_accent("#050505")                      # recusada, com aviso
        assert context.settings.get("ui.accent_color") == "#22CCAA"
        assert any(t.kind == "error" for t in window.toasts.active())
        page.set_accent(None)
        assert current_palette().accent == THEMES["brasa"].accent
    finally:
        context.settings.set("ui.theme", "nexus")
        context.settings.set("ui.accent_color", None)
    assert current_palette().accent == DARK.accent


# =============================================== bandeja e notificações
def test_tray_menu_lists_recent_games(qtbot, qapp, context):
    from nexus_play.ui.main_window import MainWindow

    played = add_game(context, "Jogado Recentemente")
    add_game(context, "Nunca Aberto")
    context.sessions.repo.import_sessions(played.id, [session(datetime(2026, 3, 1, 10), 600)])
    game = context.library.get(played.id)
    game.last_played_at = "2026-03-01T13:10:00+00:00"      # como ao jogar de verdade
    context.library.save_game(game, extract_icon=False)
    window = MainWindow(context)
    qtbot.addWidget(window)
    window.tray.rebuild_menu()
    actions = [a.text() for a in window.tray.menu.actions() if a.text()]
    assert actions[0] == "Abrir o Nexus Play" and actions[-1] == "Sair do Nexus Play"
    play_menu = next(a.menu() for a in window.tray.menu.actions() if a.text() == "Jogar")
    assert [a.text() for a in play_menu.actions()] == ["Jogado Recentemente"]


def test_close_to_tray_and_quit(qtbot, qapp, context, monkeypatch):
    from nexus_play.ui.main_window import MainWindow
    from nexus_play.ui.tray import TrayController

    monkeypatch.setattr(TrayController, "visible", property(lambda self: True))
    sent = []
    monkeypatch.setattr(TrayController, "notify", lambda self, *a, **k: sent.append(a) or True)
    window = MainWindow(context)
    qtbot.addWidget(window)
    window.show()
    closed = []
    window.closed.connect(lambda: closed.append(True))
    context.settings.set("tray.close_to_tray", True)
    window.close()
    assert not window.isVisible() and not closed            # foi para a bandeja
    assert len(sent) == 1 and "bandeja" in sent[0][1]
    window.show()
    window.close()
    assert len(sent) == 1                                    # a dica aparece uma vez só
    window.request_quit()                                    # "Sair do Nexus Play"
    assert closed == [True]


def test_system_notification_only_when_window_not_in_view(qtbot, qapp, context, monkeypatch):
    from nexus_play.ui.main_window import MainWindow
    from nexus_play.ui.tray import TrayController

    sent = []
    monkeypatch.setattr(TrayController, "notify", lambda self, *a, **k: sent.append(a) or True)
    window = MainWindow(context)
    qtbot.addWidget(window)
    monkeypatch.setattr(window, "window_in_view", lambda: True)
    window.notify("Na janela", "success", system=True)
    assert sent == [] and window.toasts.active()
    monkeypatch.setattr(window, "window_in_view", lambda: False)
    window.notify("Fora da janela", "success", system=True)
    assert sent == [("Nexus Play", "Fora da janela", "success")]
    window.notify("Sem sistema", "info")
    assert len(sent) == 1


def test_tray_notify_respects_setting(qtbot, qapp, context):
    from nexus_play.ui.main_window import MainWindow

    window = MainWindow(context)
    qtbot.addWidget(window)
    context.settings.set("notifications.system", False)
    assert window.tray.notify("t", "m") is False and window.tray.messages_sent == []
    context.settings.set("tray.enabled", False)
    assert window.tray.icon is None


# ====================================================== Windows / instância
def test_parse_launch_args_and_commands():
    assert windows.parse_launch_args(["app", "--launch", "12"]) == (12, False)
    assert windows.parse_launch_args(["app", "--minimized"]) == (None, True)
    assert windows.parse_launch_args(["app", "--launch", "x"]) == (None, False)
    assert windows.parse_launch_args(["app", "--launch"]) == (None, False)
    command = windows.launch_command("--launch", "3")
    assert command[-2:] == ["--launch", "3"] and command[1].endswith("nexusplay.pyw")
    assert Path(command[1]).is_file()
    assert "--minimized" in windows.startup_command(True)
    assert "--minimized" not in windows.startup_command(False)
    assert windows.safe_file_name('Jogo: "O Retorno" / 2?') == "Jogo  O Retorno   2".replace("  ", " ").strip() \
        or windows.safe_file_name('Jogo: "O Retorno" / 2?') == "Jogo O Retorno 2"
    assert windows.safe_file_name("...") == "Jogo"


@pytest.mark.skipif(sys.platform != "win32", reason="registro do Windows")
def test_startup_registry_on_test_key(isolated_startup_registry):
    import winreg

    reg = isolated_startup_registry
    expected = windows.startup_command(True)
    assert reg.run_key.startswith(r"Software\NexusPlayTests")
    assert reg.status(expected).state == "off"
    reg.enable(expected)
    assert reg.read() == expected and reg.status(expected).state == "on"
    assert reg.status("outro comando").state == "other"
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, reg.approved_key, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, reg.value_name, 0, winreg.REG_BINARY, bytes([3] + [0] * 11))
    assert reg.status(expected).state == "disabled"
    reg.enable(expected)                                     # reativar limpa a marca do Windows
    assert reg.status(expected).state == "on"
    reg.disable()
    assert reg.read() is None
    reg.disable()                                            # sem erro se já estiver desativado


@pytest.mark.skipif(sys.platform != "win32", reason="atalhos do Windows")
def test_create_game_shortcut(tmp_path):
    link = windows.create_game_shortcut(42, "Meu Jogo: Edição", tmp_path)
    assert link.name == "Meu Jogo Edição.lnk" and link.is_file()
    second = windows.create_game_shortcut(42, "Meu Jogo: Edição", tmp_path)
    assert second.name == "Meu Jogo Edição (2).lnk"
    import subprocess

    out = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command",
         "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:L);$s.TargetPath+'|'+$s.Arguments"],
        env={**__import__("os").environ, "L": str(link)}, capture_output=True, text=True, timeout=30)
    target, args = out.stdout.strip().split("|", 1)
    assert target.lower().endswith(("pythonw.exe", "python.exe"))
    assert args.endswith("--launch 42") and "nexusplay.pyw" in args


def test_instance_message_launches_game(qtbot, qapp, context, monkeypatch):
    from nexus_play.single_instance import SingleInstance
    from nexus_play.ui.main_window import MainWindow

    window = MainWindow(context)
    qtbot.addWidget(window)
    played, fronted = [], []
    monkeypatch.setattr(window, "play_game", played.append)
    monkeypatch.setattr(window, "bring_to_front", lambda: fronted.append(True))
    name = f"NexusPlayTest-{uuid.uuid4().hex[:8]}"
    first = SingleInstance(name)
    assert first.acquire()
    first.message_received.connect(window.handle_instance_message)
    # A segunda execução é outro processo, como ao abrir um atalho de jogo.
    script = ("import sys\nfrom PySide6.QtCore import QCoreApplication\n"
              "from nexus_play.single_instance import SingleInstance\napp = QCoreApplication([])\n"
              "sys.exit(0 if SingleInstance(sys.argv[1]).acquire('launch:7') is False else 3)\n")
    try:
        proc = subprocess.Popen([sys.executable, "-c", script, name], cwd=Path(__file__).resolve().parent.parent)
        qtbot.waitUntil(lambda: proc.poll() is not None, timeout=15000)
        assert proc.returncode == 0
        qtbot.waitUntil(lambda: played == [7], timeout=3000)
        window.handle_instance_message("launch:abc")
        window.handle_instance_message("activate")
        assert played == [7] and fronted == [True]
    finally:
        first.release()


# ======================================================== páginas da interface
@pytest.fixture
def window(qtbot, qapp, context):
    from nexus_play.ui.main_window import MainWindow
    from nexus_play.ui.theme import apply_theme

    apply_theme(qapp)
    win = MainWindow(context)
    qtbot.addWidget(win)
    win.show()
    qtbot.waitExposed(win)
    return win


def test_stats_page_empty_and_with_data(window, context):
    page = window.pages["stats"]
    window.navigate("stats")
    assert page.stack.currentWidget() is page.empty and not page.periods_bar.isVisibleTo(page)
    game = add_game(context, "Estatístico")
    now = datetime.now() - timedelta(hours=3)
    context.sessions.repo.import_sessions(game.id, [session(now, 5400), session(now - timedelta(days=2), 600)])
    page.refresh()
    assert page.stack.currentWidget() is page.content and page.periods_bar.isVisibleTo(page)
    assert page.report.total_seconds == 6000 and page.report.sessions == 2
    assert page.card_sessions.value_label.text() == "2"
    assert [i.key for i in page.top_list.items] == [game.id]
    assert len(page.timeline.items) == 30
    page.set_period("7d")
    assert len(page.timeline.items) == 7 and page.period_buttons["7d"].isChecked()
    page.set_period("12m")
    assert page.report.bucket_kind == "month" and "mês" in page.timeline_title.text()
    page.top_list.activated.emit(game.id)
    assert window.current_page_id == "details"


def test_settings_export_and_import_list(window, context, tmp_path, monkeypatch):
    from nexus_play.ui.dialogs.list_import_dialog import ListImportDialog

    populate(context, tmp_path)
    page = window.pages["settings"]
    out = tmp_path / "exportada"
    assert page.export_list(str(out))
    exported = tmp_path / "exportada.json"
    assert exported.is_file()
    assert any("exportado" in t.message for t in window.toasts.active())
    context.library.remove_games([g.id for g in context.library.query_all_for_import()])

    seen = {}

    def fake_exec(dialog):
        seen["button"] = dialog.import_btn.text()
        seen["rows"] = dialog.table.topLevelItemCount()
        dialog.run_import()
        return 1

    monkeypatch.setattr(ListImportDialog, "exec", fake_exec)
    assert page.import_list(str(exported)) == 3
    assert seen == {"button": "Importar 3 jogos", "rows": 3}
    assert context.library.count() == 3
    assert any("3 jogos adicionados" in t.message for t in window.toasts.active())


def test_list_import_dialog_update_option(qtbot, qapp, context, tmp_path):
    from nexus_play.ui.dialogs.list_import_dialog import ListImportDialog

    populate(context, tmp_path)
    out = tmp_path / "l.json"
    lio.export_library(context.library, context.sessions.repo, out)
    plan = lio.read_import(out, context.library)
    dialog = ListImportDialog(context, plan)
    qtbot.addWidget(dialog)
    assert not dialog.import_btn.isEnabled() and dialog.import_btn.text() == "Nada para importar"
    dialog.update_check.setChecked(True)
    assert dialog.import_btn.isEnabled() and dialog.import_btn.text() == "Importar 0 e atualizar 3"
    dialog.run_import()
    assert dialog.summary.updated == 3


def test_settings_full_backup_and_restore(window, context, app_paths, tmp_path, monkeypatch):
    from nexus_play.ui.dialogs import confirm

    populate(context, tmp_path)
    page = window.pages["settings"]
    created = page.create_full_backup(str(app_paths.backups / fb.default_name()))
    assert created and created.is_file()
    assert any(p == created for p, _r in page.backup_rows)
    assert "completo" in page.last_backup_row.description_label.text()

    context.library.remove_games([g.id for g in context.library.query_all_for_import()])
    assert context.library.count() == 0
    asked, errors, restarts = [], [], []
    monkeypatch.setattr(confirm, "ask", lambda *a, **k: asked.append(a[1]) or True)
    monkeypatch.setattr(confirm, "error", lambda *a, **k: errors.append(a[1]))
    monkeypatch.setattr(window, "request_restart", lambda: restarts.append(True) or True)
    assert page.restore_backup(str(created))
    assert errors == [] and asked == ["Restaurar este backup?"] and restarts == [True]
    assert context.library.count() == 3
    assert len(asset_files(app_paths)) == 2
    assert any(b.reason == "pre-restauracao" for b in fb.list_full_backups(app_paths.backups))

    # Backup só do banco (.db) também pode ser restaurado.
    db_backup = context.db.backup("manual")
    add_game(context, "Depois do backup")
    assert page.restore_backup(str(db_backup))
    assert context.library.count() == 3 and restarts == [True, True]

    # Arquivo inválido: erro e nada muda.
    junk = tmp_path / "lixo.nexusbackup"
    junk.write_bytes(b"x")
    assert not page.restore_backup(str(junk))
    assert errors and context.library.count() == 3


def test_restore_blocked_while_game_running(window, context, monkeypatch, tmp_path):
    from nexus_play.ui.dialogs import confirm

    errors = []
    monkeypatch.setattr(confirm, "error", lambda *a, **k: errors.append(a[1]))
    monkeypatch.setattr(context.sessions, "running_titles", lambda: ["Jogo Aberto"])
    archive, _ = fb.create_full_backup(context.db, context.paths)
    assert not window.pages["settings"].restore_backup(str(archive))
    assert "Feche os jogos" in errors[0]
    # A janela é fechada antes de o monkeypatch ser desfeito: sem jogo "aberto" ao fechar.
    monkeypatch.setattr(context.sessions, "running_titles", lambda: [])


def test_settings_startup_toggle_uses_test_key(window, isolated_startup_registry):
    if sys.platform != "win32":
        pytest.skip("registro do Windows")
    page = window.pages["settings"]
    assert page.startup is isolated_startup_registry
    assert not page.startup_check.isChecked()
    page.startup_check.setChecked(True)
    assert isolated_startup_registry.read() == windows.startup_command(True)
    assert "Ativado" in page.startup_row.description_label.text()
    page.startup_check.setChecked(False)
    assert isolated_startup_registry.read() is None


def test_settings_performance_and_logs(window, context, app_paths, monkeypatch):
    page = window.pages["settings"]
    for i in range(3):
        (app_paths.thumbs / f"m{i}.webp").write_bytes(b"x" * 10)
    page.clear_thumbnail_cache()
    assert list(app_paths.thumbs.iterdir()) == []
    assert "Ocupando 0" in page.cache_row.description_label.text()
    page.thumb_limit_combo.setCurrentIndex(page.thumb_limit_combo.findData(100))
    assert context.settings.get("performance.thumb_cache_mb") == 100
    page.cover_memory_combo.setCurrentIndex(page.cover_memory_combo.findData("alto"))
    assert context.settings.get("performance.cover_memory") == "alto"
    dialog = page.open_log_viewer()
    assert dialog.isVisible()
    dialog.accept()


def test_session_priority_lowered_while_playing(window, context, monkeypatch):
    calls = []
    monkeypatch.setattr(window.priority, "lower", lambda: calls.append("lower") or True)
    monkeypatch.setattr(window.priority, "restore", lambda: calls.append("restore"))
    game = add_game(context, "Prioridade")
    context.sessions.session_started.emit(game.id)
    assert calls == ["lower"]
    context.settings.set("performance.lower_priority", False)
    assert calls[-1] == "restore"


def test_details_menu_has_desktop_shortcut(window, context, tmp_path, monkeypatch):
    if sys.platform != "win32":
        pytest.skip("atalhos do Windows")
    from nexus_play.integrations import windows as win_mod

    game = add_game(context, "Atalho Teste")
    window.show_game(game.id)
    page = window.pages["details"]
    texts = [a.text() for a in page.build_more_menu().actions()]
    assert "Criar atalho na área de trabalho" in texts
    made = []
    monkeypatch.setattr(win_mod, "create_game_shortcut",
                        lambda gid, title, folder, icon="": made.append((gid, title, folder)) or (folder / "x.lnk"))
    link = page.create_desktop_shortcut(tmp_path)
    assert made == [(game.id, "Atalho Teste", tmp_path)] and link == tmp_path / "x.lnk"
    assert any("Atalho" in t.message for t in window.toasts.active())
