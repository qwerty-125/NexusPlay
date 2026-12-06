"""Página Plataformas: Flashpoint (Etapa 5) e emuladores e players (Etapa 6)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QVBoxLayout, QWidget

from nexus_play.core import emulators as emu
from nexus_play.core.library import LibraryError
from nexus_play.ui.dialogs import confirm

from nexus_play.integrations.flashpoint import FlashpointError
from nexus_play.ui.desktop import open_path, open_url
from nexus_play.ui.pages.base import Page
from nexus_play.ui.widgets.common import SettingRow, SettingsSection, button, clear_layout, label
from nexus_play.ui.widgets.tasks import BackgroundTask

FLASHPOINT_SITE = "https://flashpointarchive.org/"


class PlatformsPage(Page):
    page_id = "platforms"
    title = "Plataformas"
    subtitle = "Flashpoint, emuladores e outras formas de jogar."

    def build(self) -> None:
        self.fp_section = SettingsSection(
            "Flashpoint", "layers",
            "Jogos e animações Flash, Shockwave, HTML5 e outros, preservados pelo projeto Flashpoint Archive.",
        )
        # Situação da instalação
        self.status_title = label("", "section-title")
        self.status_text = label("", "muted", wrap=True)
        self.status_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.fp_section.body.addWidget(self.status_title)
        self.fp_section.body.addWidget(self.status_text)

        actions = QWidget()
        row = QHBoxLayout(actions)
        row.setContentsMargins(0, 4, 0, 0)
        row.setSpacing(8)
        self.add_games_btn = button("Adicionar jogos do Flashpoint", variant="primary", icon="plus")
        self.add_games_btn.clicked.connect(lambda: self.window_ref.open_flashpoint_browser())
        self.open_fp_btn = button("Abrir o Flashpoint", icon="external")
        self.open_fp_btn.clicked.connect(self.open_flashpoint)
        self.open_folder_btn = button("Abrir pasta", icon="folder")
        self.open_folder_btn.clicked.connect(self.open_folder)
        self.site_btn = button("Site oficial", icon="external", tooltip=FLASHPOINT_SITE)
        self.site_btn.clicked.connect(lambda: open_url(FLASHPOINT_SITE))
        for b in (self.add_games_btn, self.open_fp_btn, self.open_folder_btn, self.site_btn):
            row.addWidget(b)
        row.addStretch(1)
        self.fp_section.body.addWidget(actions)

        self.choose_btn = button("Escolher pasta…", icon="folder")
        self.choose_btn.clicked.connect(lambda: self.choose_folder())
        self.auto_btn = button("Detectar automaticamente", icon="refresh")
        self.auto_btn.clicked.connect(self.use_automatic)
        self.path_row = self.fp_section.add_row("Pasta do Flashpoint", "", [self.auto_btn, self.choose_btn])
        self.library_row = self.fp_section.add_row("Biblioteca principal", "")
        self.add_curations_btn = button("Adicionar curations", icon="plus")
        self.add_curations_btn.clicked.connect(lambda: self.window_ref.open_flashpoint_browser(1))
        self.open_curations_btn = button("Abrir pasta", icon="folder")
        self.open_curations_btn.clicked.connect(self.open_curations_folder)
        self.curations_row = self.fp_section.add_row(
            "Curations (aba Curar)", "", [self.open_curations_btn, self.add_curations_btn])
        self.fp_section.add_row(
            "Como funciona",
            "O Nexus Play não substitui o Flashpoint. Ele lê o catálogo do Flashpoint (sem alterar nada) e, "
            "ao jogar, pede ao Flashpoint Launcher para abrir o jogo — o Launcher baixa os dados quando "
            "necessário, inicia os servidores e escolhe o player certo. O tempo de jogo é medido enquanto um "
            "player do Flashpoint estiver aberto; jogos que rodam dentro da própria janela do Launcher não "
            "têm o tempo medido. Curations (jogos da aba Curar, publicados ou não) são abertas pelo Launcher "
            "exatamente como o botão “Executar” da aba Curar; o Launcher é aberto automaticamente se estiver "
            "fechado.",
        )
        self.body.addWidget(self.fp_section)

        self.emu_section = SettingsSection(
            "Emuladores e players", "gamepad",
            "Programas que abrem arquivos de jogos: emuladores (RetroArch, Dolphin, PCSX2, DuckStation, PPSSPP…), "
            "players de Flash (Ruffle, Flash Player Projector) e navegadores para jogos HTML5 salvos no "
            "computador. O Nexus Play não inclui emuladores nem jogos: use os que você já tem.",
        )
        emu_actions = QWidget()
        erow = QHBoxLayout(emu_actions)
        erow.setContentsMargins(0, 4, 0, 0)
        erow.setSpacing(8)
        self.add_emulator_btn = button("Adicionar emulador ou player", variant="primary", icon="plus")
        self.add_emulator_btn.clicked.connect(lambda: self.add_emulator())
        erow.addWidget(self.add_emulator_btn)
        erow.addStretch(1)
        self.emu_section.body.addWidget(emu_actions)
        self.emu_empty = label("Nenhum emulador ou player configurado ainda.", "muted", wrap=True)
        self.emu_section.body.addWidget(self.emu_empty)
        self.emu_list = QVBoxLayout()
        self.emu_list.setSpacing(self.emu_section.body.spacing())
        self.emu_section.body.addLayout(self.emu_list)
        self.emu_rows: dict[int, object] = {}
        self.body.addWidget(self.emu_section)
        self.body.addStretch(1)
        self.context.library.games_changed.connect(self._refresh_library_count)
        self.context.library.platforms_changed.connect(self.refresh_emulators)
        self.refresh()
        self.refresh_emulators()

    # ---------------------------------------------------------------- estado
    def refresh(self) -> None:
        service = self.context.flashpoint
        install = service.install()
        configured = service.configured_path
        self.auto_btn.setVisible(bool(configured))
        if install is None:
            self.status_title.setText("Flashpoint não encontrado")
            self.status_text.setText(
                (service.last_error + "\n\n" if service.last_error else "")
                + "Instale o Flashpoint (gratuito, no site oficial) e abra-o uma vez. Se ele já estiver "
                "instalado num lugar diferente, use “Escolher pasta…”.")
            self.path_row.set_description("Escolhida por você: " + configured if configured
                                          else "Procurada automaticamente (não encontrada).")
            for b in (self.add_games_btn, self.open_fp_btn, self.open_folder_btn, self.add_curations_btn,
                      self.open_curations_btn):
                b.setEnabled(False)
            self.site_btn.setVisible(True)
        else:
            self.status_title.setText(install.version)
            self.status_text.setText("Lendo o catálogo…")
            self.path_row.set_description(
                ("Escolhida por você: " if configured else "Detectada automaticamente: ") + str(install.root))
            for b in (self.add_games_btn, self.open_fp_btn, self.open_folder_btn, self.add_curations_btn,
                      self.open_curations_btn):
                b.setEnabled(True)
            self.site_btn.setVisible(False)
            self._load_catalog_info()
        self._refresh_library_count()

    def _load_catalog_info(self) -> None:
        service = self.context.flashpoint

        def work(cancel, progress):
            from nexus_play.integrations import flashpoint_curations as fc

            curations = service.curations()
            install = service.install()
            exported = fc.exported_count(install) if install else 0
            try:
                counts = service.catalog().library_counts()
            except Exception as exc:  # noqa: BLE001 - o catálogo pode falhar sem afetar as curations
                counts = exc
            return counts, curations, exported

        task = BackgroundTask(work, self)
        task.finished.connect(self._on_catalog_info)
        self._info_task = task.start()

    def _on_catalog_info(self, data) -> None:
        install = self.context.flashpoint.install()
        if install is None:
            return
        if isinstance(data, BaseException):
            self.status_text.setText(f"Não foi possível ler o Flashpoint: {data}")
            self.add_games_btn.setEnabled(False)
            self.add_curations_btn.setEnabled(False)
            return
        result, curations, exported = data
        self.curations = curations
        incomplete = sum(1 for c in curations if c.problems)
        parts_c = [f"{len(curations)} curation{'s' if len(curations) != 1 else ''} no Flashpoint"]
        if incomplete:
            parts_c.append(f"{incomplete} incompleta{'s' if incomplete != 1 else ''}")
        if exported:
            parts_c.append(f"{exported} exportada{'s' if exported != 1 else ''} em pacote (importe-as na aba "
                           "Curar do Flashpoint para usá-las)")
        self._curations_text = " · ".join(parts_c)
        self.add_curations_btn.setEnabled(bool(curations))
        self._refresh_library_count()
        if isinstance(result, BaseException):
            self.status_text.setText(f"Não foi possível ler o catálogo: {result}")
            self.add_games_btn.setEnabled(False)
            return
        games = result.get("arcade", 0)
        anims = result.get("theatre", 0)

        def n(x: int) -> str:
            return f"{x:,}".replace(",", ".")

        parts = [f"{n(games)} jogos e {n(anims)} animações no catálogo"]
        if install.edition == "Infinity":
            parts.append("Edição Infinity: o Flashpoint baixa cada jogo na primeira vez que ele é aberto")
        if not install.protocol_ok:
            parts.append("O atalho “flashpoint://” do Windows aponta para outra instalação ou está desativado; "
                         "o Nexus Play abre esta instalação diretamente")
        self.status_text.setText(". ".join(parts) + ".")

    def _refresh_library_count(self) -> None:
        count = len(self.context.flashpoint.library_ids())
        self.library_row.set_description(
            "Jogos publicados no catálogo do Flashpoint. " + (
                "Nenhum na sua biblioteca ainda." if not count
                else f"{count} na sua biblioteca."))
        cur = len(self.context.flashpoint.curation_ids())
        base = getattr(self, "_curations_text", "Lendo curations…")
        self.curations_row.set_description(
            (base if base.endswith("…") else base + ".") + " " + ("Nenhuma na sua biblioteca ainda." if not cur else f"{cur} na sua biblioteca."))

    def open_curations_folder(self) -> None:
        from nexus_play.integrations import flashpoint_curations as fc

        install = self.context.flashpoint.install()
        if install is None:
            return
        folder = fc.working_dir(install)
        if not open_path(folder):
            self.toast(f"A pasta de curations não existe ainda: {folder}", "warning")

    def on_shown(self) -> None:
        self._refresh_library_count()
        self.refresh_emulators()

    # ----------------------------------------------------------------- ações
    def open_flashpoint(self) -> None:
        try:
            self.context.flashpoint.open_launcher()
        except FlashpointError as exc:
            self.toast(str(exc), "error")

    def open_folder(self) -> None:
        install = self.context.flashpoint.install()
        if install is not None and not open_path(install.root):
            self.toast(f"Não foi possível abrir a pasta: {install.root}", "error")

    def choose_folder(self, path: str | None = None) -> bool:
        if path is None:
            path = QFileDialog.getExistingDirectory(self, "Escolher a pasta do Flashpoint")
            if not path:
                return False
        try:
            install = self.context.flashpoint.set_path(path)
        except FlashpointError as exc:
            self.toast(str(exc), "error")
            return False
        self.refresh()
        self.toast(f"Flashpoint encontrado: {install.version}", "success")
        return True

    def use_automatic(self) -> None:
        install = self.context.flashpoint.use_automatic()
        self.refresh()
        self.toast("Flashpoint detectado automaticamente." if install
                   else "O Flashpoint não foi encontrado automaticamente.", "success" if install else "warning")

    # ------------------------------------------------- emuladores e players
    def refresh_emulators(self) -> None:
        clear_layout(self.emu_list)
        self.emu_rows = {}
        players = self.context.library.list_players()
        self.emu_empty.setVisible(not players)
        for platform in players:
            divider = QFrame(self.emu_section)
            divider.setProperty("divider", True)
            self.emu_list.addWidget(divider)
            add_btn = button("Adicionar jogos", icon="folder",
                             tooltip="Escolher uma pasta com os jogos (ROMs) desta plataforma")
            add_btn.clicked.connect(lambda _=False, pid=platform.id: self.add_roms(pid))
            add_btn.setEnabled(bool(platform.extensions))
            if not platform.extensions:
                add_btn.setToolTip("Informe as extensões dos jogos (em Editar) para procurar numa pasta.")
            edit_btn = button("Editar", icon="edit")
            edit_btn.clicked.connect(lambda _=False, pid=platform.id: self.edit_emulator(pid))
            remove_btn = button("", variant="ghost", icon="trash", tooltip="Remover")
            remove_btn.clicked.connect(lambda _=False, pid=platform.id: self.remove_emulator(pid))
            row = SettingRow(platform.name, self._describe(platform), [add_btn, edit_btn, remove_btn],
                             self.emu_section)
            self.emu_list.addWidget(row)
            self.emu_rows[platform.id] = row

    @staticmethod
    def _describe(platform) -> str:
        kind = emu.PLAYER_KIND_LABELS.get(platform.kind, "Programa")
        exe = platform.executable or ""
        ok = Path(exe).is_file()
        n = platform.game_count
        parts = [f"{kind} · {exe}" if ok else f"⚠ Programa não encontrado: {exe}"]
        parts.append("Nenhum jogo" if not n else f"{n} jogo{'s' if n != 1 else ''}")
        if platform.extensions:
            parts.append(platform.extensions)
        return "\n".join([parts[0], " · ".join(parts[1:])])

    def add_emulator(self) -> bool:
        from nexus_play.ui.dialogs.emulator_dialog import EmulatorDialog

        dialog = EmulatorDialog(self.context.library, self, detected=emu.detect_installed())
        if not dialog.exec() or dialog.saved is None:
            return False
        self.toast(f"“{dialog.saved.name}” configurado. Use “Adicionar jogos” para escolher a pasta dos jogos.",
                   "success")
        return True

    def edit_emulator(self, platform_id: int) -> bool:
        from nexus_play.ui.dialogs.emulator_dialog import EmulatorDialog

        platform = self.context.library.platforms.get(platform_id)
        if platform is None:
            return False
        dialog = EmulatorDialog(self.context.library, self, platform=platform, detected=emu.detect_installed())
        if not dialog.exec() or dialog.saved is None:
            return False
        self.toast(f"“{dialog.saved.name}” atualizado.", "success")
        return True

    def remove_emulator(self, platform_id: int) -> bool:
        library = self.context.library
        platform = library.platforms.get(platform_id)
        if platform is None:
            return False
        counts = library.platforms.game_counts(platform_id)
        total = sum(counts.values())
        emulated = counts.get("emulator", 0)
        info = "O programa do emulador e os arquivos dos jogos não são apagados do computador."
        if total:
            info = (f"{total} jogo{'s' if total != 1 else ''} da biblioteca usa{'m' if total != 1 else ''} esta "
                    "plataforma e continuará na biblioteca, sem plataforma. ") + (
                f"{emulated} deles só poderá{'ão' if emulated != 1 else ''} ser aberto{'s' if emulated != 1 else ''} "
                "depois que você escolher outro emulador ao editá-lo. " if emulated else "") + info
        if not confirm.ask(self, f"Remover “{platform.name}”?", info, confirm_text="Remover", danger=True):
            return False
        try:
            library.remove_platform(platform_id)
        except LibraryError as exc:
            self.toast(str(exc), "error")
            return False
        self.toast(f"“{platform.name}” removido.", "success")
        return True

    def add_roms(self, platform_id: int, folder: str | None = None) -> int:
        platform = self.context.library.platforms.get(platform_id)
        if platform is None:
            return 0
        if folder is None:
            folder = QFileDialog.getExistingDirectory(self, f"Escolher a pasta dos jogos de {platform.name}")
            if not folder:
                return 0
        return self.window_ref.open_import(roms=(platform, str(Path(folder))))
