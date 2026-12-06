"""Sessões de jogo, erros de inicialização e totais de tempo de jogo."""

from __future__ import annotations

from dataclasses import dataclass

from nexus_play.data.database import Database, utc_now_iso

# Sessões que entram no tempo de jogo e nas estatísticas.
COUNTED = "ended_reason IN ('normal', 'crash', 'app_closed', 'recovered')"


@dataclass
class PlaySession:
    id: int
    game_id: int
    started_at: str
    ended_at: str | None
    duration_seconds: int
    exit_code: int | None
    ended_reason: str | None
    game_title: str | None = None
    platform_name: str | None = None


@dataclass
class GameStats:
    sessions: int = 0
    total_seconds: int = 0
    longest_seconds: int = 0
    first_played_at: str | None = None

    @property
    def average_seconds(self) -> int:
        return self.total_seconds // self.sessions if self.sessions else 0


@dataclass
class LaunchErrorRecord:
    occurred_at: str
    message: str


@dataclass
class Totals:
    games: int = 0
    total_seconds: int = 0
    sessions: int = 0
    week_seconds: int = 0


def _session(row) -> PlaySession:
    keys = row.keys()
    return PlaySession(
        id=row["id"], game_id=row["game_id"], started_at=row["started_at"], ended_at=row["ended_at"],
        duration_seconds=row["duration_seconds"], exit_code=row["exit_code"],
        ended_reason=row["ended_reason"],
        game_title=row["title"] if "title" in keys else None,
    )


class SessionRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ---------------------------------------------------------------- escrita
    def start(self, game_id: int, started_at: str | None = None) -> int:
        """Abre uma sessão (gravada já no início, para não se perder se o app
        fechar inesperadamente) e marca o jogo como jogado agora."""
        started_at = started_at or utc_now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO play_sessions (game_id, started_at, ended_at, duration_seconds) VALUES (?, ?, ?, 0)",
                (game_id, started_at, started_at),
            )
            conn.execute(
                "UPDATE games SET last_played_at = ?, play_count = play_count + 1 WHERE id = ?",
                (started_at, game_id),
            )
        return int(cur.lastrowid)

    def record_untracked_launch(self, game_id: int, at: str | None = None) -> None:
        """Jogo aberto sem como medir o tempo (ex.: navegador já aberto)."""
        self.db.execute(
            "UPDATE games SET last_played_at = ?, play_count = play_count + 1 WHERE id = ?",
            (at or utc_now_iso(), game_id),
        )

    def heartbeat(self, session_id: int, duration: int, at: str | None = None) -> None:
        self.db.execute(
            "UPDATE play_sessions SET ended_at = ?, duration_seconds = ? WHERE id = ? AND ended_reason IS NULL",
            (at or utc_now_iso(), max(0, int(duration)), session_id),
        )

    def finish(self, session_id: int, duration: int, reason: str, *, exit_code: int | None = None,
               ended_at: str | None = None, counted: bool = True) -> None:
        """Fecha a sessão e soma a duração ao tempo de jogo, numa transação."""
        duration = max(0, int(duration))
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT game_id, ended_reason FROM play_sessions WHERE id = ?", (session_id,)
            ).fetchone()
            if row is None or row["ended_reason"] is not None:
                return  # já fechada (ou o jogo foi removido)
            conn.execute(
                "UPDATE play_sessions SET ended_at = ?, duration_seconds = ?, exit_code = ?, ended_reason = ? "
                "WHERE id = ?",
                (ended_at or utc_now_iso(), duration, exit_code, reason, session_id),
            )
            if counted and duration > 0:
                conn.execute(
                    "UPDATE games SET playtime_seconds = playtime_seconds + ? WHERE id = ?",
                    (duration, row["game_id"]),
                )

    def recover_open(self, min_seconds: int) -> list[PlaySession]:
        """Fecha sessões que ficaram abertas porque o app foi encerrado à força.
        Usa a última atualização gravada (no máximo 1 minuto de diferença)."""
        rows = self.db.query_all(
            "SELECT s.*, g.title FROM play_sessions s JOIN games g ON g.id = s.game_id "
            "WHERE s.ended_reason IS NULL"
        )
        recovered = []
        for row in rows:
            session = _session(row)
            counted = session.duration_seconds >= min_seconds
            self.finish(session.id, session.duration_seconds, "recovered" if counted else "too_short",
                        ended_at=session.ended_at or session.started_at, counted=counted)
            recovered.append(session)
        return recovered

    def record_error(self, game_id: int | None, message: str) -> None:
        self.db.execute(
            "INSERT INTO launch_errors (game_id, occurred_at, message) VALUES (?, ?, ?)",
            (game_id, utc_now_iso(), message[:2000]),
        )
        # Mantém só os 20 erros mais recentes de cada jogo.
        if game_id is not None:
            self.db.execute(
                "DELETE FROM launch_errors WHERE game_id = ? AND id NOT IN "
                "(SELECT id FROM launch_errors WHERE game_id = ? ORDER BY id DESC LIMIT 20)",
                (game_id, game_id),
            )

    def import_sessions(self, game_id: int, sessions: list[dict]) -> int:
        """Grava sessões já encerradas vindas de uma lista exportada e acerta o
        tempo de jogo pela soma das sessões contadas. Retorna quantas entraram."""
        with self.db.transaction() as conn:
            for s in sessions:
                conn.execute(
                    "INSERT INTO play_sessions (game_id, started_at, ended_at, duration_seconds, exit_code, "
                    "ended_reason) VALUES (?, ?, ?, ?, ?, ?)",
                    (game_id, s["started_at"], s.get("ended_at") or s["started_at"], int(s["duration_seconds"]),
                     s.get("exit_code"), s["ended_reason"]),
                )
            conn.execute(
                f"UPDATE games SET playtime_seconds = (SELECT COALESCE(SUM(duration_seconds), 0) "
                f"FROM play_sessions WHERE game_id = ? AND {COUNTED}) WHERE id = ?",
                (game_id, game_id),
            )
        return len(sessions)

    def closed_by_game(self, game_ids: list[int] | None = None) -> dict[int, list[PlaySession]]:
        """Sessões encerradas agrupadas por jogo (exportação)."""
        sql = "SELECT * FROM play_sessions WHERE ended_reason IS NOT NULL"
        params: tuple = ()
        if game_ids is not None:
            if not game_ids:
                return {}
            sql += f" AND game_id IN ({','.join('?' * len(game_ids))})"
            params = tuple(game_ids)
        result: dict[int, list[PlaySession]] = {}
        for row in self.db.query_all(sql + " ORDER BY started_at, id", params):
            result.setdefault(row["game_id"], []).append(_session(row))
        return result

    def counted_between(self, start_iso: str | None, end_iso: str | None = None) -> list[PlaySession]:
        """Sessões contadas iniciadas no intervalo, com título e plataforma do jogo
        (estatísticas)."""
        sql = (f"SELECT s.*, g.title, p.name AS platform_name FROM play_sessions s "
               f"JOIN games g ON g.id = s.game_id LEFT JOIN platforms p ON p.id = g.platform_id "
               f"WHERE s.{COUNTED}")
        params: list = []
        if start_iso:
            sql += " AND s.started_at >= ?"
            params.append(start_iso)
        if end_iso:
            sql += " AND s.started_at < ?"
            params.append(end_iso)
        rows = self.db.query_all(sql + " ORDER BY s.started_at", tuple(params))
        result = []
        for row in rows:
            session = _session(row)
            session.platform_name = row["platform_name"]
            result.append(session)
        return result

    # ---------------------------------------------------------------- leitura
    def list_for_game(self, game_id: int, limit: int = 50) -> list[PlaySession]:
        rows = self.db.query_all(
            "SELECT * FROM play_sessions WHERE game_id = ? AND ended_reason IS NOT NULL "
            "ORDER BY started_at DESC, id DESC LIMIT ?",
            (game_id, limit),
        )
        return [_session(r) for r in rows]

    def recent(self, limit: int = 20) -> list[PlaySession]:
        rows = self.db.query_all(
            f"SELECT s.*, g.title FROM play_sessions s JOIN games g ON g.id = s.game_id "
            f"WHERE {COUNTED} ORDER BY s.started_at DESC LIMIT ?",
            (limit,),
        )
        return [_session(r) for r in rows]

    def stats_for_game(self, game_id: int) -> GameStats:
        row = self.db.query_one(
            f"SELECT COUNT(*) AS n, COALESCE(SUM(duration_seconds), 0) AS total, "
            f"COALESCE(MAX(duration_seconds), 0) AS longest, MIN(started_at) AS first "
            f"FROM play_sessions WHERE game_id = ? AND {COUNTED}",
            (game_id,),
        )
        return GameStats(sessions=row["n"], total_seconds=row["total"], longest_seconds=row["longest"],
                         first_played_at=row["first"])

    def errors_for_game(self, game_id: int, limit: int = 5) -> list[LaunchErrorRecord]:
        rows = self.db.query_all(
            "SELECT occurred_at, message FROM launch_errors WHERE game_id = ? ORDER BY id DESC LIMIT ?",
            (game_id, limit),
        )
        return [LaunchErrorRecord(r["occurred_at"], r["message"]) for r in rows]

    def totals(self, since: str) -> Totals:
        """Totais gerais. ``since``: início do período "últimos 7 dias" (ISO UTC)."""
        games = self.db.query_one("SELECT COUNT(*), COALESCE(SUM(playtime_seconds), 0) FROM games")
        sessions = self.db.query_one(f"SELECT COUNT(*) FROM play_sessions WHERE {COUNTED}")
        week = self.db.query_one(
            f"SELECT COALESCE(SUM(duration_seconds), 0) FROM play_sessions WHERE {COUNTED} AND started_at >= ?",
            (since,),
        )
        return Totals(games=games[0], total_seconds=games[1], sessions=sessions[0], week_seconds=week[0])
