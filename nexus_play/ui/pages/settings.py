"""Página de Configurações."""

from __future__ import annotations

import logging
import platform
import sqlite3
from pathlib import Path

import PySide6
from PySide6.QtCore import Qt, qVersion
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QKeySequenceEdit, QLabel,
    QSpinBox, QVBoxLayout, QWidget,
)

from nexus_play.core import backup as full_backup
from nexus_play.core.library_io import LibraryIOError, export_library, read_import
from nexus_play.core.performance import (
    COVER_MEMORY_LABELS, THUMB_CACHE_CHOICES, folder_size, memory_usage, prune_thumbnails,
)
from nexus_play.core.text import format_datetime
from nexus_play.data.database import Database, DatabaseError
from nexus_play.data.repositories.folders import FolderError
from nexus_play.integrations import windows
from nexus_play.ui import shortcuts as shortcut_defs
from nexus_play.ui.desktop import open_path
from nexus_play.ui.dialogs import confirm
from nexus_play.ui.dialogs.list_import_dialog import ListImportDialog
from nexus_play.ui.dialogs.log_dialog import LogViewerDialog
from nexus_play.ui.dialogs.progress import run_with_progress
from nexus_play.ui.pages.base import Page
from nexus_play.ui.theme import THEMES, accent_problem, current_palette
from nexus_play.ui.tray import tray_supported
from nexus_play.ui.widgets.common import SettingsSection, button, clear_layout, label

log = logging.getLogger("nexus.ui.settings")

REASON_LABELS = {
    "auto": "automático",
    "saida": "ao fechar",
    "manual": "manual",
    "pre-migracao": "antes de atualização",
    "pre-restauracao": "antes de restauração",
    "completo": "completo",
}
BACKUPS_LISTED = 8


def format_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}".replace(".", ",")
        size /= 1024
    return f"{num_bytes} B"


def make_startup_registry() -> windows.StartupRegistry:
    """Ponto único de criação (os testes usam uma chave própria do registro)."""
    return windows.StartupRegistry()


def _swatch(colors: list[str], size: int = 16) -> QIcon:
    pixmap = QPixmap(size * len(colors), size)
    pixmap.fill(QColor(0, 0, 0, 0))
    from PySide6.QtGui import QPainter

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    for i, color in enumerate(colors):
        painter.setBrush(QColor(color))
        painter.setPen(QColor(0, 0, 0, 0))
        painter.drawEllipse(i * size + 1, 1, size - 2, size - 2)
    painter.end()
    return QIcon(pixmap)


class SettingsPage(Page):
    page_id = "settings"
    title = "Configurações"
    subtitle = "Aparência, jogos, notificações, backups, desempenho e diagnóstico."

    def build(self) -> None:
        settings = self.context.settings
        self.startup = make_startup_registry()
        self.backup_rows: list[tuple[Path, str]] = []

        # ---- Aparência
        appearance = SettingsSection("Aparência", "palette", "Tema, cor de destaque e animações. "
                                     "As mudanças valem na hora.")
        self.theme_combo = QComboBox()
        self.theme_combo.setAccessibleName("Tema")
        for key, pal in THEMES.items():
            self.theme_combo.addItem(_swatch([pal.surface, pal.accent, pal.accent_2]), pal.name, key)
        self._select_data(self.theme_combo, settings.get("ui.theme"))
        self.theme_combo.currentIndexChanged.connect(self._on_theme_selected)
        appearance.add_row("Tema", "Todos os temas são escuros, pensados para jogar à noite sem ofuscar.",
                           self.theme_combo)
        self.accent_btn = button("Escolher cor…", icon="palette")
        self.accent_btn.clicked.connect(lambda: self.choose_accent())
        self.accent_reset_btn = button("Usar a do tema", variant="ghost")
        self.accent_reset_btn.clicked.connect(lambda: self.set_accent(None))
        self.accent_row = appearance.add_row("Cor de destaque", "", [self.accent_reset_btn, self.accent_btn])
        self.pin_color_btn = button("Escolher cor…", icon="palette")
        self.pin_color_btn.setAccessibleName("Escolher a cor do contorno dos fixados")
        self.pin_color_btn.clicked.connect(lambda: self.choose_pin_color())
        self.pin_color_reset_btn = button("Restaurar amarelo", variant="ghost")
        self.pin_color_reset_btn.clicked.connect(lambda: self.set_pin_color(None))
        self.pin_color_preview = QLabel()
        self.pin_color_preview.setFixedSize(44, 26)
        self.pin_color_preview.setAccessibleName("Prévia da cor do contorno")
        self.pin_color_row = appearance.add_row(
            "Contorno dos jogos fixados", "",
            [self.pin_color_preview, self.pin_color_reset_btn, self.pin_color_btn])
        self.animations_check = self._toggle("ui.animations")
        appearance.add_row(
            "Animações de interface",
            "Transições suaves entre páginas e elementos. Desative em computadores mais modestos.",
            self.animations_check,
        )
        self.body.addWidget(appearance)

        # ---- Jogos
        games = SettingsSection("Jogos e tempo de jogo", "gamepad",
                                "Como o Nexus Play se comporta quando você joga.")
        self.min_session_spin = QSpinBox()
        self.min_session_spin.setRange(0, 600)
        self.min_session_spin.setSuffix(" s")
        self.min_session_spin.setValue(int(settings.get("playtime.min_session_seconds")))
        self.min_session_spin.setMinimumWidth(96)
        self.min_session_spin.valueChanged.connect(
            lambda v: self.context.settings.set("playtime.min_session_seconds", int(v))
        )
        games.add_row(
            "Duração mínima de uma sessão",
            "Sessões mais curtas que isso (por exemplo, um jogo aberto por engano) não entram no tempo de jogo.",
            self.min_session_spin,
        )
        games.add_row(
            "Minimizar o Nexus Play ao jogar",
            "A janela é minimizada quando um jogo abre e volta quando você termina de jogar.",
            self._toggle("launch.minimize_on_play"),
        )
        self.body.addWidget(games)

        # ---- Notificações e bandeja
        notes = SettingsSection("Notificações e bandeja", "bell",
                                "Avisos dentro do app aparecem sempre no canto da janela.")
        supported = tray_supported()
        self.tray_check = self._toggle("tray.enabled")
        self.tray_check.setEnabled(supported)
        notes.add_row("Ícone na bandeja do Windows",
                      "Perto do relógio: abre o Nexus Play, joga um jogo recente ou fecha o app." if supported else
                      "A bandeja do Windows não está disponível nesta sessão.", self.tray_check)
        self.close_to_tray_check = self._toggle("tray.close_to_tray")
        notes.add_row("Fechar para a bandeja",
                      "O botão fechar (X) esconde a janela e o Nexus Play continua na bandeja, contando o tempo dos "
                      "jogos. Para sair, use “Sair do Nexus Play” no ícone da bandeja.", self.close_to_tray_check)
        self.system_notes_check = self._toggle("notifications.system")
        notes.add_row("Avisos do Windows",
                      "Quando a janela está minimizada, na bandeja ou atrás de um jogo, os avisos importantes (fim "
                      "de sessão, erro ao abrir um jogo) aparecem como notificação do Windows. Requer o ícone na "
                      "bandeja.", self.system_notes_check)
        self.body.addWidget(notes)

        # ---- Inicialização
        startup = SettingsSection("Inicialização", "power")
        self.startup_check = QCheckBox()
        self.startup_check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.startup_check.setAccessibleName("Iniciar com o Windows")
        self.startup_check.toggled.connect(self._on_startup_toggled)
        self.startup_row = startup.add_row("Iniciar com o Windows", "", self.startup_check)
        startup.add_row("Abrir minimizado ao iniciar com o Windows",
                        "Começa escondido na bandeja (ou minimizado, sem o ícone da bandeja).",
                        self._toggle("startup.minimized"))
        self.body.addWidget(startup)

        # ---- Biblioteca e importação
        lib = SettingsSection(
            "Biblioteca e importação", "folder",
            "Pastas onde procurar jogos e verificação de arquivos. Nada é importado sem a sua revisão.",
        )
        self.add_folder_btn = button("Adicionar pasta", icon="plus")
        self.add_folder_btn.clicked.connect(lambda: self.add_watched_folder())
        lib.add_row(
            "Pastas monitoradas",
            "Procuradas ao pressionar F5 (e ao abrir, se ativado abaixo). Os jogos novos aparecem para revisão.",
            self.add_folder_btn,
        )
        self.folders_host = QWidget()
        self.folders_layout = QVBoxLayout(self.folders_host)
        self.folders_layout.setContentsMargins(0, 0, 0, 0)
        self.folders_layout.setSpacing(6)
        lib.body.addWidget(self.folders_host)
        lib.add_row(
            "Procurar jogos novos ao abrir",
            "Procura nas pastas monitoradas em segundo plano e avisa se encontrar algo. Não importa sozinho.",
            self._toggle("scan.on_startup"),
        )
        self.check_paths_btn = button("Verificar agora", icon="refresh")
        self.check_paths_btn.clicked.connect(lambda: self.window_ref.check_all_paths(notify=True))
        lib.add_row(
            "Verificar caminhos ao abrir",
            "Confere em segundo plano se os arquivos e pastas dos jogos ainda existem.",
            [self._toggle("library.check_paths_on_startup"), self.check_paths_btn],
        )
        self.clear_ignored_btn = button("Limpar lista", icon="trash")
        self.clear_ignored_btn.clicked.connect(lambda: self.clear_ignored())
        self.ignored_row = lib.add_row("Itens ignorados na importação", "", self.clear_ignored_btn)
        self.body.addWidget(lib)

        # ---- Exportar e importar lista
        io_section = SettingsSection(
            "Exportar e importar lista", "upload",
            "Leve sua lista de jogos para outro computador ou abra numa planilha.")
        self.history_check = QCheckBox("Incluir o histórico de sessões (tempo de jogo) no JSON")
        self.history_check.setChecked(True)
        self.export_btn = button("Exportar lista…", icon="upload")
        self.export_btn.clicked.connect(lambda: self.export_list())
        io_section.add_row(
            "Exportar",
            "JSON: tudo, inclusive categorias, emuladores e (opcional) o histórico de sessões. CSV: uma linha por "
            "jogo, separado por ponto e vírgula, abre direto no Excel. Imagens não entram (use o backup completo).",
            self.export_btn)
        io_section.body.addWidget(self.history_check)
        self.import_list_btn = button("Importar lista…", icon="download")
        self.import_list_btn.clicked.connect(lambda: self.import_list())
        io_section.add_row(
            "Importar",
            "Aceita listas exportadas pelo Nexus Play (JSON ou CSV) e planilhas CSV com pelo menos as colunas "
            "“Nome” e “Destino”. Você revisa antes; jogos que já estão na biblioteca não são duplicados.",
            self.import_list_btn)
        self.body.addWidget(io_section)

        # ---- Backup
        backup = SettingsSection(
            "Backup e restauração", "archive",
            "Cópias de segurança. O backup do banco guarda jogos, histórico, categorias, perfis e configurações; "
            "o backup completo inclui também as capas, fundos e ícones.",
        )
        backup.add_row(
            "Backup automático diário",
            "Cria uma cópia do banco ao abrir o aplicativo se a última tiver mais de 24 horas. Mantém as 10 mais "
            "recentes.",
            self._toggle("backup.auto_daily"),
        )
        backup.add_row(
            "Backup ao fechar",
            "Cria uma cópia do banco ao sair quando houver alterações na sessão.",
            self._toggle("backup.on_exit"),
        )
        self.backup_now_btn = button("Backup do banco", icon="database")
        self.backup_now_btn.setToolTip("Rápido: só o banco de dados")
        self.backup_now_btn.clicked.connect(self._backup_now)
        self.full_backup_btn = button("Backup completo…", variant="primary", icon="archive")
        self.full_backup_btn.setToolTip("Banco de dados + imagens, num arquivo .nexusbackup")
        self.full_backup_btn.clicked.connect(lambda: self.create_full_backup())
        self.last_backup_row = backup.add_row("Criar backup agora", "", [self.backup_now_btn, self.full_backup_btn])
        self.restore_file_btn = button("Restaurar de um arquivo…", icon="restore")
        self.restore_file_btn.clicked.connect(lambda: self.restore_backup())
        self.open_backups_btn = button("Abrir pasta", icon="folder")
        self.open_backups_btn.clicked.connect(lambda: self._open(self.context.paths.backups))
        backup.add_row(
            "Restaurar",
            "Antes de restaurar, o estado atual é guardado num backup completo de segurança. Ao terminar, o Nexus "
            "Play é reiniciado.",
            [self.open_backups_btn, self.restore_file_btn])
        self.backups_host = QWidget()
        self.backups_layout = QVBoxLayout(self.backups_host)
        self.backups_layout.setContentsMargins(0, 0, 0, 0)
        self.backups_layout.setSpacing(6)
        backup.body.addWidget(self.backups_host)
        self.body.addWidget(backup)

        # ---- Desempenho
        perf = SettingsSection("Desempenho", "zap", "Consumo do Nexus Play enquanto você joga e navega.")
        perf.add_row("Dar prioridade ao jogo",
                     "Enquanto um jogo aberto pelo Nexus Play está rodando, o Nexus Play reduz a própria prioridade "
                     "no Windows para sobrar mais processador para o jogo. Só afeta o Nexus Play.",
                     self._toggle("performance.lower_priority"))
        self.cover_memory_combo = QComboBox()
        self.cover_memory_combo.setAccessibleName("Miniaturas na memória")
        for key, text in COVER_MEMORY_LABELS.items():
            self.cover_memory_combo.addItem(text, key)
        self._select_data(self.cover_memory_combo, settings.get("performance.cover_memory"))
        self.cover_memory_combo.currentIndexChanged.connect(
            lambda _i: self.context.settings.set("performance.cover_memory", self.cover_memory_combo.currentData()))
        perf.add_row("Capas guardadas na memória",
                     "Mais capas na memória deixam a rolagem de bibliotecas grandes mais fluida, usando mais RAM.",
                     self.cover_memory_combo)
        self.thumb_limit_combo = QComboBox()
        self.thumb_limit_combo.setAccessibleName("Limite do cache de miniaturas")
        for mb in THUMB_CACHE_CHOICES:
            self.thumb_limit_combo.addItem(f"Até {mb} MB" if mb < 1000 else "Até 1 GB", mb)
        self._select_data(self.thumb_limit_combo, int(settings.get("performance.thumb_cache_mb")))
        self.thumb_limit_combo.currentIndexChanged.connect(self._on_thumb_limit)
        self.clear_cache_btn = button("Limpar cache", icon="trash")
        self.clear_cache_btn.clicked.connect(self.clear_thumbnail_cache)
        self.cache_row = perf.add_row("Cache de miniaturas no disco", "",
                                      [self.thumb_limit_combo, self.clear_cache_btn])
        self.memory_row = perf.add_row("Memória em uso agora", "")
        self.body.addWidget(perf)

        # ---- Dados e diagnóstico
        data = SettingsSection("Dados e diagnóstico", "database", "Onde o Nexus Play guarda suas informações.")
        open_data = button("Abrir", icon="folder")
        open_data.clicked.connect(lambda: self._open(self.context.paths.root))
        data.add_row("Pasta de dados", str(self.context.paths.root), open_data)
        self.view_logs_btn = button("Ver registros", icon="file-text")
        self.view_logs_btn.clicked.connect(lambda: self.open_log_viewer())
        open_logs = button("Abrir pasta", icon="folder")
        open_logs.clicked.connect(lambda: self._open(self.context.paths.logs))
        data.add_row(
            "Registros (logs)",
            "O que o Nexus Play fez e os problemas encontrados, com filtro por nível e busca.",
            [open_logs, self.view_logs_btn],
        )
        self.check_btn = button("Verificar integridade", icon="shield")
        self.check_btn.clicked.connect(self._check_integrity)
        self.db_info_row = data.add_row("Banco de dados", "", self.check_btn)
        self.body.addWidget(data)

        # ---- Atalhos
        shortcuts = SettingsSection("Atalhos de teclado", "keyboard",
                                    "Clique num atalho e pressione a nova combinação. Valem na hora.")
        grid_host = QWidget()
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(8)
        self.shortcut_edits: dict[str, QKeySequenceEdit] = {}
        for row, action in enumerate(shortcut_defs.GLOBAL_ACTIONS):
            grid.addWidget(label(action.description, None), row, 0)
            edit = QKeySequenceEdit()
            edit.setMaximumSequenceLength(1)
            edit.setClearButtonEnabled(True)
            edit.setMaximumWidth(200)
            edit.setAccessibleName(f"Atalho: {action.description}")
            edit.editingFinished.connect(lambda a=action.id: self._on_shortcut_edited(a))
            self.shortcut_edits[action.id] = edit
            grid.addWidget(edit, row, 1)
            reset = button("Padrão", variant="ghost", tooltip=f"Voltar para {action.default}")
            reset.clicked.connect(lambda _=False, a=action.id: self.set_shortcut(a, shortcut_defs.ACTIONS_BY_ID[a].default))
            grid.addWidget(reset, row, 2)
        grid.setColumnStretch(0, 1)
        shortcuts.body.addWidget(grid_host)
        self.shortcut_error = label("", "danger-text", wrap=True)
        self.shortcut_error.hide()
        shortcuts.body.addWidget(self.shortcut_error)
        shortcuts.body.addWidget(label("Atalhos das páginas (fixos)", "faint"))
        fixed_host = QWidget()
        fixed = QGridLayout(fixed_host)
        fixed.setContentsMargins(0, 0, 0, 0)
        fixed.setHorizontalSpacing(24)
        fixed.setVerticalSpacing(6)
        for row, (keys, text) in enumerate(shortcut_defs.PAGE_SHORTCUTS):
            fixed.addWidget(label(keys, "mono"), row, 0)
            fixed.addWidget(label(text, "muted"), row, 1)
        fixed.setColumnStretch(1, 1)
        shortcuts.body.addWidget(fixed_host)
        self.body.addWidget(shortcuts)

        # ---- Sobre
        about = SettingsSection("Sobre o Nexus Play", "info")
        about_text = QLabel(
            f"Versão {self.context.version}<br>"
            f"Python {platform.python_version()} · Qt {qVersion()} · PySide6 {PySide6.__version__} · "
            f"SQLite {sqlite3.sqlite_version}"
        )
        about_text.setProperty("role", "muted")
        about_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        about.body.addWidget(about_text)
        self.body.addWidget(about)
        self.body.addStretch(1)

        self.refresh_shortcuts()
        self.refresh_info()

    # ----------------------------------------------------------------- helpers
    def _toggle(self, key: str) -> QCheckBox:
        check = QCheckBox()
        check.setChecked(bool(self.context.settings.get(key)))
        check.setCursor(Qt.CursorShape.PointingHandCursor)
        check.toggled.connect(lambda value, k=key: self.context.settings.set(k, bool(value)))
        check.setAccessibleName(key)
        return check

    @staticmethod
    def _select_data(combo: QComboBox, value) -> None:
        index = combo.findData(value)
        combo.blockSignals(True)
        combo.setCurrentIndex(index if index >= 0 else 0)
        combo.blockSignals(False)

    def _open(self, path) -> None:
        if not open_path(path):
            self.toast(f"Não foi possível abrir a pasta: {path}", "error")

    def _games_running(self, action: str) -> bool:
        running = self.context.sessions.running_titles()
        if running:
            confirm.error(self, f"Feche os jogos abertos antes de {action}.",
                          "Em execução: " + ", ".join(running))
            return True
        return False

    # -------------------------------------------------------------- aparência
    def _on_theme_selected(self, _index: int) -> None:
        theme = self.theme_combo.currentData()
        accent = self.context.settings.get("ui.accent_color")
        if accent and accent_problem(accent, theme):
            self.context.settings.set("ui.accent_color", None)   # a cor não serve neste tema
        self.context.settings.set("ui.theme", theme)
        self.refresh_appearance()

    def choose_accent(self, color: str | None = None) -> bool:
        if color is None:
            chosen = QColorDialog.getColor(QColor(current_palette().accent), self, "Cor de destaque")
            if not chosen.isValid():
                return False
            color = chosen.name()
        return self.set_accent(color)

    def set_accent(self, color: str | None) -> bool:
        if color is not None:
            color = QColor(color).name().upper()
            problem = accent_problem(color, self.context.settings.get("ui.theme"))
            if problem:
                self.toast(problem, "error")
                return False
        self.context.settings.set("ui.accent_color", color)
        self.refresh_appearance()
        return True

    def refresh_appearance(self) -> None:
        accent = self.context.settings.get("ui.accent_color")
        self.accent_row.set_description(
            f"Personalizada: {accent}. Botões, seleção, gráficos e destaques usam esta cor." if accent else
            "A do tema. Escolha outra para botões, seleção, gráficos e destaques.")
        self.accent_reset_btn.setVisible(bool(accent))

    # ------------------------------------------------------- jogos fixados
    def choose_pin_color(self, color: str | None = None) -> bool:
        if color is None:
            current = QColor(self.context.settings.get("ui.pin_color"))
            chosen = QColorDialog.getColor(current, self, "Contorno dos jogos fixados")
            if not chosen.isValid():
                return False
            color = chosen.name()
        return self.set_pin_color(color)

    def set_pin_color(self, color: str | None) -> bool:
        """Grava a cor (None = amarelo padrão); os cartões mudam na hora."""
        from nexus_play.core.settings import DEFAULTS

        value = QColor(color).name().upper() if color and QColor(color).isValid() else DEFAULTS["ui.pin_color"]
        self.context.settings.set("ui.pin_color", value)
        self.refresh_pin_color()
        return True

    def refresh_pin_color(self) -> None:
        from nexus_play.core.settings import DEFAULTS

        color = self.context.settings.get("ui.pin_color")
        default = color.upper() == DEFAULTS["ui.pin_color"].upper()
        p = current_palette()
        # Prévia: um cartãozinho com o contorno na cor escolhida.
        self.pin_color_preview.setStyleSheet(
            f"background: {p.surface_alt}; border: 2.5px solid {color}; border-radius: 7px;")
        self.pin_color_preview.setToolTip(color)
        self.pin_color_row.set_description(
            ("Amarelo (padrão)" if default else f"Personalizada: {color}") +
            ". Os jogos e instâncias fixados ficam no topo com este contorno.")
        self.pin_color_reset_btn.setVisible(not default)

    # ---------------------------------------------------------- inicialização
    def refresh_startup(self) -> None:
        expected = windows.startup_command(minimized=True)
        try:
            status = self.startup.status(expected)
        except windows.WindowsIntegrationError as exc:
            self.startup_check.setEnabled(False)
            self.startup_row.set_description(str(exc))
            return
        self.startup_check.blockSignals(True)
        self.startup_check.setChecked(status.state in ("on", "other", "disabled"))
        self.startup_check.blockSignals(False)
        texts = {
            "off": "Abre o Nexus Play quando você entra no Windows.",
            "on": "Ativado: o Nexus Play abre quando você entra no Windows.",
            "other": "Ativado, mas apontando para outra cópia do Nexus Play. Desative e ative de novo para usar "
                     "esta.",
            "disabled": "Desativado pelo Windows (Gerenciador de Tarefas → Aplicativos de inicialização). Desmarque "
                        "e marque de novo para reativar.",
        }
        self.startup_row.set_description(texts[status.state])

    def _on_startup_toggled(self, enabled: bool) -> None:
        try:
            if enabled:
                self.startup.enable(windows.startup_command(minimized=True))
            else:
                self.startup.disable()
        except windows.WindowsIntegrationError as exc:
            self.toast(str(exc), "error")
        self.refresh_startup()

    # ---------------------------------------------------------------- pastas
    def refresh_folders(self) -> None:
        folders = self.context.importer.folders
        clear_layout(self.folders_layout)
        watched = folders.list_watched()
        if not watched:
            self.folders_layout.addWidget(label(
                "Nenhuma pasta monitorada. Adicione, por exemplo, a pasta onde você guarda jogos portáteis.",
                "muted", wrap=True))
        for folder in watched:
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(10)
            path_lbl = label(folder.path, "mono")
            path_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            line.addWidget(path_lbl, 1)
            when = format_datetime(folder.last_scan_at) if folder.last_scan_at else "nunca procurada"
            line.addWidget(label(when, "muted"))
            remove = button("Remover", icon="close", tooltip="Parar de monitorar (os jogos continuam na biblioteca)")
            remove.setAccessibleName(f"Remover {folder.path}")
            remove.clicked.connect(lambda _=False, f=folder: self.remove_watched_folder(f.id, f.path))
            line.addWidget(remove)
            self.folders_layout.addWidget(row)
        count = folders.count_ignored()
        self.ignored_row.set_description(
            "Nenhum item ignorado." if not count else
            f"{count} {'itens' if count != 1 else 'item'} não aparece{'m' if count != 1 else ''} mais nas sugestões."
        )
        self.clear_ignored_btn.setEnabled(count > 0)

    def add_watched_folder(self, path: str | None = None) -> bool:
        if path is None:
            path = QFileDialog.getExistingDirectory(self, "Escolher pasta para monitorar")
            if not path:
                return False
        try:
            self.context.importer.folders.add_watched(path)
        except FolderError as exc:
            self.toast(str(exc), "error")
            return False
        self.refresh_folders()
        self.toast("Pasta adicionada. Pressione F5 para procurar jogos nela.", "success")
        return True

    def remove_watched_folder(self, folder_id: int, path: str) -> None:
        if not confirm.ask(self, "Parar de monitorar esta pasta?",
                           f"{path}\n\nOs jogos já importados continuam na biblioteca.",
                           confirm_text="Remover"):
            return
        self.context.importer.folders.remove_watched(folder_id)
        self.refresh_folders()

    def clear_ignored(self) -> None:
        if not confirm.ask(self, "Limpar a lista de itens ignorados?",
                           "Eles voltarão a aparecer como sugestões na próxima importação.",
                           confirm_text="Limpar"):
            return
        removed = self.context.importer.folders.clear_ignored()
        self.refresh_folders()
        self.toast(f"{removed} {'itens' if removed != 1 else 'item'} removido{'s' if removed != 1 else ''} da lista.",
                   "success")

    # ------------------------------------------------------ exportar/importar
    def export_list(self, path: str | None = None, game_ids: list[int] | None = None) -> bool:
        if path is None:
            default = str(Path.home() / "Documents" / "Nexus Play - jogos.json")
            path, _filter = QFileDialog.getSaveFileName(
                self, "Exportar lista de jogos", default,
                "Lista do Nexus Play (*.json);;Planilha CSV (*.csv)")
            if not path:
                return False
        target = Path(path)
        if target.suffix.casefold() not in (".json", ".csv"):
            target = target.with_suffix(".json")
        try:
            summary = export_library(self.context.library, self.context.sessions.repo, target, game_ids,
                                     include_history=self.history_check.isChecked(),
                                     app_version=self.context.version)
        except LibraryIOError as exc:
            self.toast(str(exc), "error")
            return False
        extra = f" e {summary.sessions} sessões" if summary.sessions else ""
        self.toast(f"{summary.games} jogo{'s' if summary.games != 1 else ''}{extra} exportado"
                   f"{'s' if summary.games != 1 or summary.sessions else ''} para {target.name}.", "success")
        return True

    def import_list(self, path: str | None = None) -> int:
        """Abre a revisão da importação. Retorna quantos jogos entraram."""
        if path is None:
            path, _filter = QFileDialog.getOpenFileName(
                self, "Importar lista de jogos", str(Path.home() / "Documents"),
                "Listas de jogos (*.json *.csv);;Todos os arquivos (*)")
            if not path:
                return 0
        try:
            plan = read_import(Path(path), self.context.library)
        except LibraryIOError as exc:
            confirm.error(self, "Não foi possível ler a lista.", str(exc))
            return 0
        dialog = ListImportDialog(self.context, plan, self)
        dialog.exec()
        summary = dialog.summary
        if summary is None:
            return 0
        parts = []
        if summary.added:
            parts.append(f"{summary.added} jogo{'s' if summary.added != 1 else ''} adicionado"
                         f"{'s' if summary.added != 1 else ''}")
        if summary.updated:
            parts.append(f"{summary.updated} atualizado{'s' if summary.updated != 1 else ''}")
        if summary.sessions:
            parts.append(f"{summary.sessions} sessões de histórico")
        text = ", ".join(parts) or "Nenhum jogo importado"
        if summary.errors:
            confirm.error(self, f"{text}. Alguns itens tiveram problemas:", "\n".join(summary.errors[:12]))
        else:
            self.toast(text + ".", "success")
        if summary.added:
            self.window_ref.check_all_paths(notify=False)
        return summary.added

    # ---------------------------------------------------------------- backups
    def _backup_now(self) -> None:
        try:
            path = self.context.db.backup("manual")
        except (DatabaseError, OSError, sqlite3.Error) as exc:
            self.toast(f"Falha ao criar backup: {exc}", "error")
            return
        self.refresh_info()
        self.toast(f"Backup do banco criado: {path.name}", "success")

    def create_full_backup(self, path: str | None = None) -> Path | None:
        if path is None:
            default = str(self.context.paths.backups / full_backup.default_name())
            path, _filter = QFileDialog.getSaveFileName(
                self, "Salvar backup completo", default, "Backup do Nexus Play (*.nexusbackup)")
            if not path:
                return None
        context = self.context
        try:
            created, manifest = run_with_progress(
                self, "Criando o backup completo…",
                lambda progress: full_backup.create_full_backup(
                    context.db, context.paths, Path(path), app_version=context.version, progress=progress))
        except full_backup.BackupError as exc:
            confirm.error(self, "Não foi possível criar o backup completo.", str(exc))
            return None
        self.refresh_info()
        self.toast(f"Backup completo criado: {created.name} ({manifest.games} jogos, {manifest.image_count} "
                   f"imagens, {format_size(created.stat().st_size)}).", "success")
        return created

    def list_backups(self) -> list[tuple[Path, object, str, int]]:
        """Backups da pasta padrão, dos dois tipos, mais novos primeiro."""
        items = [(b.path, b.created_at, b.reason, b.size_bytes) for b in self.context.db.list_backups()]
        items += [(b.path, b.created_at, b.reason, b.size_bytes)
                  for b in full_backup.list_full_backups(self.context.paths.backups)]
        items.sort(key=lambda i: (i[1], i[0].name), reverse=True)
        return items

    def refresh_backups(self) -> None:
        clear_layout(self.backups_layout)
        items = self.list_backups()
        self.backup_rows = [(path, reason) for path, _c, reason, _s in items[:BACKUPS_LISTED]]
        if not items:
            self.backups_layout.addWidget(label("Nenhum backup criado ainda.", "muted"))
            return
        self.backups_layout.addWidget(label(
            f"Backups na pasta padrão ({len(items)}; mostrando os {min(len(items), BACKUPS_LISTED)} mais recentes)",
            "faint"))
        for path, created, reason, size in items[:BACKUPS_LISTED]:
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(10)
            full = path.suffix == full_backup.EXTENSION
            kind = "Completo" if full else "Banco"
            line.addWidget(label(f"{created:%d/%m/%Y %H:%M}", "mono"))
            line.addWidget(label(f"{kind} · {REASON_LABELS.get(reason, reason)} · {format_size(size)}", "muted"), 1)
            restore = button("Restaurar", icon="restore", tooltip=path.name)
            restore.setAccessibleName(f"Restaurar {path.name}")
            restore.clicked.connect(lambda _=False, p=path: self.restore_backup(str(p)))
            line.addWidget(restore)
            self.backups_layout.addWidget(row)

    def restore_backup(self, path: str | None = None) -> bool:
        """Restaura um backup completo (.nexusbackup) ou do banco (.db) e reinicia."""
        if path is None:
            path, _filter = QFileDialog.getOpenFileName(
                self, "Restaurar backup", str(self.context.paths.backups),
                "Backups do Nexus Play (*.nexusbackup *.db)")
            if not path:
                return False
        if self._games_running("restaurar um backup"):
            return False
        source = Path(path)
        db = self.context.db
        is_full = source.suffix.casefold() == full_backup.EXTENSION
        try:
            if is_full:
                manifest = full_backup.read_manifest(source)
                when = format_datetime(manifest.created_at)
                details = (f"Criado em {when}: {manifest.games} jogos, {manifest.sessions} sessões, "
                           f"{manifest.image_count} imagens.")
            else:
                Database.validate_backup(source)
                details = "Backup só do banco de dados: as imagens atuais são mantidas."
        except (full_backup.BackupError, DatabaseError) as exc:
            confirm.error(self, "Este arquivo não pode ser restaurado.", str(exc))
            return False
        if not confirm.ask(
                self, "Restaurar este backup?",
                f"{source.name}\n{details}\n\nA biblioteca atual será substituída pela do backup. Antes, o estado "
                "atual é guardado num backup completo de segurança. O Nexus Play será reiniciado ao terminar.",
                confirm_text="Restaurar e reiniciar", danger=True):
            return False
        context = self.context
        try:
            prepared = run_with_progress(
                self, "Preparando a restauração…",
                lambda progress: full_backup.prepare_restore(db, context.paths, source,
                                                             app_version=context.version, progress=progress)
                if is_full else full_backup.create_full_backup(
                    db, context.paths, app_version=context.version, reason="pre-restauracao")[0])
            if is_full:
                full_backup.commit_restore(db, context.paths, prepared)
            else:
                db.restore(source)
        except (full_backup.BackupError, DatabaseError, OSError) as exc:
            log.exception("Restauração falhou")
            confirm.error(self, "A restauração não foi concluída.", str(exc))
            return False
        log.info("Restauração concluída a partir de %s; reiniciando", source)
        self.window_ref.request_restart()
        return True

    # ------------------------------------------------------------- desempenho
    def _on_thumb_limit(self, _index: int) -> None:
        mb = int(self.thumb_limit_combo.currentData())
        self.context.settings.set("performance.thumb_cache_mb", mb)
        prune_thumbnails(self.context.paths.thumbs, mb * 1024 * 1024)
        self.refresh_performance()

    def clear_thumbnail_cache(self) -> None:
        removed = self.context.assets.clear_thumbnails()
        self.refresh_performance()
        self.toast(f"Cache limpo: {removed} miniatura{'s' if removed != 1 else ''} apagada"
                   f"{'s' if removed != 1 else ''}. Elas são recriadas quando necessário.", "success")

    def refresh_performance(self) -> None:
        size = folder_size(self.context.paths.thumbs)
        self.cache_row.set_description(
            f"Ocupando {format_size(size)}. Miniaturas são cópias reduzidas das capas; as usadas há mais tempo são "
            "apagadas ao passar do limite e recriadas quando necessário.")
        used = memory_usage()
        self.memory_row.set_description(f"{format_size(used)} (Nexus Play)" if used else "Não disponível.")

    # ----------------------------------------------------------------- logs
    def open_log_viewer(self) -> LogViewerDialog:
        dialog = LogViewerDialog(self.context.paths.logs, self)
        dialog.open()
        return dialog

    # --------------------------------------------------------------- atalhos
    def refresh_shortcuts(self) -> None:
        keys = shortcut_defs.effective(self.context.settings.get("shortcuts.custom"))
        for action_id, edit in self.shortcut_edits.items():
            edit.blockSignals(True)
            edit.setKeySequence(QKeySequence(keys[action_id]))
            edit.blockSignals(False)

    def _on_shortcut_edited(self, action_id: str) -> None:
        edit = self.shortcut_edits[action_id]
        self.set_shortcut(action_id, edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText))

    def set_shortcut(self, action_id: str, keys: str) -> bool:
        custom = dict(self.context.settings.get("shortcuts.custom") or {})
        problem = shortcut_defs.conflict(custom, action_id, keys)
        if problem:
            self.shortcut_error.setText(problem)
            self.shortcut_error.show()
            self.refresh_shortcuts()
            return False
        self.shortcut_error.hide()
        self.context.settings.set("shortcuts.custom", shortcut_defs.with_change(custom, action_id, keys))
        self.refresh_shortcuts()
        return True

    # --------------------------------------------------------------- geral
    def refresh_info(self) -> None:
        self.refresh_folders()
        self.refresh_appearance()
        self.refresh_pin_color()
        self.refresh_startup()
        db = self.context.db
        last = self.list_backups()
        if not last:
            text = "Nenhum backup criado ainda."
        else:
            _path, created, reason, size = last[0]
            text = f"Último: {created:%d/%m/%Y %H:%M} · {REASON_LABELS.get(reason, reason)} · {format_size(size)}"
        self.last_backup_row.set_description(text)
        self.refresh_backups()
        self.refresh_performance()
        try:
            size = db.path.stat().st_size if db.path.exists() else 0
        except OSError:
            size = 0
        self.db_info_row.set_description(
            f"Esquema versão {db.schema_version()} · {format_size(size)} · {db.path.name}",
        )

    def on_shown(self) -> None:
        self.refresh_info()

    def _check_integrity(self) -> None:
        if self.context.db.quick_check():
            self.toast("Banco de dados íntegro. Nenhum problema encontrado.", "success")
        else:
            self.toast(
                "Foram encontrados problemas no banco. Restaure um backup recente para evitar perda de dados.",
                "error",
            )
