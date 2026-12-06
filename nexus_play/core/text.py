"""Utilidades de texto: normalização para busca e formatação pt-BR."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone

_ARTICLES = re.compile(r"^(the|a|an|o|a|os|as|um|uma)\s+", re.IGNORECASE)


def normalize(text: str | None) -> str:
    """Minúsculas, sem acentos e espaços simples (para busca e ordenação)."""
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(stripped.casefold().split())


def sort_key(title: str) -> str:
    """Chave de ordenação: ignora artigos iniciais ("The", "O", "A"...)."""
    norm = normalize(title)
    without = _ARTICLES.sub("", norm)
    return without or norm


def format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds or 0))
    if seconds < 60:
        return "Nunca jogado" if seconds == 0 else "menos de 1 min"
    minutes = seconds // 60
    hours, minutes = divmod(minutes, 60)
    if hours == 0:
        return f"{minutes} min"
    if minutes == 0:
        return f"{hours} h"
    return f"{hours} h {minutes} min"


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def format_relative(value: str | None, now: datetime | None = None) -> str:
    dt = parse_iso(value)
    if dt is None:
        return "—"
    now = now or datetime.now(timezone.utc)
    local = dt.astimezone()
    delta = now - dt
    days = delta.days
    if delta.total_seconds() < 60:
        return "agora mesmo"
    if delta.total_seconds() < 3600:
        return f"há {int(delta.total_seconds() // 60)} min"
    if days == 0:
        return f"hoje, {local:%H:%M}"
    if days == 1:
        return f"ontem, {local:%H:%M}"
    if days < 7:
        return f"há {days} dias"
    return f"{local:%d/%m/%Y}"


def format_release(value: str | None) -> str:
    """'2004' -> '2004'; '2004-05' -> '05/2004'; '2004-05-17' -> '17/05/2004'."""
    if not value:
        return ""
    parts = value.split("-")
    return "/".join(reversed(parts))


def format_datetime(value: str | None) -> str:
    """ISO (UTC) -> '05/12/2026 às 14:32' no horário local."""
    dt = parse_iso(value)
    return "—" if dt is None else f"{dt.astimezone():%d/%m/%Y às %H:%M}"


def format_date(value: str | None) -> str:
    dt = parse_iso(value)
    return "—" if dt is None else f"{dt.astimezone():%d/%m/%Y}"


def format_clock(seconds: int) -> str:
    """Duração curta para contadores: '12 min', '1 h 05 min', '45 s'."""
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds} s"
    minutes = seconds // 60
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min" if hours else f"{minutes} min"
