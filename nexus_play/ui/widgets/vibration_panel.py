"""Painel de teste de vibração: fraca, forte, contínua, intensidade e parar.

Só oferece o que o controle realmente suporta: se o driver informa que não há
vibração, os botões ficam desativados e o motivo é explicado. Um comando
aceito pelo driver não prova que o motor girou, e o painel diz isso.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QVBoxLayout, QWidget

from nexus_play.controllers.inputs import Device
from nexus_play.controllers.rumble import BOTH, STRONG, WEAK, RumbleResult, motor_levels, support_text
from nexus_play.controllers.service import MAX_RUMBLE_MS, ControllerService
from nexus_play.ui.dialogs import confirm
from nexus_play.ui.widgets.common import button, label

log = logging.getLogger("nexus.ui.controllers")

PULSE_MS = 1500            # duração dos testes "fraca" e "forte"
DEFAULT_INTENSITY = 70


class VibrationPanel(QWidget):
    def __init__(self, service: ControllerService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.device: Device | None = None
        self.continuous = False
        self.last_result: RumbleResult | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)
        root.addWidget(label("Vibração", "section-title"))
        self.status_label = label("", "muted", wrap=True)
        root.addWidget(self.status_label)
        self.detail_label = label("", "warning-text", wrap=True)
        self.detail_label.hide()
        root.addWidget(self.detail_label)
        self.technical_label = label("", "faint", wrap=True)
        self.technical_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.technical_label.hide()
        root.addWidget(self.technical_label)

        self.controls = QWidget()
        controls = QVBoxLayout(self.controls)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(label("Intensidade", None))
        self.intensity = QSlider(Qt.Orientation.Horizontal)
        self.intensity.setRange(0, 100)
        self.intensity.setValue(DEFAULT_INTENSITY)
        self.intensity.setPageStep(10)
        self.intensity.setAccessibleName("Intensidade da vibração")
        self.intensity.valueChanged.connect(self._on_intensity)
        self.intensity_label = QLabel(f"{DEFAULT_INTENSITY}%")
        self.intensity_label.setMinimumWidth(40)
        row.addWidget(self.intensity, 1)
        row.addWidget(self.intensity_label)
        controls.addLayout(row)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.start_btn = button("Ativar vibração", variant="primary", icon="play",
                                tooltip="Vibra com os dois motores até você parar (máximo de 30 segundos)")
        self.start_btn.clicked.connect(self.start)
        self.weak_btn = button("Vibração fraca", tooltip="Motor pequeno (vibração aguda) por 1,5 s")
        self.weak_btn.clicked.connect(self.test_weak)
        self.strong_btn = button("Vibração forte", tooltip="Motor grande (vibração grave) por 1,5 s")
        self.strong_btn.clicked.connect(self.test_strong)
        self.stop_btn = button("Parar vibração", variant="danger", icon="close",
                               tooltip="Interrompe a vibração imediatamente")
        self.stop_btn.clicked.connect(self.stop)
        for b in (self.start_btn, self.weak_btn, self.strong_btn, self.stop_btn):
            buttons.addWidget(b)
        buttons.addStretch(1)
        controls.addLayout(buttons)
        root.addWidget(self.controls)

        self.extended_row = QWidget()
        ext = QVBoxLayout(self.extended_row)
        ext.setContentsMargins(0, 4, 0, 0)
        ext.setSpacing(6)
        self.extended_label = label("", "muted", wrap=True)
        ext.addWidget(self.extended_label)
        ext_buttons = QHBoxLayout()
        self.extended_btn = button("Ativar modo estendido…", icon="sparkle")
        self.extended_btn.clicked.connect(self.toggle_extended)
        ext_buttons.addWidget(self.extended_btn)
        ext_buttons.addStretch(1)
        ext.addLayout(ext_buttons)
        root.addWidget(self.extended_row)

        self.service.rumble_changed.connect(self._on_rumble_changed)
        self.set_device(None)

    # ----------------------------------------------------------------- estado
    def set_device(self, device: Device | None) -> None:
        if (device is None) != (self.device is None) or (
                device is not None and self.device is not None and device.instance_id != self.device.instance_id):
            self.continuous = False
            self.last_result = None
        self.device = device
        self.refresh()

    @property
    def level(self) -> float:
        return self.intensity.value() / 100.0

    def refresh(self) -> None:
        device = self.device
        self.technical_label.hide()
        if device is None:
            self.status_label.setText("Conecte um controle para testar a vibração.")
            self.detail_label.hide()
            self.controls.hide()
            self.extended_row.hide()
            return
        state = device.rumble_state
        # Sem suporte, os botões de teste nem aparecem: nada que sugira uma vibração que não existe.
        self.controls.setVisible(state != "no" and self.service.available)
        extended_possible = device.controller_type == "playstation" and device.connection == "bluetooth"
        self.extended_row.setVisible(extended_possible)
        if extended_possible:
            on = self.service.ps_bluetooth_extended
            self.extended_label.setText(
                "Modo estendido (PlayStation via Bluetooth): " + (
                    "ativado. Se desativar, o controle continua estendido até ser desligado e religado."
                    if on else "desativado. É a única forma de vibrar este controle sem cabo, e muda o formato "
                               "dos dados do controle para outros programas até ele ser desligado e religado."))
            self.extended_btn.setText("Desativar modo estendido" if on else "Ativar modo estendido…")
        if state == "no":
            self.status_label.setText(f"{support_text(device)}: o driver informa que este controle não aceita vibração.")
            note = device.rumble_note
            self.detail_label.setText(note)
            self.detail_label.setVisible(bool(note))
        elif self.last_result is not None and not self.last_result.ok:
            self._show_failure(self.last_result)
        else:
            how = {"yes": "o driver informa que há motores",
                   "unknown": "o controle não informa se tem motores; vale tentar"}[state]
            self.status_label.setText(f"{support_text(device)} ({how}).")
            self.detail_label.hide()
        self._update_buttons()

    def _update_buttons(self) -> None:
        busy = self.device is not None and self.service.is_rumbling(self.device.instance_id)
        self.stop_btn.setEnabled(busy or self.continuous)

    def _show_failure(self, result: RumbleResult) -> None:
        self.status_label.setText("A vibração não foi aceita pelo controle.")
        self.detail_label.setText(result.reason or "O driver recusou o comando de vibração.")
        self.detail_label.show()
        self.technical_label.setText(f"Detalhe técnico: {result.detail}" if result.detail else "")
        self.technical_label.setVisible(bool(result.detail))

    # ------------------------------------------------------------------ ações
    def _send(self, motor: str, duration_ms: int) -> RumbleResult | None:
        if self.device is None:
            return None
        low, high = motor_levels(motor, self.level)
        if low == 0 and high == 0:
            self.status_label.setText("A intensidade está em 0%. Aumente-a para sentir a vibração.")
            return None
        result = self.service.rumble(self.device.instance_id, low, high, duration_ms)
        self.last_result = result
        if result.ok:
            name = {STRONG: "forte (motor grande)", WEAK: "fraca (motor pequeno)", BOTH: "com os dois motores"}[motor]
            self.status_label.setText(
                f"Comando de vibração {name} aceito pelo driver ({result.method}). "
                "Se você não sentir nada, o controle pode não ter motores.")
            self.detail_label.hide()
            self.technical_label.hide()
        else:
            self.continuous = False
            self._show_failure(result)
            self.refresh_after_failure(result)
        self._update_buttons()
        return result

    def refresh_after_failure(self, result: RumbleResult) -> None:
        if result.offer_extended and self.device is not None:
            self.extended_row.show()

    def test_weak(self) -> RumbleResult | None:
        self.continuous = False
        return self._send(WEAK, PULSE_MS)

    def test_strong(self) -> RumbleResult | None:
        self.continuous = False
        return self._send(STRONG, PULSE_MS)

    def start(self) -> RumbleResult | None:
        result = self._send(BOTH, MAX_RUMBLE_MS)
        self.continuous = bool(result and result.ok)
        self._update_buttons()
        return result

    def stop(self) -> None:
        self.continuous = False
        if self.device is not None:
            self.service.stop_rumble(self.device.instance_id)
        else:
            self.service.stop_rumble()
        if self.last_result is None or self.last_result.ok:
            self.status_label.setText("Vibração interrompida.")
        self._update_buttons()

    def _on_intensity(self, value: int) -> None:
        self.intensity_label.setText(f"{value}%")
        if self.continuous and self.device is not None:
            if value == 0:
                self.stop()
            else:
                low, high = motor_levels(BOTH, self.level)
                self.service.rumble(self.device.instance_id, low, high, MAX_RUMBLE_MS)

    def _on_rumble_changed(self, instance_id: int, active: bool) -> None:
        if self.device is not None and instance_id == self.device.instance_id:
            if not active:
                if self.continuous:
                    self.status_label.setText("Vibração encerrada.")
                self.continuous = False
            self._update_buttons()

    # ---------------------------------------------------------- modo estendido
    def toggle_extended(self) -> bool:
        """Liga ou desliga o modo estendido (com confirmação ao ligar). Retorna se mudou."""
        if self.service.ps_bluetooth_extended:
            self.service.set_ps_bluetooth_extended(False)
            self.last_result = None
            self.refresh()
            return True
        if not confirm.ask(
                self, "Ativar o modo estendido para controles PlayStation via Bluetooth?",
                "Com ele o Nexus Play consegue vibrar o controle, mas o controle passa a enviar os dados em "
                "formato estendido até ser desligado e religado. Nesse período, programas que leem o controle "
                "por DirectInput (alguns jogos antigos) podem reconhecê-lo de outra forma ou não responder. "
                "Nada é alterado no Windows. Para desfazer, desative a opção aqui e desligue e religue o "
                "controle. Conectado por cabo USB, o controle não precisa disso.",
                confirm_text="Ativar modo estendido", cancel_text="Cancelar", danger=True):
            return False
        self.service.set_ps_bluetooth_extended(True)
        self.last_result = None
        self.refresh()
        self.status_label.setText(
            "Modo estendido ativado. Teste a vibração; se o controle não responder, desligue-o e ligue-o de novo.")
        return True
