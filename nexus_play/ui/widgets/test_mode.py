"""Peças visuais do modo de teste de controles: faixa de aviso, lista de
verificação dos componentes e registro de eventos."""

from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QProgressBar, QVBoxLayout, QWidget,
)

from nexus_play.controllers.diagnostics import GROUPS, Component, LogEntry, component_label
from nexus_play.ui.theme import current_palette, rgba
from nexus_play.ui.widgets.common import label

CHIP_COLUMNS = 4
GROUP_COLUMNS = {"stick": 5}      # clique + 4 direções por analógico: uma fileira para cada um
LOG_VISIBLE = 120


def format_clock(seconds: float) -> str:
    seconds = max(0.0, seconds)
    return f"{int(seconds // 60):02d}:{seconds % 60:04.1f}"


class ModeBanner(QFrame):
    """Faixa que mostra, sem dúvida, que o modo de teste está ativo (ponto pulsante)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TestModeBanner")
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 12, 16, 12)
        row.setSpacing(12)
        self.dot = QLabel()
        self.dot.setFixedSize(12, 12)
        row.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.title = QLabel("MODO DE TESTE ATIVO")
        self.text = label("", "muted", wrap=True)
        self.text.setStyleSheet("background: transparent;")
        texts.addWidget(self.title)
        texts.addWidget(self.text)
        row.addLayout(texts, 1)
        self._on = True
        self._timer = QTimer(self)
        self._timer.setInterval(650)
        self._timer.timeout.connect(self._blink)
        self.apply_palette()

    def apply_palette(self) -> None:
        p = current_palette()
        self.setStyleSheet(
            f"QFrame#TestModeBanner {{ background: {rgba(p.accent, 0.12)}; border: 1px solid "
            f"{rgba(p.accent, 0.55)}; border-radius: 12px; }}")
        self.title.setStyleSheet(f"color: {p.accent}; font-weight: 700; letter-spacing: 1px; background: transparent;")
        self._paint_dot()

    def set_text(self, text: str) -> None:
        self.text.setText(text)

    def _paint_dot(self) -> None:
        p = current_palette()
        color = p.accent if self._on else rgba(p.accent, 0.25)
        self.dot.setStyleSheet(f"background: {color}; border-radius: 6px;")

    def _blink(self) -> None:
        self._on = not self._on
        self._paint_dot()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().hideEvent(event)


class Checklist(QWidget):
    """Lista dos componentes do controle; cada um fica verde ao ser verificado."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)
        head = QHBoxLayout()
        self.title = label("Componentes verificados", "section-title")
        head.addWidget(self.title)
        head.addStretch(1)
        self.counter = label("", "muted")
        head.addWidget(self.counter)
        root.addLayout(head)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        root.addWidget(self.bar)
        self.hint = label("", "faint", wrap=True)
        root.addWidget(self.hint)
        self.body = QVBoxLayout()
        self.body.setSpacing(6)
        root.addLayout(self.body)
        self.chips: dict[str, QLabel] = {}
        self._state: dict[str, bool] = {}
        self.apply_palette()

    def apply_palette(self) -> None:
        p = current_palette()
        self.bar.setStyleSheet(
            f"QProgressBar {{ background: {p.surface_hover}; border: none; border-radius: 4px; }} "
            f"QProgressBar::chunk {{ background: {p.success}; border-radius: 4px; }}")
        for key, chip in self.chips.items():
            self._style(chip, self._state.get(key, False))

    def set_components(self, components: list[Component], controller_type: str) -> None:
        while self.body.count():
            item = self.body.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
            elif item.layout() is not None:
                self._drop(item.layout())
        self.chips.clear()
        self._state.clear()
        for group, title in GROUPS:
            members = [c for c in components if c.group == group]
            if not members:
                continue
            self.body.addWidget(label(title, "faint"))
            columns = GROUP_COLUMNS.get(group, CHIP_COLUMNS)
            grid = QGridLayout()
            grid.setHorizontalSpacing(6)
            grid.setVerticalSpacing(6)
            for i, comp in enumerate(members):
                text = component_label(comp.key, controller_type) + ("" if comp.required else " (opcional)")
                chip = QLabel(text)
                chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
                chip.setProperty("tested", False)
                self.chips[comp.key] = chip
                self._state[comp.key] = False
                self._style(chip, False)
                grid.addWidget(chip, i // columns, i % columns)
            for c in range(columns):
                grid.setColumnStretch(c, 1)
            self.body.addLayout(grid)

    @staticmethod
    def _drop(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
            elif item.layout() is not None:
                Checklist._drop(item.layout())

    @staticmethod
    def _style(chip: QLabel, done: bool) -> None:
        p = current_palette()
        if done:
            chip.setStyleSheet(
                f"background: {rgba(p.success, 0.16)}; border: 1px solid {rgba(p.success, 0.6)}; "
                f"border-radius: 9px; padding: 5px 8px; color: {p.success}; font-weight: 600;")
        else:
            chip.setStyleSheet(
                f"background: {p.surface_hover}; border: 1px solid {p.border_strong}; "
                f"border-radius: 9px; padding: 5px 8px; color: {p.text_faint};")

    def update_progress(self, seen: set[str], done: int, total: int) -> None:
        for key, chip in self.chips.items():
            now = key in seen
            if self._state.get(key) != now:
                self._state[key] = now
                chip.setProperty("tested", now)
                self._style(chip, now)
        self.bar.setRange(0, max(1, total))
        self.bar.setValue(done)
        if total and done == total:
            self.counter.setText(f"{done} de {total}: todos verificados")
            self.hint.setText("Tudo respondeu. Se algum componente falhar no uso real, repita o teste.")
        else:
            self.counter.setText(f"{done} de {total}")
            self.hint.setText("Pressione cada botão, aperte os gatilhos até o fim e leve cada analógico "
                              "até as quatro direções. Cada componente fica verde quando responde.")

    def is_done(self, key: str) -> bool:
        return self._state.get(key, False)


class EventLog(QListWidget):
    """Registro dos eventos recebidos (o mais recente no topo)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TestEventLog")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.setMinimumHeight(150)
        self.setMaximumHeight(230)
        self.setAccessibleName("Registro de eventos do controle")
        self._count = 0
        self.apply_palette()

    def apply_palette(self) -> None:
        p = current_palette()
        self.setStyleSheet(
            f"QListWidget#TestEventLog {{ background: {p.surface_alt}; border: 1px solid {p.border_strong}; "
            f"border-radius: 9px; padding: 4px; font-family: Consolas, monospace; }}")

    def add_entries(self, entries: list[LogEntry]) -> None:
        for entry in entries:
            self.insertItem(0, QListWidgetItem(f"{format_clock(entry.seconds)}  {entry.text}"))
        self._count += len(entries)
        while self.count() > LOG_VISIBLE:
            self.takeItem(self.count() - 1)

    def clear_log(self) -> None:
        self.clear()
        self._count = 0

    def texts(self) -> list[str]:
        return [self.item(i).text() for i in range(self.count())]
