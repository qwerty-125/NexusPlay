"""Página Estatísticas: tempo de jogo por período, ranking, dias da semana e
plataformas, calculados das sessões reais."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from nexus_play.core.stats import PERIODS, WEEKDAYS, WEEKDAYS_SHORT, StatsReport, compute_stats
from nexus_play.core.text import format_duration
from nexus_play.ui.pages.base import Page
from nexus_play.ui.widgets.charts import BarChart, BarItem, RankItem, RankList
from nexus_play.ui.widgets.common import Card, EmptyState, StatCard, button, label

PERIOD_TITLES = {
    "7d": "nos últimos 7 dias",
    "30d": "nos últimos 30 dias",
    "12m": "nos últimos 12 meses",
    "all": "desde a primeira sessão",
}


def short_duration(seconds: int) -> str:
    return format_duration(seconds) if seconds else "—"


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


class StatsPage(Page):
    page_id = "stats"
    title = "Estatísticas"
    subtitle = "Seu tempo de jogo ao longo do tempo, calculado das sessões reais."

    def build(self) -> None:
        self.period = "30d"
        self.report: StatsReport | None = None

        periods = QWidget()
        row = QHBoxLayout(periods)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.period_group = QButtonGroup(self)
        self.period_group.setExclusive(True)
        self.period_buttons: dict[str, QPushButton] = {}
        for key, text in PERIODS.items():
            btn = QPushButton(text)
            btn.setCheckable(True)
            btn.setProperty("segmented", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setAccessibleName(f"Período: {text}")
            btn.clicked.connect(lambda _=False, k=key: self.set_period(k))
            self.period_group.addButton(btn)
            self.period_buttons[key] = btn
            row.addWidget(btn)
        self.period_buttons[self.period].setChecked(True)
        self.header_layout.addWidget(periods, 0, Qt.AlignmentFlag.AlignBottom)
        self.periods_bar = periods

        self.stack = QStackedWidget()
        self.empty = EmptyState(
            "chart", "Sem dados de jogo ainda",
            "As estatísticas são calculadas a partir das suas sessões reais de jogo. Jogue algo pelo Nexus Play "
            "(ou importe uma lista em JSON com histórico) e os números aparecem aqui.")
        go = button("Ir para a Biblioteca", variant="primary", icon="library")
        go.clicked.connect(lambda: self.window_ref.navigate("library"))
        self.empty.add_action(go)
        self.stack.addWidget(self.empty)

        content = QWidget()
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(18)

        cards = QHBoxLayout()
        cards.setSpacing(14)
        self.card_total = StatCard("clock", "Tempo jogado")
        self.card_sessions = StatCard("play", "Sessões")
        self.card_games = StatCard("library", "Jogos diferentes")
        self.card_longest = StatCard("star", "Sessão mais longa")
        for card in (self.card_total, self.card_sessions, self.card_games, self.card_longest):
            cards.addWidget(card, 1)
        cl.addLayout(cards)

        timeline = Card(padding=20)
        self.timeline_title = label("", "section-title")
        timeline.body.addWidget(self.timeline_title)
        self.timeline_note = label("", "muted", wrap=True)
        timeline.body.addWidget(self.timeline_note)
        self.timeline = BarChart(short_duration)
        self.timeline.setAccessibleName("Gráfico de tempo de jogo no período")
        timeline.body.addWidget(self.timeline)
        cl.addWidget(timeline)

        middle = QHBoxLayout()
        middle.setSpacing(18)
        top_card = Card(padding=20)
        top_card.body.addWidget(label("Mais jogados no período", "section-title"))
        top_card.body.addWidget(label("Clique em um jogo para abrir a página dele.", "faint"))
        self.top_list = RankList(short_duration, clickable=True)
        self.top_list.setAccessibleName("Jogos mais jogados no período")
        self.top_list.activated.connect(lambda game_id: self.window_ref.show_game(int(game_id)))
        top_card.body.addWidget(self.top_list)
        top_card.body.addStretch(1)
        middle.addWidget(top_card, 3)
        week_card = Card(padding=20)
        week_card.body.addWidget(label("Dias da semana", "section-title"))
        self.week_note = label("", "faint", wrap=True)
        week_card.body.addWidget(self.week_note)
        self.week_chart = BarChart(short_duration, height=200)
        self.week_chart.setAccessibleName("Tempo de jogo por dia da semana")
        week_card.body.addWidget(self.week_chart)
        week_card.body.addStretch(1)
        middle.addWidget(week_card, 2)
        cl.addLayout(middle)

        bottom = QHBoxLayout()
        bottom.setSpacing(18)
        platform_card = Card(padding=20)
        platform_card.body.addWidget(label("Plataformas", "section-title"))
        self.platform_list = RankList(short_duration)
        self.platform_list.setAccessibleName("Tempo de jogo por plataforma")
        platform_card.body.addWidget(self.platform_list)
        platform_card.body.addStretch(1)
        bottom.addWidget(platform_card, 3)
        library_card = Card(padding=20)
        library_card.body.addWidget(label("Biblioteca", "section-title"))
        self.library_text = label("", "muted", wrap=True)
        self.library_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        library_card.body.addWidget(self.library_text)
        library_card.body.addStretch(1)
        bottom.addWidget(library_card, 2)
        cl.addLayout(bottom)
        cl.addStretch(1)
        self.content = content
        self.stack.addWidget(content)
        self.body.addWidget(self.stack, 1)

        self.context.sessions.session_ended.connect(self._on_data_changed)
        self.context.library.games_changed.connect(self._on_data_changed)
        self.refresh()

    # ------------------------------------------------------------------ dados
    def _on_data_changed(self, *_args) -> None:
        if self.window_ref.current_page_id == self.page_id:
            self.refresh()

    def on_shown(self) -> None:
        self.refresh()

    def set_period(self, period: str) -> None:
        if period not in PERIODS:
            return
        self.period = period
        self.period_buttons[period].setChecked(True)
        self.refresh()

    def refresh(self) -> None:
        report = compute_stats(self.context.sessions.repo, self.period)
        self.report = report
        has_history = report.first_session is not None
        self.periods_bar.setVisible(has_history)
        self.stack.setCurrentWidget(self.content if has_history else self.empty)
        if not has_history:
            return
        when = PERIOD_TITLES[self.period]
        days = max(1, len(report.buckets)) if report.bucket_kind == "day" else max(
            1, sum((b.end - b.start).days for b in report.buckets))
        self.card_total.set_value(short_duration(report.total_seconds),
                                  f"média de {format_duration(report.total_seconds // days)} por dia"
                                  if report.total_seconds else "nada jogado " + when)
        self.card_sessions.set_value(str(report.sessions),
                                     f"{format_duration(report.average_session)} em média"
                                     if report.sessions else "")
        lib = report.library
        self.card_games.set_value(str(report.games_played),
                                  f"de {_plural(lib.games, 'jogo', 'jogos')} na biblioteca")
        self.card_longest.set_value(short_duration(report.longest_session), report.longest_title)

        per = "dia" if report.bucket_kind == "day" else "mês"
        self.timeline_title.setText(f"Tempo de jogo por {per} {when}")
        if report.is_empty:
            self.timeline_note.setText("Nenhuma sessão neste período. Escolha um período maior acima.")
        elif report.best_day:
            day, seconds = report.best_day
            self.timeline_note.setText(
                f"Dia mais jogado: {WEEKDAYS[day.weekday()].lower()}, {day:%d/%m/%Y} "
                f"({format_duration(seconds)}). Passe o mouse sobre as colunas para ver cada valor.")
        self.timeline.set_items(
            [BarItem(b.label, b.title, b.seconds) for b in report.buckets],
            f"{len(report.buckets)} colunas; total {short_duration(report.total_seconds)}")

        self.top_list.set_items([
            RankItem(g.game_id, g.title, g.seconds, _plural(g.sessions, "sessão", "sessões"))
            for g in report.top_games])
        self.top_list.setVisible(bool(report.top_games))
        week_total = sum(report.weekdays)
        if week_total:
            best = max(range(7), key=lambda i: report.weekdays[i])
            self.week_note.setText(f"Você joga mais às {WEEKDAYS[best].lower()}s" if best < 5
                                   else f"Você joga mais aos {WEEKDAYS[best].lower()}s")
        else:
            self.week_note.setText("Sem sessões neste período.")
        self.week_chart.set_items([BarItem(WEEKDAYS_SHORT[i], WEEKDAYS[i], report.weekdays[i]) for i in range(7)])
        self.platform_list.set_items([RankItem(name, name, seconds) for name, seconds in report.platforms])
        self.platform_list.setVisible(bool(report.platforms))

        lines = [
            f"{_plural(lib.games, 'jogo', 'jogos')} na biblioteca",
            f"{lib.played} já jogado{'s' if lib.played != 1 else ''} "
            f"({round(100 * lib.played / lib.games) if lib.games else 0}%)",
            f"{lib.never_played} nunca jogado{'s' if lib.never_played != 1 else ''}",
            f"{_plural(lib.favorites, 'favorito', 'favoritos')}",
        ]
        if lib.hidden:
            lines.append(f"{_plural(lib.hidden, 'oculto', 'ocultos')}")
        if report.first_session:
            lines.append(f"Primeira sessão registrada em {report.first_session:%d/%m/%Y}")
        self.library_text.setText("<br>".join(lines))
