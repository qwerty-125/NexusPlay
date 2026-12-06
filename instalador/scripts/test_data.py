"""Verificações de banco usadas pelos testes internos do instalador.

Uso: python test_data.py <clean|seed|check-seed> <pasta de dados>

  clean       o banco foi criado do zero: esquema completo, biblioteca vazia,
              nenhum favorito/fixado/sessão/instância e configurações no padrão
  seed        simula um usuário: um jogo favorito e fixado, uma instância do
              CurseForge, uma categoria, uma sessão e uma cor de contorno
  check-seed  os dados gravados por "seed" continuam intactos
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

EMPTY_TABLES = ("games", "play_sessions", "categories", "game_categories", "genres", "game_genres",
                "watched_folders", "scan_ignore", "launch_errors", "minecraft_instances",
                "flashpoint_installs", "game_controller_profiles")
SEED_TITLE = "Jogo de Teste do Instalador"


def fail(message: str) -> None:
    print(f"FALHOU: {message}")
    raise SystemExit(1)


def connect(root: Path) -> sqlite3.Connection:
    db = root / "nexus.db"
    if not db.is_file():
        fail(f"banco não encontrado em {db}")
    conn = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def check_clean(root: Path) -> None:
    from nexus_play.core.settings import DEFAULTS

    migrations = len(list((ROOT / "nexus_play" / "data" / "migrations").glob("*.sql")))
    conn = connect(root)
    version = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
    if version != migrations:
        fail(f"esquema na versão {version}, esperado {migrations}")
    counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in EMPTY_TABLES}
    if any(counts.values()):
        fail(f"tabelas deveriam estar vazias: { {t: n for t, n in counts.items() if n} }")
    custom_platforms = conn.execute("SELECT COUNT(*) FROM platforms WHERE is_builtin = 0").fetchone()[0]
    if custom_platforms:
        fail(f"{custom_platforms} plataforma(s) não padrão")
    stored = {r["key"]: json.loads(r["value"]) for r in conn.execute("SELECT key, value FROM settings")}
    changed = {k: v for k, v in stored.items() if k in DEFAULTS and v != DEFAULTS[k]}
    if changed:
        fail(f"configurações fora do padrão: {changed}")
    for folder in ("backups", "logs", "assets/covers", "assets/backgrounds", "assets/icons", "assets/thumbs"):
        if not (root / folder).is_dir():
            fail(f"pasta {folder} não foi criada")
    covers = [p for p in (root / "assets").rglob("*") if p.is_file()]
    if covers:
        fail(f"imagens inesperadas em assets: {covers[:3]}")
    conn.close()
    print(f"OK: banco novo (esquema v{version}), biblioteca vazia, {len(stored)} configuração(ões) "
          "gravada(s), todas no padrão")


def seed(root: Path) -> None:
    from nexus_play.core.context import AppContext
    from nexus_play.core.models import Game
    from nexus_play.data.database import Database
    from nexus_play.paths import AppPaths

    paths = AppPaths(root).ensure()
    db = Database(paths.database, paths.backups).open()
    db.migrate()
    try:
        context = AppContext.create(paths, db)
        library = context.library
        game = library.save_game(Game(title=SEED_TITLE, launch_type="url",
                                      launch_target="https://example.com/jogo"))
        instance = library.save_game(Game(title="Instância de Teste", launch_type="protocol",
                                          launch_target="curseforge://launch-game?instanceId=teste",
                                          source="curseforge",
                                          external_id="00000000-1111-2222-3333-444444444444"))
        library.set_favorite([game.id], True)
        library.set_pinned([game.id, instance.id], True)
        context.settings.set("ui.pin_color", "#22D3EE")
        db.execute("INSERT INTO categories (name, created_at) VALUES ('Categoria de Teste', "
                   "'2026-01-01T00:00:00')")
        db.execute("INSERT INTO play_sessions (game_id, started_at, ended_at, duration_seconds) VALUES "
                   "(?, '2026-01-01T10:00:00', '2026-01-01T11:00:00', 3600)", (game.id,))
    finally:
        db.close()
    print("OK: dados de usuário simulados gravados")


def check_seed(root: Path) -> None:
    conn = connect(root)
    game = conn.execute("SELECT * FROM games WHERE title = ?", (SEED_TITLE,)).fetchone()
    if game is None:
        fail("o jogo cadastrado sumiu")
    if not game["is_favorite"] or game["pinned_order"] is None:
        fail("favorito ou fixado perdido")
    instance = conn.execute("SELECT * FROM games WHERE source = 'curseforge'").fetchone()
    if instance is None or instance["pinned_order"] is None:
        fail("instância do CurseForge perdida ou desafixada")
    color = conn.execute("SELECT value FROM settings WHERE key = 'ui.pin_color'").fetchone()
    if color is None or json.loads(color["value"]) != "#22D3EE":
        fail("configuração da cor do contorno perdida")
    if conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0] != 1:
        fail("categoria perdida")
    seconds = conn.execute("SELECT SUM(duration_seconds) FROM play_sessions").fetchone()[0]
    if seconds != 3600:
        fail("histórico de sessões alterado")
    conn.close()
    print("OK: jogo, favorito, fixados, instância, categoria, sessão e configuração preservados")


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] not in ("clean", "seed", "check-seed"):
        print(__doc__)
        return 2
    root = Path(sys.argv[2])
    {"clean": check_clean, "seed": seed, "check-seed": check_seed}[sys.argv[1]](root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
