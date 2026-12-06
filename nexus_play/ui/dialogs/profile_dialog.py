"""Criar e editar perfis de controle."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QScrollArea,
    QSlider, QVBoxLayout, QWidget,
)

from nexus_play.controllers.inputs import MAPPABLE, NONE_TARGET, TYPE_LABELS, input_label
from nexus_play.controllers.profiles import NAME_MAX, PROFILE_TYPES, Profile, ProfileError
from nexus_play.ui.theme import current_palette
from nexus_play.ui.widgets.common import button, label


class PercentSlider(QWidget):
    """Controle deslizante de 0% a 90% com o valor ao lado."""

    def __init__(self, value: float, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 90)
        self.slider.setSingleStep(1)
        self.slider.setPageStep(5)
        self.value_label = QLabel()
        self.value_label.setMinimumWidth(40)
        self.slider.valueChanged.connect(lambda v: self.value_label.setText(f"{v}%"))
        h.addWidget(self.slider, 1)
        h.addWidget(self.value_label)
        self.set_value(value)

    def value(self) -> float:
        return self.slider.value() / 100.0

    def set_value(self, value: float) -> None:
        self.slider.setValue(int(round(value * 100)))
        self.value_label.setText(f"{self.slider.value()}%")


class ProfileDialog(QDialog):
    def __init__(self, repository, parent: QWidget | None = None, *, profile: Profile | None = None,
                 service=None, controller_type: str | None = None) -> None:
        super().__init__(parent)
        self.repository = repository
        self.service = service
        self.original = profile
        self.saved: Profile | None = None
        self._capturing = False
        self._nav_before = True
        self.combos: dict[str, QComboBox] = {}
        self.source_labels: dict[str, QLabel] = {}

        self.setWindowTitle("Editar perfil de controle" if profile else "Novo perfil de controle")
        self.setModal(True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll = scroll
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(24, 22, 24, 8)
        root.setSpacing(12)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        root.addWidget(label(self.windowTitle(), "section-title"))
        root.addWidget(label(
            "O perfil vale para a navegação do Nexus Play e pode ser exportado para o RetroArch. Ele não muda "
            "o controle dentro de outros jogos.", "muted", wrap=True))

        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(8)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.name_edit = QLineEdit()
        self.name_edit.setMaxLength(NAME_MAX)
        self.name_edit.setPlaceholderText("Ex.: Jogos de luta")
        form.addRow("Nome", self.name_edit)
        self.type_combo = QComboBox()
        for kind in PROFILE_TYPES:
            self.type_combo.addItem(TYPE_LABELS[kind], kind)
        self.type_combo.currentIndexChanged.connect(lambda _: self._relabel())
        form.addRow("Para controles", self.type_combo)
        self.dz_left = PercentSlider(0.15)
        form.addRow("Zona morta do analógico esquerdo", self.dz_left)
        self.dz_right = PercentSlider(0.15)
        form.addRow("Zona morta do analógico direito", self.dz_right)
        self.trigger = PercentSlider(0.10)
        form.addRow("Gatilhos contam a partir de", self.trigger)
        self.invert_check = QCheckBox("Inverter o eixo vertical do analógico direito")
        form.addRow("", self.invert_check)
        self.vibration_check = QCheckBox("Vibrar ao abrir um jogo pelo controle")
        form.addRow("", self.vibration_check)
        root.addLayout(form)

        head = QHBoxLayout()
        head.addWidget(label("Botões", "section-title"))
        head.addStretch(1)
        self.detect_btn = button("Detectar botão", icon="gamepad",
                                 tooltip="Pressione um botão no controle para encontrá-lo na lista")
        self.detect_btn.clicked.connect(self.toggle_capture)
        self.detect_btn.setVisible(service is not None)
        head.addWidget(self.detect_btn)
        self.reset_btn = button("Restaurar padrão", icon="refresh")
        self.reset_btn.clicked.connect(self.reset_mappings)
        head.addWidget(self.reset_btn)
        root.addLayout(head)
        self.capture_label = label("", "muted", wrap=True)
        self.capture_label.hide()
        root.addWidget(self.capture_label)
        root.addWidget(label("Escolha o que cada botão faz. Os botões são identificados pela posição no controle.",
                             "faint", wrap=True))

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(2, 1)
        for row, source in enumerate(MAPPABLE):
            src = QLabel()
            self.source_labels[source] = src
            grid.addWidget(src, row, 0)
            grid.addWidget(label("→", "faint"), row, 1)
            combo = QComboBox()
            combo.setAccessibleName(f"Ação do botão {source}")
            for target in MAPPABLE + (NONE_TARGET,):
                combo.addItem("", target)
            self.combos[source] = combo
            grid.addWidget(combo, row, 2)
        root.addLayout(grid)
        root.addStretch(1)

        footer_host = QWidget()
        footer = QHBoxLayout(footer_host)
        footer.setContentsMargins(24, 8, 24, 18)
        self.error_label = label("", None, wrap=True)
        self.error_label.setStyleSheet(f"color: {current_palette().danger};")
        footer.addWidget(self.error_label, 1)
        self.cancel_btn = button("Cancelar")
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = button("Salvar" if profile else "Criar perfil", variant="primary", icon="check")
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self.try_save)
        footer.addWidget(self.cancel_btn)
        footer.addWidget(self.save_btn)
        outer.addWidget(footer_host)

        base = profile or Profile(controller_type=controller_type if controller_type in PROFILE_TYPES else "any")
        self._load(base)
        if service is not None:
            service.pressed.connect(self._on_pressed)

    # -------------------------------------------------------------- dados
    def _kind(self) -> str:
        kind = self.type_combo.currentData()
        return kind if kind != "any" else "generic"

    def _relabel(self) -> None:
        kind = self._kind()
        for source, lbl in self.source_labels.items():
            lbl.setText(input_label(source, kind))
        for combo in self.combos.values():
            for i in range(combo.count()):
                combo.setItemText(i, input_label(combo.itemData(i), kind))

    def _load(self, profile: Profile) -> None:
        self.name_edit.setText(profile.name)
        self.type_combo.setCurrentIndex(max(0, self.type_combo.findData(profile.controller_type)))
        self.dz_left.set_value(profile.deadzone_left)
        self.dz_right.set_value(profile.deadzone_right)
        self.trigger.set_value(profile.trigger_threshold)
        self.invert_check.setChecked(profile.invert_y)
        self.vibration_check.setChecked(profile.vibration)
        self._relabel()
        for source, combo in self.combos.items():
            combo.setCurrentIndex(max(0, combo.findData(profile.target(source))))

    def set_mapping(self, source: str, target: str) -> None:
        combo = self.combos[source]
        combo.setCurrentIndex(max(0, combo.findData(target)))

    def reset_mappings(self) -> None:
        for source in self.combos:
            self.set_mapping(source, source)

    def collect(self) -> Profile:
        return Profile(
            id=self.original.id if self.original else None,
            name=self.name_edit.text(),
            controller_type=self.type_combo.currentData(),
            deadzone_left=self.dz_left.value(), deadzone_right=self.dz_right.value(),
            trigger_threshold=self.trigger.value(),
            invert_y=self.invert_check.isChecked(), vibration=self.vibration_check.isChecked(),
            mappings={s: c.currentData() for s, c in self.combos.items() if c.currentData() != s},
        )

    def try_save(self) -> bool:
        profile = self.collect()
        try:
            self.saved = self.repository.save(profile)
        except ProfileError as exc:
            self.error_label.setText(str(exc))
            if "nome" in str(exc).casefold():
                self.name_edit.setFocus()
            return False
        self.accept()
        return True

    # ------------------------------------------------------------ captura
    def toggle_capture(self) -> None:
        if self.service is None:
            return
        self._set_capturing(not self._capturing)

    def _set_capturing(self, on: bool) -> None:
        if on == self._capturing:
            return
        self._capturing = on
        if on:
            self._nav_before = self.service.navigation_enabled
            self.service.navigation_enabled = False
            self.service.set_fast("profile_dialog", True)
            self.capture_label.setText("Pressione um botão ou gatilho no controle…" if self.service.devices()
                                       else "Nenhum controle conectado. Conecte um controle e tente de novo.")
            self.detect_btn.setText("Cancelar detecção")
        else:
            self.service.navigation_enabled = self._nav_before
            self.service.set_fast("profile_dialog", False)
            self.detect_btn.setText("Detectar botão")
        self.capture_label.setVisible(on)

    def _on_pressed(self, _instance_id: int, source: str) -> None:
        if not self._capturing or source not in self.combos:
            return
        self._set_capturing(False)
        for name, lbl in self.source_labels.items():
            lbl.setStyleSheet(f"color: {current_palette().accent}; font-weight: 600;" if name == source else "")
        combo = self.combos[source]
        self.scroll.ensureWidgetVisible(combo, 24, 60)
        combo.setFocus()
        self.capture_label.setText(f"Botão detectado: {input_label(source, self._kind())}.")
        self.capture_label.show()

    def done(self, result: int) -> None:  # noqa: D401
        self._set_capturing(False)
        if self.service is not None:
            try:
                self.service.pressed.disconnect(self._on_pressed)
            except (RuntimeError, TypeError):
                pass
        super().done(result)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(640, 720)

