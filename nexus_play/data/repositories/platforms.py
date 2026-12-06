"""Plataformas (Windows, Navegador, emuladores, lojas...)."""

from __future__ import annotations

from nexus_play.core.models import PLATFORM_KINDS, Platform, not_minecraft_sql
from nexus_play.data.database import Database, utc_now_iso


def _row(r) -> Platform:
    return Platform(
        id=r["id"], name=r["name"], kind=r["kind"], executable=r["executable"],
        args_template=r["args_template"], working_dir=r["working_dir"], icon_path=r["icon_path"],
        is_builtin=bool(r["is_builtin"]), enabled=bool(r["enabled"]),
        game_count=r["game_count"] if "game_count" in r.keys() else 0,
        extensions=r["extensions"] if "extensions" in r.keys() else None,
        preset=r["preset"] if "preset" in r.keys() else None,
    )


class PlatformRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def list(self) -> list[Platform]:
        # game_count: jogos da biblioteca principal (o Minecraft tem a página própria).
        rows = self.db.query_all(
            "SELECT p.*, (SELECT COUNT(*) FROM games g WHERE g.platform_id = p.id AND "
            f"{not_minecraft_sql('g')}) AS game_count "
            "FROM platforms p ORDER BY p.is_builtin DESC, p.name COLLATE NOCASE"
        )
        return [_row(r) for r in rows]

    def get(self, platform_id: int) -> Platform | None:
        r = self.db.query_one("SELECT * FROM platforms WHERE id = ?", (platform_id,))
        return _row(r) if r else None

    def get_by_name(self, name: str) -> Platform | None:
        r = self.db.query_one("SELECT * FROM platforms WHERE name = ? COLLATE NOCASE", (name.strip(),))
        return _row(r) if r else None

    def get_or_create(self, name: str, kind: str = "other") -> Platform:
        name = " ".join(name.split())
        if not name:
            raise ValueError("Informe o nome da plataforma.")
        if len(name) > 80:
            raise ValueError("Nome de plataforma muito longo.")
        if kind not in PLATFORM_KINDS:
            raise ValueError(f"Tipo de plataforma inválido: {kind}")
        existing = self.get_by_name(name)
        if existing:
            return existing
        now = utc_now_iso()
        cur = self.db.execute(
            "INSERT INTO platforms (name, kind, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (name, kind, now, now),
        )
        return self.get(int(cur.lastrowid))  # type: ignore[return-value]

    def default_for_launch_type(self, launch_type: str) -> Platform | None:
        name = {"executable": "Windows", "url": "Navegador"}.get(launch_type)
        return self.get_by_name(name) if name else None

    # ------------------------------------------------- emuladores e players
    def list_players(self) -> list[Platform]:
        """Plataformas com programa configurado (abrem jogos do tipo emulador)."""
        rows = self.db.query_all(
            "SELECT p.*, (SELECT COUNT(*) FROM games g WHERE g.platform_id = p.id) AS game_count "
            "FROM platforms p WHERE p.executable IS NOT NULL AND p.executable <> '' "
            "ORDER BY p.name COLLATE NOCASE"
        )
        return [_row(r) for r in rows]

    def save_player(self, platform: Platform) -> Platform:
        """Cria ou atualiza um emulador/player (já validado pelo chamador).
        Levanta ``ValueError`` se o nome já for usado por outra plataforma."""
        name = " ".join(platform.name.split())
        other = self.get_by_name(name)
        if other is not None and other.id != platform.id:
            if other.executable or other.is_builtin or platform.id is not None:
                raise ValueError(f"Já existe uma plataforma chamada “{name}”.")
            # Plataforma criada antes só com o nome (ex.: em jogos importados): ganha o programa.
            platform.id = other.id
        if platform.kind not in PLATFORM_KINDS:
            raise ValueError(f"Tipo de plataforma inválido: {platform.kind}")
        now = utc_now_iso()
        values = (name, platform.kind, platform.executable, platform.args_template, platform.working_dir,
                  platform.extensions, platform.preset)
        if platform.id is None:
            cur = self.db.execute(
                "INSERT INTO platforms (name, kind, executable, args_template, working_dir, extensions, preset, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (*values, now, now))
            platform_id = int(cur.lastrowid)
        else:
            existing = self.get(platform.id)
            if existing is None:
                raise ValueError("Plataforma não encontrada.")
            if existing.is_builtin:
                raise ValueError("As plataformas padrão (Windows e Navegador) não podem ser alteradas.")
            self.db.execute(
                "UPDATE platforms SET name = ?, kind = ?, executable = ?, args_template = ?, working_dir = ?, "
                "extensions = ?, preset = ?, updated_at = ? WHERE id = ?", (*values, now, platform.id))
            platform_id = platform.id
        return self.get(platform_id)  # type: ignore[return-value]

    def game_counts(self, platform_id: int) -> dict[str, int]:
        """Jogos que usam a plataforma, por tipo de inicialização."""
        rows = self.db.query_all(
            "SELECT launch_type, COUNT(*) AS n FROM games WHERE platform_id = ? GROUP BY launch_type",
            (platform_id,))
        return {r["launch_type"]: r["n"] for r in rows}

    def delete(self, platform_id: int) -> None:
        """Remove a plataforma. Os jogos continuam na biblioteca, sem plataforma."""
        existing = self.get(platform_id)
        if existing is None:
            return
        if existing.is_builtin:
            raise ValueError("As plataformas padrão (Windows e Navegador) não podem ser removidas.")
        self.db.execute("DELETE FROM platforms WHERE id = ?", (platform_id,))
