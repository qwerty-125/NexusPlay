"""Página Controles: controles conectados, teste ao vivo, perfis e navegação."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QVBoxLayout, QWidget

from nexus_play.controllers.diagnostics import TestSession
from nexus_play.controllers.inputs import TYPE_LABELS, Device, input_label
from nexus_play.controllers.profiles import (
    Profile, ProfileError, describe_mappings, export_retroarch_remap, process,
)
from nexus_play.controllers.rumble import support_text
from nexus_play.controllers.service import ACTION_LABELS, BUTTON_ACTIONS
from nexus_play.ui import icons
from nexus_play.ui.dialogs import confirm
from nexus_play.ui.dialogs.profile_dialog import ProfileDialog
from nexus_play.ui.pages.base import Page
from nexus_play.ui.theme import current_palette
from nexus_play.ui.theming import set_themed_icon
from nexus_play.ui.widgets.common import (
    Card, MouseOnlyButton, SettingRow, SettingsSection, button, clear_layout, label,
)
from nexus_play.ui.widgets.gamepad_view import GamepadView, describe_pressed
from nexus_play.ui.widgets.test_mode import Checklist, EventLog, ModeBanner
from nexus_play.ui.widgets.vibration_panel import VibrationPanel

log = logging.getLogger("nexus.ui.controllers")

LIMITATION_TEXT = (
    "Os perfis valem para a navegação do Nexus Play e para emuladores que aceitam o arquivo exportado "
    "(RetroArch). Eles não mudam o controle dentro de outros jogos: isso exigiria instalar um driver de "
    "controle virtual. Para remapear em qualquer jogo, use o Steam Input (jogos adicionados à Steam) ou o "
    "DS4Windows (controles PlayStation). Enquanto um jogo aberto pelo Nexus Play está rodando, o Nexus Play "
    "deixa de ler os controles."
)


def profile_summary(profile: Profile) -> str:
    parts = [TYPE_LABELS.get(profile.controller_type, "")]
    parts.append(f"zona morta {int(round(profile.deadzone_left * 100))}% / {int(round(profile.deadzone_right * 100))}%")
    changes = describe_mappings(profile)
    parts.append(f"{len(changes)} botão trocado" if len(changes) == 1 else
                 (f"{len(changes)} botões trocados" if changes else "botões no padrão"))
    if profile.invert_y:
        parts.append("analógico direito invertido")
    return " · ".join(p for p in parts if p)


class ControllersPage(Page):
    page_id = "controllers"
    title = "Controles"
    subtitle = "Controles conectados, teste dos botões, perfis e navegação pelo controle."

    def build(self) -> None:
        self.service = self.context.controllers
        self.repo = self.context.profiles
        self.selected_id: int | None = None
        self.device_rows: dict[int, SettingRow] = {}
        self.test_mode = False
        self.session: TestSession | None = None
        self._waiting = False

        # Saída do modo de teste: no cabeçalho fixo (sempre visível) e só por clique do mouse.
        self.exit_btn = MouseOnlyButton("SAIR DO MODO DE TESTE")
        self.exit_btn.setProperty("variant", "danger")
        set_themed_icon(self.exit_btn, "close", "danger", 16)
        self.exit_btn.setMinimumHeight(40)
        self.exit_btn.setToolTip("Encerra o modo de teste. Só funciona com o clique do mouse.")
        self.exit_btn.setAccessibleName("Sair do modo de teste (somente mouse)")
        self.exit_btn.mouse_clicked.connect(lambda: self.exit_test_mode())
        self.exit_btn.hide()
        self.header_layout.addWidget(self.exit_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        # ---- conectados
        self.devices_section = SettingsSection(
            "Controles conectados", "gamepad",
            "Xbox, PlayStation (DualShock 4 e DualSense), Switch Pro e controles genéricos, por USB ou "
            "Bluetooth. Os controles aparecem aqui assim que são ligados.")
        self.status_label = label("", "muted", wrap=True)
        self.devices_section.body.addWidget(self.status_label)
        self.devices_list = QVBoxLayout()
        self.devices_list.setSpacing(self.devices_section.body.spacing())
        self.devices_section.body.addLayout(self.devices_list)
        self.body.addWidget(self.devices_section)

        # ---- teste ao vivo
        self.test_card = Card()
        self.mode_banner = ModeBanner()
        self.mode_banner.hide()
        self.test_card.body.addWidget(self.mode_banner)
        head = QHBoxLayout()
        head.addWidget(label("Teste ao vivo", "section-title"))
        head.addStretch(1)
        self.apply_profile_check = QCheckBox("Mostrar com o perfil aplicado")
        self.apply_profile_check.setToolTip("Mostra os botões depois das trocas, zonas mortas e inversão do perfil")
        self.apply_profile_check.toggled.connect(lambda _: self.update_live())
        head.addWidget(self.apply_profile_check)
        self.activate_btn = button("ATIVAR MODO DE TESTE", variant="primary", icon="gamepad",
                                   tooltip="Reserva o controle para o teste: ele deixa de navegar no Nexus Play e "
                                           "todas as entradas são monitoradas")
        self.activate_btn.clicked.connect(lambda: self.enter_test_mode())
        head.addWidget(self.activate_btn)
        self.test_card.body.addLayout(head)
        self.test_device_label = label("", "muted", wrap=True)
        self.test_card.body.addWidget(self.test_device_label)
        self.gamepad_view = GamepadView()
        self.test_card.body.addWidget(self.gamepad_view)
        self.pressed_label = label("", "muted", wrap=True)
        self.pressed_label.setAccessibleName("Botões acionados")
        self.test_card.body.addWidget(self.pressed_label)

        self.test_extras = QWidget()
        extras = QVBoxLayout(self.test_extras)
        extras.setContentsMargins(0, 0, 0, 0)
        extras.setSpacing(12)
        self.checklist = Checklist()
        extras.addWidget(self.checklist)
        log_head = QHBoxLayout()
        log_head.addWidget(label("Registro de eventos", "section-title"))
        log_head.addStretch(1)
        self.reset_test_btn = button("Reiniciar teste", icon="refresh",
                                     tooltip="Zera a lista de componentes verificados e o registro")
        self.reset_test_btn.clicked.connect(self.reset_test)
        log_head.addWidget(self.reset_test_btn)
        extras.addLayout(log_head)
        self.event_log = EventLog()
        extras.addWidget(self.event_log)
        self.test_extras.hide()
        self.test_card.body.addWidget(self.test_extras)

        divider = QFrame()
        divider.setProperty("divider", True)
        self.test_card.body.addWidget(divider)
        self.vibration = VibrationPanel(self.service)
        self.test_card.body.addWidget(self.vibration)
        self.body.addWidget(self.test_card)

        # ---- perfis
        self.profiles_section = SettingsSection(
            "Perfis", "sliders",
            "Zonas mortas dos analógicos, sensibilidade dos gatilhos, inversão e troca de botões. Associe um "
            "perfil a um controle (para navegar no Nexus Play) ou a um jogo (na página do jogo).")
        actions = QWidget()
        row = QHBoxLayout(actions)
        row.setContentsMargins(0, 4, 0, 0)
        self.new_profile_btn = button("Novo perfil", variant="primary", icon="plus")
        self.new_profile_btn.clicked.connect(lambda: self.new_profile())
        row.addWidget(self.new_profile_btn)
        row.addStretch(1)
        self.profiles_section.body.addWidget(actions)
        self.profiles_empty = label("Nenhum perfil criado. Sem perfil, os controles usam o padrão: zona morta de "
                                    "15%, gatilhos a partir de 10% e botões sem trocas.", "muted", wrap=True)
        self.profiles_section.body.addWidget(self.profiles_empty)
        self.profiles_list = QVBoxLayout()
        self.profiles_list.setSpacing(self.profiles_section.body.spacing())
        self.profiles_section.body.addLayout(self.profiles_list)
        self.profile_rows: dict[int, SettingRow] = {}
        self.body.addWidget(self.profiles_section)

        # ---- navegação
        self.nav_section = SettingsSection(
            "Navegação pelo controle", "home",
            "Use o controle para navegar pelo Nexus Play quando a janela dele estiver em primeiro plano.")
        self.nav_check = QCheckBox("Ativada")
        self.nav_check.setChecked(bool(self.context.settings.get("controllers.navigation")))
        self.nav_check.toggled.connect(lambda v: self.context.settings.set("controllers.navigation", bool(v)))
        self.nav_section.add_row("Navegar com o controle", "", self.nav_check)
        divider = QFrame()
        divider.setProperty("divider", True)
        self.nav_section.body.addWidget(divider)
        self.nav_help = QVBoxLayout()
        self.nav_help.setSpacing(6)
        self.nav_section.body.addLayout(self.nav_help)
        self.nav_section.add_row("Limitações", LIMITATION_TEXT)
        self.body.addWidget(self.nav_section)
        self.body.addStretch(1)

        self.service.devices_changed.connect(self.refresh_devices)
        self.service.status_changed.connect(self.refresh_devices)
        self.service.profiles_changed.connect(self.refresh_all)
        self.service.input_changed.connect(self._on_input)
        self.refresh_all()

    # ------------------------------------------------------------- atualizar
    def refresh_all(self) -> None:
        self.refresh_profiles()
        self.refresh_devices()

    def _status_text(self) -> str:
        s = self.service
        if s.paused:
            return "Os controles foram liberados enquanto o jogo está aberto. Eles voltam ao fechar o jogo."
        if not s.started:
            return "A leitura de controles ainda não foi iniciada."
        if not s.available:
            return ("Não foi possível ler controles neste computador: " + s.error) if s.error else \
                "Não foi possível ler controles neste computador."
        devices = s.devices()
        if not devices:
            return ("Nenhum controle conectado. Ligue um controle (USB ou Bluetooth); ele aparece aqui "
                    "automaticamente.")
        return f"Lendo pelo {s.backend_label}."

    def refresh_devices(self) -> None:
        devices = self.service.devices() if self.service.available else []
        self.status_label.setText(self._status_text())
        clear_layout(self.devices_list)
        self.device_rows.clear()
        profiles = self.repo.list()
        for i, device in enumerate(devices):
            if i:
                divider = QFrame()
                divider.setProperty("divider", True)
                self.devices_list.addWidget(divider)
            self.devices_list.addWidget(self._device_row(device, profiles))
        ids = [d.instance_id for d in devices]
        if self.selected_id not in ids:
            self.selected_id = ids[0] if ids else None
        self.test_card.setVisible(bool(devices) or self.test_mode)
        self._refresh_test_header()
        if self.test_mode:
            self._sync_session()
        self._fill_nav_help()
        self.update_live()

    def _device_row(self, device: Device, profiles: list[Profile]) -> SettingRow:
        details = [device.type_label]
        if device.connection_label:
            details.append(device.connection_label)
        if device.battery_label:
            details.append(device.battery_label)
        details.append(support_text(device))
        if not device.mapped:
            details.append("sem layout padrão: só o teste dos botões está disponível")
        trailing: list[QWidget] = []
        combo = None
        if device.mapped:
            combo = QComboBox()
            combo.setAccessibleName(f"Perfil do controle {device.name}")
            combo.addItem("Perfil: Padrão", None)
            for p in profiles:
                combo.addItem(f"Perfil: {p.name}", p.id)
            current = self.repo.controller_profile(device.guid)
            combo.setCurrentIndex(max(0, combo.findData(current.id)) if current else 0)
            combo.currentIndexChanged.connect(
                lambda _i, d=device, c=combo: self.set_device_profile(d, c.currentData()))
            trailing.append(combo)
        test_btn = button("Testar", icon="play", tooltip="Mostrar este controle no teste ao vivo")
        test_btn.clicked.connect(lambda _=False, i=device.instance_id: self.select_device(i))
        trailing.append(test_btn)
        row = SettingRow(device.name, " · ".join(details), trailing)
        row.profile_combo = combo  # type: ignore[attr-defined]
        self.device_rows[device.instance_id] = row
        return row

    def refresh_profiles(self) -> None:
        clear_layout(self.profiles_list)
        self.profile_rows.clear()
        profiles = self.repo.list()
        self.profiles_empty.setVisible(not profiles)
        for i, profile in enumerate(profiles):
            if i:
                divider = QFrame()
                divider.setProperty("divider", True)
                self.profiles_list.addWidget(divider)
            games, pads = self.repo.usage(profile.id)
            usage = []
            if games:
                usage.append(f"{games} jogo{'s' if games != 1 else ''}")
            if pads:
                usage.append(f"{pads} controle{'s' if pads != 1 else ''}")
            desc = profile_summary(profile) + (f"\nUsado por {' e '.join(usage)}." if usage else "")
            edit = button("Editar", icon="edit")
            edit.clicked.connect(lambda _=False, pid=profile.id: self.edit_profile(pid))
            export = button("Exportar para RetroArch", icon="download",
                            tooltip="Salvar um arquivo de remapeamento (.rmp) com os botões deste perfil")
            export.clicked.connect(lambda _=False, pid=profile.id: self.export_profile(pid))
            remove = button("", icon="trash", tooltip=f"Remover o perfil {profile.name}")
            remove.setAccessibleName(f"Remover o perfil {profile.name}")
            remove.clicked.connect(lambda _=False, pid=profile.id: self.remove_profile(pid))
            row = SettingRow(profile.name, desc, [edit, export, remove])
            self.profile_rows[profile.id] = row
            self.profiles_list.addWidget(row)

    def _fill_nav_help(self) -> None:
        clear_layout(self.nav_help)
        device = self.service.device(self.selected_id) if self.selected_id is not None else None
        kind = device.controller_type if device else "xbox"
        rows = [(f"{input_label('dpup', kind)[:-2]} ou analógico esquerdo", ACTION_LABELS["move"])]
        rows += [(input_label(b, kind), ACTION_LABELS[a]) for b, a in BUTTON_ACTIONS.items()]
        rows.append(("Analógico direito", ACTION_LABELS["scroll"]))
        for key, action in rows:
            line = QHBoxLayout()
            line.setSpacing(12)
            k = label(key, "chip")
            k.setFixedWidth(220)
            line.addWidget(k)
            line.addWidget(label(action, None), 1)
            self.nav_help.addLayout(line)
        note = ("Os botões acima seguem as trocas do perfil associado ao controle." if device else
                "Com um controle conectado, os nomes dos botões seguem o modelo dele.")
        self.nav_help.addWidget(label(note, "faint", wrap=True))

    # ---------------------------------------------------------- teste ao vivo
    def select_device(self, instance_id: int) -> None:
        self.selected_id = instance_id
        self._refresh_test_header()
        if self.test_mode:
            self._sync_session()
        self._fill_nav_help()
        self.update_live()

    def _selected_device(self) -> Device | None:
        return self.service.device(self.selected_id) if self.selected_id is not None else None

    def _refresh_test_header(self) -> None:
        device = self._selected_device()
        if device is None:
            self.vibration.set_device(None)
            if self.test_mode:
                self.test_device_label.setText("Aguardando um controle conectado…")
            return
        self.gamepad_view.set_device(device.controller_type, device.mapped)
        profile = self.service.profile_for(device.instance_id)
        if self.test_mode:
            text = (f"{device.name} · {device.type_label}. Mostrando as entradas físicas do controle, sem "
                    "perfil e sem trocas de botões.")
        else:
            text = (f"{device.name} · {device.type_label}. Pressione os botões, mova os analógicos e aperte "
                    "os gatilhos.")
            if device.mapped:
                text += f" Perfil: {profile.name}."
        self.test_device_label.setText(text)
        self.apply_profile_check.setVisible(device.mapped and not self.test_mode)
        self.vibration.set_device(device)

    def _on_input(self, instance_id: int) -> None:
        if instance_id != self.selected_id:
            return
        if self.test_mode and self.session is not None:
            state = self.service.state(instance_id)
            if state is not None and self.session.update(state):
                self._refresh_session_views()
        if self.isVisible():
            self.update_live()

    def update_live(self) -> None:
        if self.selected_id is None:
            self.gamepad_view.set_state(None)
            self.pressed_label.setText("")
            return
        device = self.service.device(self.selected_id)
        state = self.service.state(self.selected_id)
        use_profile = self.apply_profile_check.isChecked() and not self.test_mode
        if device is not None and device.mapped and state is not None and use_profile:
            state = process(state, self.service.profile_for(self.selected_id))
        self.gamepad_view.set_state(state)
        text = describe_pressed(state, device.controller_type if device else "generic")
        self.pressed_label.setText(f"Acionado: {text}" if text else "Nenhum botão pressionado.")

    # -------------------------------------------------------------- modo de teste
    def enter_test_mode(self) -> bool:
        """Reserva os controles para o teste. Retorna se o modo foi ativado."""
        if self.test_mode:
            return True
        device = self._selected_device()
        if device is None or not self.service.available:
            self.toast("Conecte um controle para ativar o modo de teste.", "warning")
            return False
        self.test_mode = True
        self._waiting = False
        self.apply_profile_check.setChecked(False)
        self.service.set_exclusive("test_mode")
        self.service.set_fast("test_mode", True)
        self._start_session(device)
        self._apply_mode_ui()
        self._refresh_test_header()
        self.update_live()
        return True

    def exit_test_mode(self, reason: str = "") -> bool:
        """Libera os controles. Só é chamado pelo clique do mouse no botão de saída, ao sair da
        página ou ao fechar o programa; nenhuma entrada do controle chega aqui."""
        if not self.test_mode:
            return False
        self.test_mode = False
        self._waiting = False
        self.vibration.stop()
        self.service.stop_rumble()
        self.service.set_exclusive(None)
        self.service.set_fast("test_mode", False)
        self.session = None
        self.gamepad_view.set_verified(())
        self.event_log.clear_log()
        self._apply_mode_ui()
        self.refresh_devices()
        if reason:
            self.toast(reason, "info")
        return True

    def reset_test(self) -> None:
        if self.session is not None:
            self.session.reset()
            self.event_log.clear_log()
            self._refresh_session_views()

    def _start_session(self, device: Device) -> None:
        self.session = TestSession(device)
        self.checklist.set_components(self.session.components, device.controller_type)
        self.event_log.clear_log()
        self._refresh_session_views()

    def _sync_session(self) -> None:
        """Mantém o teste coerente com os controles conectados (troca, desconexão, reconexão)."""
        device = self._selected_device()
        if device is None:
            if not self._waiting:
                self._waiting = True
                self.mode_banner.set_text("O controle foi desconectado. O modo de teste continua ativo e retoma "
                                          "quando um controle for conectado.")
                self.toast("Controle desconectado. A vibração foi interrompida; o modo de teste aguarda "
                           "a reconexão.", "warning")
            return
        if self._waiting:
            self._waiting = False
        if self.session is None or self.session.device.guid != device.guid:
            self._start_session(device)
        else:
            self.session.device = device
        self.mode_banner.set_text("O controle está reservado para o teste: ele não navega nem executa ações no "
                                  "Nexus Play. Para sair, clique no botão SAIR DO MODO DE TESTE com o mouse.")

    def _refresh_session_views(self) -> None:
        session = self.session
        if session is None:
            return
        done, total = session.progress()
        self.checklist.update_progress(session.seen, done, total)
        self.gamepad_view.set_verified(session.seen)
        new = session.take_new()
        if new:
            self.event_log.add_entries(new)

    def _apply_mode_ui(self) -> None:
        on = self.test_mode
        self.mode_banner.setVisible(on)
        if on:
            self.mode_banner.set_text("O controle está reservado para o teste: ele não navega nem executa ações no "
                                      "Nexus Play. Para sair, clique no botão SAIR DO MODO DE TESTE com o mouse.")
        self.exit_btn.setVisible(on)
        self.activate_btn.setVisible(not on)
        self.test_extras.setVisible(on)
        self.profiles_section.setVisible(not on)
        self.nav_section.setVisible(not on)
        device = self._selected_device()
        self.apply_profile_check.setVisible(not on and device is not None and device.mapped)
        self.test_card.setVisible(on or bool(self.service.devices()))

    # -------------------------------------------------------------- perfis
    def set_device_profile(self, device: Device, profile_id: int | None) -> None:
        try:
            self.repo.set_controller_profile(device, profile_id)
        except ProfileError as exc:
            self.toast(str(exc), "error")
        self.service.notify_profiles_changed()

    def _selected_type(self) -> str | None:
        device = self.service.device(self.selected_id) if self.selected_id is not None else None
        return device.controller_type if device else None

    def new_profile(self, *, show: bool = True) -> ProfileDialog | None:
        dialog = ProfileDialog(self.repo, self, service=self.service if self.service.available else None,
                               controller_type=self._selected_type())
        if not show:
            return dialog
        if dialog.exec() and dialog.saved:
            self.service.notify_profiles_changed()
            self.toast(f"Perfil “{dialog.saved.name}” criado.", "success")
        return None

    def edit_profile(self, profile_id: int, *, show: bool = True) -> ProfileDialog | None:
        profile = self.repo.get(profile_id)
        if profile is None:
            self.refresh_all()
            return None
        dialog = ProfileDialog(self.repo, self, profile=profile,
                               service=self.service if self.service.available else None)
        if not show:
            return dialog
        if dialog.exec() and dialog.saved:
            self.service.notify_profiles_changed()
            self.toast(f"Perfil “{dialog.saved.name}” salvo.", "success")
        return None

    def remove_profile(self, profile_id: int, *, ask: bool = True) -> bool:
        profile = self.repo.get(profile_id)
        if profile is None:
            return False
        games, pads = self.repo.usage(profile_id)
        detail = "Esta ação não pode ser desfeita."
        if games or pads:
            detail = (f"Ele está associado a {games} jogo(s) e {pads} controle(s), que voltarão ao perfil "
                      "padrão. " + detail)
        if ask and not confirm.ask(self, f"Remover o perfil “{profile.name}”?", detail,
                                   confirm_text="Remover", danger=True):
            return False
        self.repo.delete(profile_id)
        self.service.notify_profiles_changed()
        self.toast(f"Perfil “{profile.name}” removido.", "success")
        return True

    def _remaps_folder(self) -> str:
        for player in self.context.library.list_players():
            if (player.preset or "") == "retroarch" and player.executable:
                folder = Path(player.executable).parent / "config" / "remaps"
                if folder.is_dir():
                    return str(folder)
        return str(Path.home() / "Documents")

    def export_profile(self, profile_id: int, path: str | None = None) -> bool:
        profile = self.repo.get(profile_id)
        if profile is None:
            return False
        if path is None:
            safe = "".join(c for c in profile.name if c not in '<>:"/\\|?*').strip() or "perfil"
            path, _ = QFileDialog.getSaveFileName(
                self, "Exportar perfil para o RetroArch", str(Path(self._remaps_folder()) / f"{safe}.rmp"),
                "Remapeamento do RetroArch (*.rmp)")
            if not path:
                return False
        if not path.lower().endswith(".rmp"):
            path += ".rmp"
        try:
            Path(path).write_text(export_retroarch_remap(profile), encoding="utf-8")
        except OSError as exc:
            confirm.error(self, "Não foi possível salvar o arquivo.", str(exc))
            return False
        self.toast("Arquivo salvo. No RetroArch: Menu rápido → Controles → Gerenciar arquivos de "
                   "remapeamento → Carregar arquivo de remapeamento.", "success")
        return True

    # ---------------------------------------------------------------- página
    def on_shown(self) -> None:
        self.service.set_fast("live_test", True)
        self.refresh_all()

    def on_leave(self) -> None:
        self.service.set_fast("live_test", False)
        if self.test_mode:
            # O usuário (mouse/teclado) saiu da página: o controle volta a ser do Nexus Play.
            self.exit_test_mode("Modo de teste encerrado ao sair da página Controles.")

    def hideEvent(self, event) -> None:  # noqa: N802
        self.service.set_fast("live_test", False)
        super().hideEvent(event)

