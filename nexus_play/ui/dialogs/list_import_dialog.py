"""Revisão antes de importar uma lista de jogos (JSON ou CSV)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QHeaderView, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from nexus_play.core.library_io import ImportPlan, ImportSummary, apply_import
from nexus_play.core.models import LAUNCH_TYPE_SHORT
from nexus_play.ui.widgets.common import button, label
from nexus_play.ui.screen_fit import fit_to_screen

STATUS_LABELS = {"new": "Novo", "duplicate": "Já na biblioteca", "invalid": "Não será importado"}


class ListImportDialog(QDialog):
    def __init__(self, context, plan: ImportPlan, parent=None) -> None:
        super().__init__(parent)
        self.context = context
        self.plan = plan
        self.summary: ImportSummary | None = None
        self.setWindowTitle("Importar lista de jogos")
        fit_to_screen(self, 900, 600, 560, 380)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(12)
        root.addWidget(label("Importar lista de jogos", "section-title"))
        root.addWidget(label(f"{plan.path.name} ({plan.format.upper()})", "mono"))
        new, dup, bad = plan.count("new"), plan.count("duplicate"), plan.count("invalid")
        parts = [f"{new} novo{'s' if new != 1 else ''}",
                 f"{dup} já na biblioteca", f"{bad} com problema"]
        if plan.sessions:
            parts.append(f"{plan.sessions} sessões de jogo no histórico")
        self.counts_label = label(" · ".join(parts), None)
        root.addWidget(self.counts_label)
        notes = list(plan.notes) + ["As imagens (capas e fundos) não fazem parte da lista; para levá-las, use o "
                                    "backup completo."]
        self.notes_label = label("\n".join(f"• {n}" for n in notes), "muted", wrap=True)
        root.addWidget(self.notes_label)

        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(False)
        self.table.setHeaderLabels(["Linha", "Nome", "Tipo", "Situação", "Detalhe"])
        self.table.setUniformRowHeights(True)
        for row in plan.rows:
            kind = LAUNCH_TYPE_SHORT.get(row.game.launch_type, "") if row.game else ""
            detail = row.message
            if row.warnings:
                detail = (detail + " " if detail else "") + " ".join(row.warnings)
            if row.status == "new" and row.sessions:
                detail = (detail + " " if detail else "") + f"{len(row.sessions)} sessões no histórico."
            item = QTreeWidgetItem([str(row.line), row.title, kind, STATUS_LABELS[row.status], detail])
            item.setToolTip(4, detail)
            item.setData(0, Qt.ItemDataRole.UserRole, row.status)
            self.table.addTopLevelItem(item)
        header = self.table.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.table, 1)

        self.update_check = QCheckBox("Atualizar as informações dos jogos que já estão na biblioteca "
                                      "(nome, descrição, gêneros, notas, categorias)")
        self.update_check.setEnabled(dup > 0)
        self.update_check.toggled.connect(self._refresh_button)
        root.addWidget(self.update_check)

        footer = QHBoxLayout()
        footer.addStretch(1)
        cancel = button("Cancelar")
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        self.import_btn = button("", variant="primary", icon="download")
        self.import_btn.clicked.connect(self.run_import)
        footer.addWidget(self.import_btn)
        root.addLayout(footer)
        self._refresh_button()

    def _refresh_button(self) -> None:
        new = self.plan.count("new")
        dup = self.plan.count("duplicate") if self.update_check.isChecked() else 0
        total = new + dup
        if total == 0:
            self.import_btn.setText("Nada para importar")
        elif dup:
            self.import_btn.setText(f"Importar {new} e atualizar {dup}")
        else:
            self.import_btn.setText(f"Importar {new} jogo{'s' if new != 1 else ''}")
        self.import_btn.setEnabled(total > 0)

    def run_import(self) -> None:
        self.import_btn.setEnabled(False)
        self.summary = apply_import(self.plan, self.context.library, self.context.sessions.repo,
                                    update_existing=self.update_check.isChecked())
        self.accept()
