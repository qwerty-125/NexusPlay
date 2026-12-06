"""Visualizador dos registros (logs) do Nexus Play."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QHBoxLayout, QLineEdit, QPlainTextEdit, QVBoxLayout,
)

from nexus_play.core import logs
from nexus_play.ui.desktop import open_path
from nexus_play.ui.theme import current_palette
from nexus_play.ui.widgets.common import button, label
from nexus_play.ui.screen_fit import fit_to_screen

LEVEL_FILTERS = [
    ("DEBUG", "Todos os registros"),
    ("INFO", "Informações, avisos e erros"),
    ("WARNING", "Só avisos e erros"),
    ("ERROR", "Só erros"),
]
FOLLOW_INTERVAL_MS = 2000


class _LevelHighlighter(QSyntaxHighlighter):
    """Destaca o nível de cada registro (avisos em amarelo, erros em vermelho)."""

    def __init__(self, document) -> None:
        super().__init__(document)
        p = current_palette()
        self.formats = {}
        for level, color in (("[WARNING]", p.warning), ("[ERROR]", p.danger), ("[CRITICAL]", p.danger)):
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            fmt.setFontWeight(QFont.Weight.Bold)
            self.formats[level] = fmt
        self.faint = QTextCharFormat()
        self.faint.setForeground(QColor(p.text_faint))

    def highlightBlock(self, text: str) -> None:  # noqa: N802
        if len(text) >= 23 and text[4:5] == "-" and text[13:14] == ":":
            self.setFormat(0, 23, self.faint)
        for level, fmt in self.formats.items():
            index = text.find(level)
            if index >= 0:
                self.setFormat(index, len(level), fmt)


class LogViewerDialog(QDialog):
    def __init__(self, log_dir: Path, parent=None) -> None:
        super().__init__(parent)
        self.log_dir = Path(log_dir)
        self.setWindowTitle("Registros do Nexus Play")
        fit_to_screen(self, 1000, 640, 560, 380)
        self.entries: list[logs.LogEntry] = []
        self._last_signature: tuple | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(12)
        root.addWidget(label("Registros (logs)", "section-title"))
        root.addWidget(label("Diagnóstico do que o Nexus Play fez e dos problemas encontrados. Os arquivos ficam "
                             "na pasta de logs e são substituídos aos poucos (até 6 arquivos de 2 MB).",
                             "muted", wrap=True))

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.file_combo = QComboBox()
        self.file_combo.setAccessibleName("Arquivo de log")
        self.file_combo.currentIndexChanged.connect(lambda _i: self.reload())
        bar.addWidget(self.file_combo)
        self.level_combo = QComboBox()
        self.level_combo.setAccessibleName("Nível mínimo")
        for key, text in LEVEL_FILTERS:
            self.level_combo.addItem(text, key)
        self.level_combo.setCurrentIndex(1)
        self.level_combo.currentIndexChanged.connect(lambda _i: self.apply_filter())
        bar.addWidget(self.level_combo)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Procurar nos registros…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(lambda _t: self._filter_timer.start())
        bar.addWidget(self.search_edit, 1)
        self.follow_check = QCheckBox("Acompanhar")
        self.follow_check.setToolTip("Atualiza sozinho a cada 2 segundos")
        self.follow_check.toggled.connect(self._toggle_follow)
        bar.addWidget(self.follow_check)
        root.addLayout(bar)

        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        mono = QFont("Cascadia Mono")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setFamilies(["Cascadia Mono", "Consolas", "Courier New"])
        mono.setPointSizeF(9)
        self.text.setFont(mono)
        self.text.setAccessibleName("Conteúdo dos registros")
        self._highlighter = _LevelHighlighter(self.text.document())
        root.addWidget(self.text, 1)

        footer = QHBoxLayout()
        self.status_label = label("", "muted", wrap=True)
        footer.addWidget(self.status_label, 1)
        self.refresh_btn = button("Atualizar", icon="refresh")
        self.refresh_btn.clicked.connect(self.reload)
        footer.addWidget(self.refresh_btn)
        self.copy_btn = button("Copiar o que está visível", icon="file-text")
        self.copy_btn.clicked.connect(self.copy_visible)
        footer.addWidget(self.copy_btn)
        self.open_btn = button("Abrir pasta", icon="folder")
        self.open_btn.clicked.connect(lambda: open_path(self.log_dir))
        footer.addWidget(self.open_btn)
        close = button("Fechar", variant="primary")
        close.clicked.connect(self.accept)
        footer.addWidget(close)
        root.addLayout(footer)

        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(200)
        self._filter_timer.timeout.connect(self.apply_filter)
        self._follow_timer = QTimer(self)
        self._follow_timer.setInterval(FOLLOW_INTERVAL_MS)
        self._follow_timer.timeout.connect(lambda: self.reload(keep_position=True))
        self.populate_files()

    # ----------------------------------------------------------------- dados
    def populate_files(self) -> None:
        files = logs.log_files(self.log_dir)
        self.file_combo.blockSignals(True)
        self.file_combo.clear()
        for index, path in enumerate(files):
            self.file_combo.addItem("Atual (nexus.log)" if index == 0 and path.name == logs.LOG_FILE_NAME
                                    else f"Anterior: {path.name}", str(path))
        self.file_combo.blockSignals(False)
        self.reload()

    def current_file(self) -> Path | None:
        data = self.file_combo.currentData()
        return Path(data) if data else None

    def reload(self, keep_position: bool = False) -> None:
        path = self.current_file()
        if path is None or not path.is_file():
            self.entries = []
            self.text.setPlainText("")
            self.status_label.setText("Nenhum registro encontrado na pasta de logs.")
            return
        try:
            stat = path.stat()
            signature = (str(path), stat.st_size, stat.st_mtime)
            if keep_position and signature == self._last_signature:
                return
            content, truncated = logs.read_tail(path)
        except OSError as exc:
            self.status_label.setText(f"Não foi possível ler o arquivo: {exc}")
            return
        self._last_signature = signature
        self.entries = logs.parse(content)
        self._truncated = truncated
        self.apply_filter(keep_position=keep_position)

    def visible_entries(self) -> list[logs.LogEntry]:
        return logs.filter_entries(self.entries, self.level_combo.currentData() or "DEBUG",
                                   self.search_edit.text())

    def apply_filter(self, keep_position: bool = False) -> None:
        shown = self.visible_entries()
        bar = self.text.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 4
        self.text.setPlainText("\n".join(e.text() for e in shown))
        if not keep_position or at_end:
            bar.setValue(bar.maximum())
        counts = logs.count_by_level(self.entries)
        parts = [f"{len(shown)} de {len(self.entries)} registros",
                 f"{counts['ERROR']} erro{'s' if counts['ERROR'] != 1 else ''}",
                 f"{counts['WARNING']} aviso{'s' if counts['WARNING'] != 1 else ''}"]
        if getattr(self, "_truncated", False):
            parts.append("arquivo grande: mostrando o final")
        self.status_label.setText(" · ".join(parts))

    def copy_visible(self) -> None:
        QGuiApplication.clipboard().setText(self.text.toPlainText())
        self.status_label.setText("Registros visíveis copiados para a área de transferência.")

    def _toggle_follow(self, on: bool) -> None:
        if on:
            self._follow_timer.start()
            self.reload(keep_position=True)
        else:
            self._follow_timer.stop()

    def done(self, result: int) -> None:  # noqa: D401 - QDialog
        self._follow_timer.stop()
        super().done(result)
