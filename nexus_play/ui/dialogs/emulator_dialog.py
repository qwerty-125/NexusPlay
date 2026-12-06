"""Configuração de um emulador ou player: predefinição, programa, modelo de
argumentos, pasta de trabalho e extensões, com prévia do comando."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QScrollArea, QVBoxLayout,
    QWidget,
)

from nexus_play.core import emulators as emu
from nexus_play.core.library import LibraryError
from nexus_play.core.models import Platform
from nexus_play.ui.theme import current_palette
from nexus_play.ui.widgets.common import button, label

EXE_FILTER = "Programas (*.exe);;Todos os arquivos (*.*)"


class ExtensionsEditor(QWidget):
    """Tipos de arquivo do emulador: um campo por extensão, organizados na
    vertical, com “+ Adicionar tipo de arquivo” embaixo e remoção individual."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.rows: list[tuple[QWidget, QLabel, QLineEdit, QLabel]] = []   # linha, título, campo, erro
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.rows_layout = QVBoxLayout()
        self.rows_layout.setSpacing(8)
        layout.addLayout(self.rows_layout)
        self.empty_label = label("Nenhum tipo de arquivo ainda.", "faint")
        layout.addWidget(self.empty_label)
        add_row = QHBoxLayout()
        self.add_btn = button("Adicionar tipo de arquivo", icon="plus")
        self.add_btn.clicked.connect(lambda: self.add_field(focus=True))
        add_row.addWidget(self.add_btn)
        add_row.addStretch(1)
        layout.addLayout(add_row)
        self._refresh()

    # ---------------------------------------------------------------- campos
    def add_field(self, text: str = "", focus: bool = False) -> QLineEdit:
        if len(self.rows) >= emu.MAX_EXTENSIONS:
            self.add_btn.setEnabled(False)
            return self.rows[-1][2]
        holder = QWidget(self)
        v = QVBoxLayout(holder)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(3)
        title = QLabel()
        v.addWidget(title)
        line = QHBoxLayout()
        line.setSpacing(8)
        edit = QLineEdit(text)
        edit.setPlaceholderText(".sfc")
        edit.setMaxLength(12)
        remove = button("", variant="ghost", icon="trash", tooltip="Remover este tipo de arquivo")
        line.addWidget(edit, 1)
        line.addWidget(remove)
        v.addLayout(line)
        error = label("", None, wrap=True)
        error.setStyleSheet(f"color: {current_palette().danger}; font-size: 9pt;")
        error.hide()
        v.addWidget(error)
        entry = (holder, title, edit, error)
        self.rows.append(entry)
        self.rows_layout.addWidget(holder)
        edit.editingFinished.connect(lambda e=edit: self._normalize(e))
        edit.textChanged.connect(lambda _t, e=edit: self._clear_error(e))
        remove.clicked.connect(lambda _=False, h=holder: self.remove_field(h))
        self._refresh()
        if focus:
            edit.setFocus()
        return edit

    def remove_field(self, holder: QWidget) -> None:
        for entry in list(self.rows):
            if entry[0] is holder:
                self.rows.remove(entry)
                self.rows_layout.removeWidget(holder)
                holder.hide()
                holder.deleteLater()
        self._refresh()

    def _refresh(self) -> None:
        for n, (_h, title, _e, _err) in enumerate(self.rows, start=1):
            title.setText(f"Tipo de arquivo {n}:")
        self.empty_label.setVisible(not self.rows)
        self.add_btn.setEnabled(len(self.rows) < emu.MAX_EXTENSIONS)
        self.changed.emit()

    def _normalize(self, edit: QLineEdit) -> None:
        """Ao sair do campo, '.SMC' e 'smc' viram '.smc'."""
        try:
            edit.setText(emu.normalize_extension(edit.text())) if edit.text().strip() else None
        except emu.EmulatorError:
            pass   # o erro aparece ao salvar

    def _clear_error(self, edit: QLineEdit) -> None:
        for _h, _t, e, err in self.rows:
            if e is edit:
                err.hide()
                e.setProperty("invalid", False)
                e.style().unpolish(e)
                e.style().polish(e)
        self.changed.emit()

    # ----------------------------------------------------------------- dados
    def texts(self) -> list[str]:
        return [e.text() for _h, _t, e, _err in self.rows]

    def values(self) -> list[str]:
        """Extensões válidas dos campos, já padronizadas (ignora as inválidas)."""
        result = []
        for text in self.texts():
            try:
                ext = emu.normalize_extension(text)
            except emu.EmulatorError:
                continue
            if ext not in result:
                result.append(ext)
        return result

    def set_values(self, values) -> None:
        for entry in list(self.rows):
            self.remove_field(entry[0])
        for ext in values:
            self.add_field(ext)

    def validate(self) -> bool:
        """Mostra o erro de cada campo; devolve True se todos estão corretos."""
        errors = emu.validate_extension_fields(self.texts())
        first = None
        for (_h, _t, edit, err), message in zip(self.rows, errors):
            err.setText(message or "")
            err.setVisible(bool(message))
            edit.setProperty("invalid", bool(message))
            edit.style().unpolish(edit)
            edit.style().polish(edit)
            if message and first is None:
                first = edit
        if first is not None:
            first.setFocus()
        return first is None


class EmulatorDialog(QDialog):
    def __init__(self, library, parent: QWidget | None = None, *, platform: Platform | None = None,
                 detected: dict[str, str] | None = None) -> None:
        super().__init__(parent)
        self.library = library
        self.original = platform
        self.detected = detected if detected is not None else {}
        self.saved: Platform | None = None
        self._last_preset: str | None = None

        self.setWindowTitle("Editar emulador ou player" if platform else "Adicionar emulador ou player")
        self.setModal(True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(24, 22, 24, 8)
        root.setSpacing(12)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        root.addWidget(label(self.windowTitle(), "section-title"))
        root.addWidget(label(
            "O programa escolhido abre os jogos desta plataforma: o arquivo do jogo (ROM, SWF, HTML…) é "
            "passado a ele pelos argumentos. O Nexus Play não inclui emuladores; use os que já estão no "
            "seu computador.", "muted", wrap=True))

        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(8)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        self.preset_combo = QComboBox()
        for p in emu.PRESETS:
            text = p.label + ("  ·  encontrado" if p.key in self.detected else "")
            self.preset_combo.addItem(text, p.key)
        self.preset_combo.currentIndexChanged.connect(lambda _: self._on_preset_changed())
        form.addRow("Programa", self.preset_combo)

        self.exe_edit = QLineEdit()
        self.exe_edit.setPlaceholderText(r"C:\Emuladores\emulador.exe")
        self.exe_edit.textChanged.connect(lambda _: self._on_exe_changed())
        self.exe_btn = button("Procurar…", icon="folder")
        self.exe_btn.clicked.connect(self.browse_exe)
        form.addRow("Arquivo do programa", self._pair(self.exe_edit, self.exe_btn))

        self.core_combo = QComboBox()
        self.core_combo.currentIndexChanged.connect(lambda _: self._on_core_changed())
        self.core_label = QLabel("Núcleo (core)")
        form.addRow(self.core_label, self.core_combo)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Ex.: Super Nintendo (Snes9x)")
        self.name_edit.setMaxLength(80)
        form.addRow("Nome da plataforma", self.name_edit)

        self.args_edit = QLineEdit()
        self.args_edit.textChanged.connect(lambda _: self._update_preview())
        form.addRow("Argumentos", self.args_edit)
        form.addRow("", label("Marcadores: {rom} = arquivo do jogo (obrigatório, entre aspas), {rom_dir} = pasta "
                              "do jogo, {rom_name} = nome do arquivo sem extensão, {emu_dir} = pasta do programa.",
                              "faint", wrap=True))

        self.workdir_edit = QLineEdit()
        self.workdir_edit.setPlaceholderText("Opcional. Padrão: a pasta do programa")
        self.workdir_btn = button("Procurar…", icon="folder")
        self.workdir_btn.clicked.connect(self.browse_workdir)
        form.addRow("Pasta de trabalho", self._pair(self.workdir_edit, self.workdir_btn))

        self.extensions = ExtensionsEditor()
        ext_caption = QLabel("Tipos de arquivo")
        ext_caption.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        ext_caption.setContentsMargins(0, 22, 0, 0)
        form.addRow(ext_caption, self.extensions)
        form.addRow("", label("Todos os tipos pertencem a este emulador. Arquivos com qualquer um deles são "
                              "reconhecidos como jogos dele ao adicionar jogos, importar e cadastrar.",
                              "faint", wrap=True))
        root.addLayout(form)

        self.note_label = label("", "muted", wrap=True)
        root.addWidget(self.note_label)
        root.addWidget(label("Comando de exemplo", "faint"))
        self.preview_label = label("", None, wrap=True)
        self.preview_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.preview_label.setStyleSheet(
            f"font-family: Consolas, monospace; padding: 8px; border-radius: 6px; "
            f"background: {current_palette().surface_alt};")
        root.addWidget(self.preview_label)
        root.addStretch(1)

        footer_host = QWidget()
        footer = QHBoxLayout(footer_host)
        footer.setContentsMargins(24, 8, 24, 18)
        self.error_label = label("", None, wrap=True)
        self.error_label.setStyleSheet(f"color: {current_palette().danger};")
        footer.addWidget(self.error_label, 1)
        self.cancel_btn = button("Cancelar")
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = button("Salvar" if platform else "Adicionar", variant="primary", icon="check")
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self.try_save)
        footer.addWidget(self.cancel_btn)
        footer.addWidget(self.save_btn)
        outer.addWidget(footer_host)

        if platform is not None:
            self._load(platform)
        else:
            first = next((p.key for p in emu.PRESETS if p.key in self.detected), "custom")
            self.set_preset(first)

    @staticmethod
    def _pair(edit: QWidget, btn: QWidget) -> QWidget:
        holder = QWidget()
        h = QHBoxLayout(holder)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        h.addWidget(edit, 1)
        h.addWidget(btn)
        return holder

    # ---------------------------------------------------------- predefinição
    def preset(self) -> emu.Preset:
        return emu.preset(self.preset_combo.currentData())

    def set_preset(self, key: str) -> None:
        idx = self.preset_combo.findData(key)
        self.preset_combo.setCurrentIndex(max(0, idx))
        self._on_preset_changed()

    def _on_preset_changed(self) -> None:
        """Preenche os campos com a predefinição (sem apagar o que o usuário
        mudou à mão em relação à predefinição anterior)."""
        p = self.preset()
        old = emu.preset(self._last_preset) if self._last_preset else None
        self._last_preset = p.key

        def replace(edit: QLineEdit, old_value: str, new_value: str) -> None:
            if not edit.text().strip() or (old is not None and edit.text().strip() == old_value):
                edit.setText(new_value)

        replace(self.name_edit, old.name if old else "", p.name)
        current = self.extensions.values()
        if not current or (old is not None and current == list(old.extensions)):
            self.extensions.set_values(p.extensions)
        found = self.detected.get(p.key)
        if found and (not self.exe_edit.text().strip() or (old and self.exe_edit.text() == self.detected.get(old.key))):
            self.exe_edit.setText(found)
        if p.key == "retroarch" or (old and old.key == "retroarch") or not self.args_edit.text().strip() \
                or (old is not None and self.args_edit.text().strip() == old.args):
            self.args_edit.setText(p.args)
        notes = [p.note] if p.note else []
        if p.kind == "browser":
            notes.append(emu.BROWSER_NOTE)
        if found:
            notes.append(f"Encontrado neste computador: {found}")
        self.note_label.setText("\n".join(notes))
        self.note_label.setVisible(bool(notes))
        self._fill_cores()
        self._update_preview()

    def _on_exe_changed(self) -> None:
        # Escolher um programa conhecido com "Outro programa" ajusta a predefinição.
        if self.preset().key == "custom":
            guessed = emu.guess_preset(self.exe_edit.text().strip())
            if guessed is not None and guessed.key != "custom":
                self.set_preset(guessed.key)
                return
        self._fill_cores()
        self._update_preview()

    def _fill_cores(self) -> None:
        is_ra = self.preset().key == "retroarch"
        self.core_label.setVisible(is_ra)
        self.core_combo.setVisible(is_ra)
        if not is_ra:
            return
        current = self._current_core()
        self.core_combo.blockSignals(True)
        self.core_combo.clear()
        exe = self.exe_edit.text().strip()
        cores = emu.retroarch_cores(exe) if exe else []
        if not cores:
            self.core_combo.addItem("Nenhum núcleo encontrado na pasta “cores” do RetroArch", None)
        else:
            self.core_combo.addItem("Escolha o núcleo…", None)
            for core in cores:
                self.core_combo.addItem(emu.core_label(core), str(core))
        if current:
            idx = self.core_combo.findData(current)
            if idx >= 0:
                self.core_combo.setCurrentIndex(idx)
        self.core_combo.blockSignals(False)

    def _current_core(self) -> str | None:
        """Núcleo escolhido, ou o que está nos argumentos atuais."""
        data = self.core_combo.currentData() if self.core_combo.count() else None
        if data:
            return data
        text = self.args_edit.text()
        marker = '-L "'
        if marker in text:
            start = text.index(marker) + len(marker)
            end = text.find('"', start)
            if end > start and "{core}" not in text[start:end]:
                return text[start:end]
        return None

    def _on_core_changed(self) -> None:
        core = self.core_combo.currentData()
        text = self.args_edit.text()
        if core:
            prefix = '-L "'
            if prefix in text:
                start = text.index(prefix) + len(prefix)
                end = text.find('"', start)
                if end >= start:
                    self.args_edit.setText(text[:start] + core + text[end:])
                    return
            self.args_edit.setText(f'-L "{core}" "{{rom}}"')

    # ---------------------------------------------------------------- prévia
    def _update_preview(self) -> None:
        try:
            text = emu.preview_command(self.exe_edit.text().strip(), self.args_edit.text().strip())
            self.preview_label.setText(text)
        except emu.EmulatorError as exc:
            self.preview_label.setText(f"— {exc}")

    # ------------------------------------------------------------- arquivos
    def browse_exe(self) -> None:
        start = self.exe_edit.text().strip() or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Escolher o programa do emulador ou player", start, EXE_FILTER)
        if path:
            self.exe_edit.setText(str(Path(path)))

    def browse_workdir(self) -> None:
        start = self.workdir_edit.text().strip() or str(Path(self.exe_edit.text().strip() or Path.home()).parent)
        path = QFileDialog.getExistingDirectory(self, "Escolher a pasta de trabalho", start)
        if path:
            self.workdir_edit.setText(str(Path(path)))

    # ------------------------------------------------------ carregar/salvar
    def _load(self, platform: Platform) -> None:
        key = platform.preset if platform.preset in emu.PRESETS_BY_KEY else "custom"
        self._last_preset = key
        self.preset_combo.blockSignals(True)
        self.preset_combo.setCurrentIndex(max(0, self.preset_combo.findData(key)))
        self.preset_combo.blockSignals(False)
        self.name_edit.setText(platform.name)
        self.exe_edit.blockSignals(True)
        self.exe_edit.setText(platform.executable or "")
        self.exe_edit.blockSignals(False)
        self.args_edit.setText(platform.args_template or '"{rom}"')
        self.workdir_edit.setText(platform.working_dir or "")
        self.extensions.set_values(emu.extensions_of(platform))
        p = emu.preset(key)
        notes = [p.note] if p.note else []
        if p.kind == "browser":
            notes.append(emu.BROWSER_NOTE)
        self.note_label.setText("\n".join(notes))
        self.note_label.setVisible(bool(notes))
        self._fill_cores()
        self._update_preview()

    def collect(self) -> Platform:
        p = self.preset()
        base = self.original
        return Platform(
            id=base.id if base else None,
            name=" ".join(self.name_edit.text().split()),
            kind=p.kind,
            executable=self.exe_edit.text().strip().strip('"') or None,
            args_template=self.args_edit.text().strip(),
            working_dir=self.workdir_edit.text().strip().strip('"') or None,
            extensions=emu.format_extensions(self.extensions.values()) or None,
            preset=p.key,
        )

    def try_save(self) -> bool:
        self.error_label.clear()
        if not self.extensions.validate():
            self.error_label.setText("Corrija os tipos de arquivo destacados.")
            return False
        try:
            self.saved = self.library.save_player(self.collect())
        except LibraryError as exc:
            self.error_label.setText(str(exc))
            return False
        self.accept()
        return True

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(780, 760)
