"""Estatísticas de jogo calculadas a partir das sessões reais.

Tudo é agrupado pelo horário local: uma sessão que atravessa a meia-noite tem o
tempo dividido entre os dois dias. Só entram as sessões contadas no tempo de jogo
(as curtas demais ficam de fora, como no resto do app).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from nexus_play.core.text import parse_iso

WEEKDAYS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
WEEKDAYS_SHORT = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
MONTHS = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
          "outubro", "novembro", "dezembro"]
MONTHS_SHORT = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]

PERIODS: dict[str, str] = {
    "7d": "7 dias",
    "30d": "30 dias",
    "12m": "12 meses",
    "all": "Tudo",
}
TOP_GAMES = 8
SPAN_MARGIN = timedelta(days=2)     # sessões que começaram antes do período e entraram nele


@dataclass
class Bucket:
    label: str          # rótulo curto do eixo
    title: str          # rótulo completo (dica)
    start: date
    end: date           # exclusivo
    seconds: int = 0


@dataclass
class GameTotal:
    game_id: int
    title: str
    seconds: int = 0
    sessions: int = 0


@dataclass
class LibrarySummary:
    games: int = 0
    played: int = 0
    favorites: int = 0
    hidden: int = 0

    @property
    def never_played(self) -> int:
        return self.games - self.played


@dataclass
class StatsReport:
    period: str
    bucket_kind: str                      # day | month
    buckets: list[Bucket]
    total_seconds: int = 0
    sessions: int = 0
    games_played: int = 0
    average_session: int = 0
    longest_session: int = 0
    longest_title: str = ""
    best_day: tuple[date, int] | None = None
    top_games: list[GameTotal] = field(default_factory=list)
    platforms: list[tuple[str, int]] = field(default_factory=list)
    weekdays: list[int] = field(default_factory=lambda: [0] * 7)
    library: LibrarySummary = field(default_factory=LibrarySummary)
    first_session: date | None = None     # primeira sessão de todas (período "Tudo")

    @property
    def is_empty(self) -> bool:
        return self.total_seconds == 0


def _local_midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day).astimezone()


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + (day.month - 1) + months
    return date(index // 12, index % 12 + 1, 1)


def split_by_day(start: datetime, seconds: int) -> list[tuple[date, int]]:
    """Divide uma sessão entre os dias locais que ela ocupa."""
    start = start.astimezone()
    end = start + timedelta(seconds=max(0, int(seconds)))
    parts: list[tuple[date, int]] = []
    current = start
    while current < end:
        next_midnight = _local_midnight(current.date() + timedelta(days=1))
        segment_end = min(end, next_midnight)
        amount = int(round((segment_end - current).total_seconds()))
        if amount > 0:
            parts.append((current.date(), amount))
        current = segment_end
    return parts


def _day_buckets(first: date, last: date) -> list[Bucket]:
    buckets = []
    day = first
    while day <= last:
        buckets.append(Bucket(f"{day:%d/%m}", f"{WEEKDAYS[day.weekday()]}, {day:%d/%m/%Y}", day,
                              day + timedelta(days=1)))
        day += timedelta(days=1)
    return buckets


def _month_buckets(first: date, last: date) -> list[Bucket]:
    buckets = []
    month = date(first.year, first.month, 1)
    while month <= last:
        nxt = _add_months(month, 1)
        label = MONTHS_SHORT[month.month - 1] + (f"/{month:%y}" if month.month == 1 else "")
        buckets.append(Bucket(label, f"{MONTHS[month.month - 1]} de {month.year}", month, nxt))
        month = nxt
    return buckets


def _first_session_date(repo) -> date | None:
    row = repo.db.query_one(
        "SELECT MIN(started_at) FROM play_sessions WHERE ended_reason IN ('normal', 'crash', 'app_closed', "
        "'recovered')")
    first = parse_iso(row[0]) if row and row[0] else None
    return first.astimezone().date() if first else None


def library_summary(db) -> LibrarySummary:
    row = db.query_one(
        "SELECT COUNT(*), SUM(CASE WHEN play_count > 0 OR playtime_seconds > 0 THEN 1 ELSE 0 END), "
        "SUM(is_favorite), SUM(is_hidden) FROM games")
    return LibrarySummary(games=row[0] or 0, played=row[1] or 0, favorites=row[2] or 0, hidden=row[3] or 0)


def compute_stats(repo, period: str = "30d", today: date | None = None) -> StatsReport:
    """``repo``: SessionRepository. ``today``: dia local de referência (testes)."""
    if period not in PERIODS:
        raise ValueError(f"Período desconhecido: {period}")
    today = today or datetime.now().astimezone().date()
    first_session = _first_session_date(repo)
    kind = "day"
    if period == "7d":
        start = today - timedelta(days=6)
    elif period == "30d":
        start = today - timedelta(days=29)
    elif period == "12m":
        start, kind = _add_months(date(today.year, today.month, 1), -11), "month"
    else:
        start = first_session or today
        if (today - start).days > 45:
            start, kind = date(start.year, start.month, 1), "month"
    buckets = _day_buckets(start, today) if kind == "day" else _month_buckets(start, today)
    report = StatsReport(period=period, bucket_kind=kind, buckets=buckets, first_session=first_session)
    report.library = library_summary(repo.db)

    range_start = _local_midnight(start)
    range_end = _local_midnight(today + timedelta(days=1))
    since = (range_start - SPAN_MARGIN).astimezone(timezone.utc).replace(microsecond=0).isoformat()
    until = range_end.astimezone(timezone.utc).replace(microsecond=0).isoformat()
    daily: dict[date, int] = defaultdict(int)
    games: dict[int, GameTotal] = {}
    platforms: dict[str, int] = defaultdict(int)
    durations: list[int] = []
    for session in repo.counted_between(since, until):
        started = parse_iso(session.started_at)
        if started is None or session.duration_seconds <= 0:
            continue
        inside = [(d, s) for d, s in split_by_day(started, session.duration_seconds) if start <= d <= today]
        seconds = sum(s for _d, s in inside)
        if seconds <= 0:
            continue
        for day, amount in inside:
            daily[day] += amount
        total = games.setdefault(session.game_id, GameTotal(session.game_id, session.game_title or "?"))
        total.seconds += seconds
        total.sessions += 1
        platforms[session.platform_name or "Sem plataforma"] += seconds
        durations.append(session.duration_seconds)
        if session.duration_seconds > report.longest_session:
            report.longest_session = session.duration_seconds
            report.longest_title = session.game_title or ""

    for bucket in buckets:
        bucket.seconds = sum(v for d, v in daily.items() if bucket.start <= d < bucket.end)
    for day, amount in daily.items():
        report.weekdays[day.weekday()] += amount
    report.total_seconds = sum(daily.values())
    report.sessions = len(durations)
    report.games_played = len(games)
    report.average_session = sum(durations) // len(durations) if durations else 0
    if daily:
        best = max(daily.items(), key=lambda item: (item[1], item[0]))
        report.best_day = best
    report.top_games = sorted(games.values(), key=lambda g: (-g.seconds, g.title.casefold()))[:TOP_GAMES]
    report.platforms = sorted(platforms.items(), key=lambda item: (-item[1], item[0].casefold()))
    return report
