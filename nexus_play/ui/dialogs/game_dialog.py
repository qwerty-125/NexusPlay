"""Diálogo para adicionar ou editar um jogo."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget,
)

from nexus_play.core.library import KEEP, REMOVE, LibraryError, LibraryService
from nexus_play.core.models import LAUNCH_TYPES, MANUAL_LAUNCH_TYPES, Game
from nexus_play.core.process_watch import normalize_process_name
from nexus_play.core.text import format_release
from nexus_play.core.validation import normalize_release_date, parse_genres, validate_game
from nexus_play.data.assets import IMAGE_FILTER
from nexus_play.data.repositories.categories import CategoryError
from nexus_play.integrations.exe_info import read_version_info, suggest_developer, suggest_title
from nexus_play.ui import icons
from nexus_play.ui.dialogs import confirm
from nexus_play.ui.screen_fit import fit_to_screen, scroll_body
from nexus_play.ui.theme import current_palette, with_alpha
from nexus_play.ui.widgets.common import button, label
from nexus_play.ui.widgets.cover_art import paint_placeholder, rounded_clip

TARGET_PLACEHOLDERS = {
    "executable": "C:\\Jogos\\MeuJogo\\jogo.exe",
    "file": "C:\\Jogos\\Web\\index.html",
    "url": "https://exemplo.com/jogo",
    "protocol": "steam://rungameid/440",
    "emulator": "C:\\Jogos\\SNES\\Jogo (USA).sfc",
}
EXE_FILTER = "Programas (*.exe *.bat *.cmd *.lnk *.url);;Todos os arquivos (*.*)"


IMAGE_COLUMN_WIDTH = 200


def _shrinkable(combo: QComboBox) -> None:
    """A lista pode ficar mais estreita que o item mais longo (telas pequenas); ocupa a largura disponível."""
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(14)


class ImagePreview(QWidget):
    """Prévia de capa/fundo com imagem escolhida, atual ou gerada."""

    def __init__(self, ratio: float, width: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(width, int(width * ratio))
        self.pixmap: QPixmap | None = None
        self.title = ""

    def set_source(self, path: Path | None) -> None:
        self.pixmap = None
        if path and Path(path).is_file():
            reader = QImageReader(str(path))
            reader.setAutoTransform(True)
            image = reader.read()
            if not image.isNull():
                self.pixmap = QPixmap.fromImage(image)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        clip = rounded_clip(rect, 12)
        painter.setClipPath(clip)
        if self.pixmap is not None:
            scaled = self.pixmap.scaled(self.size() * self.devicePixelRatioF(),
                                        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                        Qt.TransformationMode.SmoothTransformation)
            scaled.setDevicePixelRatio(self.devicePixelRatioF())
            sx = (scaled.width() / scaled.devicePixelRatio() - self.width()) / 2
            sy = (scaled.height() / scaled.devicePixelRatio() - self.height()) / 2
            painter.drawPixmap(int(-sx), int(-sy), scaled)
        else:
            paint_placeholder(painter, rect, self.title or "Novo jogo", compact=self.height() < self.width())
        painter.setClipping(False)
        painter.setPen(with_alpha(p.border_strong, 1))
        painter.drawPath(clip)
        painter.end()


class GameDialog(QDialog):
    def __init__(self, library: LibraryService, game: Game | None = None, parent: QWidget | None = None,
                 initial_target: str | None = None) -> None:
        super().__init__(parent)
        self.library = library
        self.original = game
        self.saved_game: Game | None = None
        self._cover_change = KEEP
        self._background_change = KEEP
        self._field_errors: dict[str, QLabel] = {}
        self._inputs: dict[str, QWidget] = {}
        self._captions: dict[str, QLabel] = {}
        self._rows: dict[str, tuple[QFormLayout, QWidget]] = {}

        self.setWindowTitle("Editar jogo" if game else "Adicionar jogo")
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        body = QHBoxLayout()
        body.setContentsMargins(28, 24, 12, 12)
        body.setSpacing(24)
        root.addLayout(body, 1)
        images = QWidget()
        images.setLayout(self._build_images_column())
        images_scroll = scroll_body(images)
        images_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        images_scroll.setFixedWidth(IMAGE_COLUMN_WIDTH + 14)   # espaço para a barra de rolagem
        body.addWidget(images_scroll)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        form_host = QWidget()
        self.form_layout = QVBoxLayout(form_host)
        self.form_layout.setContentsMargins(0, 0, 16, 0)
        self.form_layout.setSpacing(10)
        self._build_form()
        scroll.setWidget(form_host)
        body.addWidget(scroll, 1)

        footer = QFrame(self)
        footer.setStyleSheet(f"border-top: 1px solid {current_palette().border};")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(28, 14, 28, 16)
        self.error_label = label("", None, footer, wrap=True)
        self.error_label.setStyleSheet(f"color: {current_palette().danger}; border: none;")
        fl.addWidget(self.error_label, 1)
        self.cancel_btn = button("Cancelar")
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = button("Salvar alterações" if game else "Adicionar à biblioteca", variant="primary",
                               icon="check")
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self.try_save)
        fl.addWidget(self.cancel_btn)
        fl.addWidget(self.save_btn)
        root.addWidget(footer)

        if game:
            self._load(game)
        else:
            self._set_launch_type("executable")
            if initial_target:
                self.target_edit.setText(initial_target)
                self._suggest_from_target(initial_target)
        self._refresh_previews()
        # Limitada à tela: em notebooks os campos rolam e Salvar/Cancelar continuam à vista.
        fit_to_screen(self, 940, 720, 640, 420)

    # -------------------------------------------------------------- montagem
    def _build_images_column(self) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setSpacing(8)
        col.addWidget(label("Capa", "section-title"))
        self.cover_preview = ImagePreview(1.5, IMAGE_COLUMN_WIDTH)
        col.addWidget(self.cover_preview)
        row = QHBoxLayout()
        self.cover_btn = button("Escolher…", icon="folder")
        self.cover_btn.clicked.connect(lambda: self._choose_image("cover"))
        self.cover_remove_btn = button("", variant="ghost", icon="trash", tooltip="Remover capa")
        self.cover_remove_btn.clicked.connect(lambda: self._remove_image("cover"))
        row.addWidget(self.cover_btn, 1)
        row.addWidget(self.cover_remove_btn)
        col.addLayout(row)
        col.addWidget(label("Proporção ideal 2:3 (ex.: 600 × 900).", "faint", wrap=True))
        col.addSpacing(12)
        col.addWidget(label("Imagem de fundo", "section-title"))
        self.background_preview = ImagePreview(9 / 16, IMAGE_COLUMN_WIDTH)
        col.addWidget(self.background_preview)
        row2 = QHBoxLayout()
        self.background_btn = button("Escolher…", icon="folder")
        self.background_btn.clicked.connect(lambda: self._choose_image("background"))
        self.background_remove_btn = button("", variant="ghost", icon="trash", tooltip="Remover imagem de fundo")
        self.background_remove_btn.clicked.connect(lambda: self._remove_image("background"))
        row2.addWidget(self.background_btn, 1)
        row2.addWidget(self.background_remove_btn)
        col.addLayout(row2)
        col.addStretch(1)
        return col

    def _section(self, title: str) -> QFormLayout:
        if self.form_layout.count():
            self.form_layout.addSpacing(10)
        self.form_layout.addWidget(label(title, "section-title"))
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(6)
        self.form_layout.addLayout(form)
        return form

    def _field(self, form: QFormLayout, key: str, caption: str, widget: QWidget,
               trailing: QWidget | None = None, hint: str = "") -> QWidget:
        holder = QWidget()
        v = QVBoxLayout(holder)
        v.setContentsMargins(0, 0, 0, 4)
        v.setSpacing(4)
        if trailing is not None:
            h = QHBoxLayout()
            h.setSpacing(8)
            h.addWidget(widget, 1)
            h.addWidget(trailing)
            v.addLayout(h)
        else:
            v.addWidget(widget)
        if hint:
            v.addWidget(label(hint, "faint", wrap=True))
        err = label("", None, wrap=True)
        err.setStyleSheet(f"color: {current_palette().danger}; font-size: 9pt;")
        err.hide()
        v.addWidget(err)
        self._field_errors[key] = err
        self._inputs[key] = widget
        cap = QLabel(caption)
        cap.setMinimumWidth(130)
        cap.setContentsMargins(0, 8, 0, 0)
        self._captions[key] = cap
        self._rows[key] = (form, holder)
        form.addRow(cap, holder)
        return widget

    def _set_row_visible(self, key: str, visible: bool) -> None:
        form, holder = self._rows[key]
        form.setRowVisible(holder, visible)

    def _build_form(self) -> None:
        launch = self._section("Como iniciar")
        self.type_combo = QComboBox()
        _shrinkable(self.type_combo)
        for key in MANUAL_LAUNCH_TYPES:
            self.type_combo.addItem(LAUNCH_TYPES[key], key)
        self.type_combo.currentIndexChanged.connect(lambda _: self._on_type_changed())
        self._field(launch, "launch_type", "Tipo", self.type_combo)
        self.target_edit = QLineEdit()
        self.target_edit.editingFinished.connect(lambda: self._suggest_from_target(self.target_edit.text()))
        self.browse_btn = button("Procurar…", icon="folder")
        self.browse_btn.clicked.connect(self._browse_target)
        self._field(launch, "launch_target", "Arquivo", self.target_edit, self.browse_btn)
        self.emulator_combo = QComboBox()
        _shrinkable(self.emulator_combo)
        self._fill_emulators()
        self._field(
            launch, "emulator", "Emulador ou player", self.emulator_combo,
            hint="Emuladores e players são configurados em Plataformas → Emuladores e players.",
        )
        self.args_edit = QLineEdit()
        self.args_edit.setPlaceholderText("Opcional. Ex.: -windowed -nosplash")
        self._field(launch, "launch_args", "Argumentos", self.args_edit)
        self.workdir_edit = QLineEdit()
        self.workdir_edit.setPlaceholderText("Opcional. Padrão: a pasta do programa")
        self.workdir_btn = button("Procurar…", icon="folder")
        self.workdir_btn.clicked.connect(self._browse_workdir)
        self._field(launch, "working_dir", "Pasta de trabalho", self.workdir_edit, self.workdir_btn)
        self.installdir_edit = QLineEdit()
        self.installdir_edit.setPlaceholderText(r"Opcional. Ex.: C:\Jogos\MeuJogo")
        self.installdir_btn = button("Procurar…", icon="folder")
        self.installdir_btn.clicked.connect(self._browse_installdir)
        self._field(
            launch, "install_dir", "Pasta do jogo", self.installdir_edit, self.installdir_btn,
            hint="Com a pasta informada, o tempo de jogo é medido enquanto algum programa dela estiver aberto.",
        )
        self.monitor_edit = QLineEdit()
        self.monitor_edit.setPlaceholderText("Opcional. Ex.: Jogo.exe")
        self.monitor_edit.setMaximumWidth(320)
        self._field(
            launch, "monitor_process", "Processo do jogo", self.monitor_edit,
            hint="Para medir o tempo de jogos abertos por uma loja ou por um iniciador que fecha logo "
                 "depois, informe o nome do programa do jogo. Ele é procurado entre os processos abertos.",
        )
        self.admin_check = QCheckBox("Executar como administrador")
        self.admin_check.setToolTip("O Windows pedirá confirmação (Controle de Conta de Usuário) a cada início.")
        self._field(launch, "run_as_admin", "", self.admin_check)

        info = self._section("Informações")
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("Nome do jogo")
        self.title_edit.textChanged.connect(self._on_title_changed)
        self._field(info, "title", "Nome *", self.title_edit)
        self.platform_combo = QComboBox()
        _shrinkable(self.platform_combo)
        self.platform_combo.setEditable(True)
        self.platform_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.platform_combo.addItem("")
        for platform in self.library.list_platforms():
            self.platform_combo.addItem(platform.name)
        self.platform_combo.lineEdit().setPlaceholderText("Escolha ou digite uma nova")
        self._field(info, "platform", "Plataforma", self.platform_combo)
        self.developer_edit = QLineEdit()
        self._field(info, "developer", "Desenvolvedora", self.developer_edit)
        self.publisher_edit = QLineEdit()
        self._field(info, "publisher", "Publicadora", self.publisher_edit)
        self.genres_edit = QLineEdit()
        self.genres_edit.setPlaceholderText("Separe por vírgulas. Ex.: Ação, Aventura")
        existing = self.library.list_genres()
        hint = ("Gêneros já usados: " + ", ".join(existing[:12])) if existing else ""
        self._field(info, "genres", "Gêneros", self.genres_edit, hint=hint)
        self.release_edit = QLineEdit()
        self.release_edit.setPlaceholderText("AAAA, MM/AAAA ou DD/MM/AAAA")
        self.release_edit.setMaximumWidth(280)
        self._field(info, "release_date", "Lançamento", self.release_edit)
        self.description_edit = QPlainTextEdit()
        self.description_edit.setFixedHeight(96)
        self._field(info, "description", "Descrição", self.description_edit)

        org = self._section("Organização")
        flags = QWidget()
        fl = QHBoxLayout(flags)
        fl.setContentsMargins(0, 6, 0, 0)
        fl.setSpacing(24)
        self.favorite_check = QCheckBox("Favorito")
        self.hidden_check = QCheckBox("Oculto na biblioteca")
        fl.addWidget(self.favorite_check)
        fl.addWidget(self.hidden_check)
        fl.addStretch(1)
        org.addRow(QLabel(""), flags)

        cats_host = QWidget()
        cv = QVBoxLayout(cats_host)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(6)
        self.categories_list = QListWidget()
        self.categories_list.setObjectName("CheckList")
        self.categories_list.setFixedHeight(120)
        self._fill_categories([])
        cv.addWidget(self.categories_list)
        new_row = QHBoxLayout()
        self.new_category_edit = QLineEdit()
        self.new_category_edit.setPlaceholderText("Nova categoria")
        self.new_category_edit.returnPressed.connect(self._create_category)
        self.new_category_btn = button("Criar", icon="plus")
        self.new_category_btn.clicked.connect(self._create_category)
        new_row.addWidget(self.new_category_edit, 1)
        new_row.addWidget(self.new_category_btn)
        cv.addLayout(new_row)
        cap = QLabel("Categorias")
        cap.setContentsMargins(0, 8, 0, 0)
        org.addRow(cap, cats_host)

        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setFixedHeight(70)
        self.notes_edit.setPlaceholderText("Anotações pessoais (opcional)")
        self._field(org, "notes", "Notas", self.notes_edit)
        self.form_layout.addStretch(1)

    def _fill_emulators(self, selected_id: int | None = None) -> None:
        self.emulator_combo.clear()
        players = self.library.list_players()
        if not players:
            self.emulator_combo.addItem("Nenhum configurado ainda", None)
        else:
            self.emulator_combo.addItem("Escolha…", None)
            for platform in players:
                self.emulator_combo.addItem(platform.name, platform.id)
        if selected_id is not None:
            idx = self.emulator_combo.findData(selected_id)
            if idx >= 0:
                self.emulator_combo.setCurrentIndex(idx)

    def _suggest_emulator(self, path: Path) -> None:
        """Escolhe o emulador que aceita a extensão do arquivo, se ainda não houver escolha."""
        from nexus_play.core.emulators import players_for_file

        if self.emulator_combo.currentData() is not None:
            return
        owners = players_for_file(self.library.list_players(), path)
        if owners:
            self.emulator_combo.setCurrentIndex(self.emulator_combo.findData(owners[0].id))

    def selected_emulator(self):
        pid = self.emulator_combo.currentData()
        return self.library.platforms.get(pid) if pid is not None else None

    def _fill_categories(self, checked_ids: list[int]) -> None:
        self.categories_list.clear()
        categories = self.library.list_categories()
        for cat in categories:
            item = QListWidgetItem(cat.name)
            item.setData(Qt.ItemDataRole.UserRole, cat.id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if cat.id in checked_ids else Qt.CheckState.Unchecked)
            if cat.color:
                item.setIcon(icons.icon("tag", cat.color, 14))
            self.categories_list.addItem(item)
        if not categories:
            item = QListWidgetItem("Nenhuma categoria criada ainda.")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.categories_list.addItem(item)

    # ---------------------------------------------------------- comportamento
    def _set_launch_type(self, key: str) -> None:
        idx = self.type_combo.findData(key)
        self.type_combo.setCurrentIndex(max(0, idx))
        self._on_type_changed()

    def launch_type(self) -> str:
        return self.type_combo.currentData()

    def _on_type_changed(self) -> None:
        kind = self.launch_type()
        is_file = kind in ("executable", "file", "emulator")
        self.browse_btn.setVisible(is_file)
        self.target_edit.setPlaceholderText(TARGET_PLACEHOLDERS.get(kind, ""))
        self._captions["launch_target"].setText(
            {"url": "Endereço", "protocol": "Link", "emulator": "Arquivo do jogo"}.get(kind, "Arquivo"))
        # Em jogos de emulador, a plataforma é o próprio emulador.
        self._set_row_visible("emulator", kind == "emulator")
        self._set_row_visible("platform", kind != "emulator")
        # Argumentos e pasta de trabalho só fazem sentido para programas.
        for key in ("launch_args", "working_dir", "run_as_admin"):
            self._set_row_visible(key, kind == "executable")
        self._set_row_visible("install_dir", kind in ("url", "protocol"))
        if not self.platform_combo.currentText().strip() or self.platform_combo.currentText() in ("Windows", "Navegador"):
            default = {"executable": "Windows", "url": "Navegador"}.get(kind, "")
            self.platform_combo.setCurrentText(default)

    def _on_title_changed(self, text: str) -> None:
        self.cover_preview.title = text
        self.background_preview.title = text
        self.cover_preview.update()
        self.background_preview.update()

    def _browse_target(self) -> None:
        start = self.target_edit.text().strip() or str(Path.home())
        if self.launch_type() == "executable":
            path, _ = QFileDialog.getOpenFileName(self, "Escolher programa do jogo", start, EXE_FILTER)
        elif self.launch_type() == "emulator":
            platform = self.selected_emulator()
            exts = (platform.extensions or "").split() if platform else []
            flt = (f"Jogos de {platform.name} (" + " ".join("*" + e for e in exts) + ");;") if exts else ""
            path, _ = QFileDialog.getOpenFileName(self, "Escolher arquivo do jogo", start,
                                                  flt + "Todos os arquivos (*.*)")
        else:
            path, _ = QFileDialog.getOpenFileName(
                self, "Escolher arquivo do jogo", start,
                "Jogos web e outros (*.html *.htm *.swf *.dcr *.unity3d *.zip *.*)",
            )
        if path:
            path = str(Path(path))
            self.target_edit.setText(path)
            self._suggest_from_target(path)

    def _browse_installdir(self) -> None:
        start = self.installdir_edit.text().strip() or str(Path.home())
        path = QFileDialog.getExistingDirectory(self, "Escolher pasta do jogo", start)
        if path:
            self.installdir_edit.setText(str(Path(path)))

    def _browse_workdir(self) -> None:
        start = self.workdir_edit.text().strip() or str(Path(self.target_edit.text().strip() or Path.home()).parent)
        path = QFileDialog.getExistingDirectory(self, "Escolher pasta de trabalho", start)
        if path:
            self.workdir_edit.setText(str(Path(path)))

    def _suggest_from_target(self, target: str) -> None:
        """Preenche nome/desenvolvedora a partir do arquivo, só se vazios."""
        target = target.strip()
        if not target or self.launch_type() not in ("executable", "file", "emulator"):
            return
        path = Path(target)
        if not path.is_file():
            return
        if self.launch_type() == "emulator":
            from nexus_play.core.scanner import clean_title

            self._suggest_emulator(path)
            if not self.title_edit.text().strip():
                self.title_edit.setText(clean_title(path.stem))
            return
        info = read_version_info(path) if path.suffix.lower() == ".exe" else {}
        if not self.title_edit.text().strip():
            self.title_edit.setText(suggest_title(path, info))
        if not self.developer_edit.text().strip():
            self.developer_edit.setText(suggest_developer(info))

    def _choose_image(self, kind: str) -> None:
        caption = "Escolher capa" if kind == "cover" else "Escolher imagem de fundo"
        path, _ = QFileDialog.getOpenFileName(self, caption, str(Path.home() / "Pictures"), IMAGE_FILTER)
        if path:
            self.set_image(kind, Path(path))

    def set_image(self, kind: str, path: Path) -> None:
        reader = QImageReader(str(path))
        if not reader.canRead():
            confirm.error(self, "Não foi possível ler esta imagem.", str(path))
            return
        if kind == "cover":
            self._cover_change = path
        else:
            self._background_change = path
        self._refresh_previews()

    def _remove_image(self, kind: str) -> None:
        if kind == "cover":
            self._cover_change = REMOVE
        else:
            self._background_change = REMOVE
        self._refresh_previews()

    def _current_image(self, change, stored: str | None) -> Path | None:
        if change is KEEP:
            return self.library.assets.absolute(stored)
        if change == REMOVE or change is None:
            return None
        return Path(change)

    def _refresh_previews(self) -> None:
        orig = self.original
        cover = self._current_image(self._cover_change, orig.cover_path if orig else None)
        background = self._current_image(self._background_change, orig.background_path if orig else None)
        self.cover_preview.set_source(cover)
        self.background_preview.set_source(background)
        self.cover_remove_btn.setEnabled(cover is not None)
        self.background_remove_btn.setEnabled(background is not None)

    def _create_category(self) -> None:
        name = self.new_category_edit.text()
        try:
            category = self.library.add_category(name)
        except CategoryError as exc:
            self.error_label.setText(str(exc))
            return
        checked = self.checked_category_ids() + [category.id]
        self._fill_categories(checked)
        self.new_category_edit.clear()
        self.error_label.clear()

    def checked_category_ids(self) -> list[int]:
        ids = []
        for i in range(self.categories_list.count()):
            item = self.categories_list.item(i)
            cid = item.data(Qt.ItemDataRole.UserRole)
            if cid is not None and item.checkState() == Qt.CheckState.Checked:
                ids.append(int(cid))
        return ids

    # ------------------------------------------------------- carregar/salvar
    def _load(self, game: Game) -> None:
        if game.launch_type not in MANUAL_LAUNCH_TYPES:
            self.type_combo.addItem(LAUNCH_TYPES.get(game.launch_type, game.launch_type), game.launch_type)
        self._set_launch_type(game.launch_type)
        self.target_edit.setText(game.launch_target)
        self.args_edit.setText(game.launch_args or "")
        self.workdir_edit.setText(game.working_dir or "")
        self.monitor_edit.setText(game.monitor_process or "")
        self.installdir_edit.setText(game.install_dir or "")
        self.admin_check.setChecked(game.run_as_admin)
        self.title_edit.setText(game.title)
        self.platform_combo.setCurrentText(game.platform_name or "")
        if game.launch_type == "emulator":
            self._fill_emulators(game.platform_id)
        self.developer_edit.setText(game.developer or "")
        self.publisher_edit.setText(game.publisher or "")
        self.genres_edit.setText(", ".join(game.genres))
        self.release_edit.setText(format_release(game.release_date))
        self.description_edit.setPlainText(game.description or "")
        self.notes_edit.setPlainText(game.notes or "")
        self.favorite_check.setChecked(game.is_favorite)
        self.hidden_check.setChecked(game.is_hidden)
        self._fill_categories(game.category_ids)
        self._lock_minecraft_fields(game)

    def _lock_minecraft_fields(self, game: Game) -> None:
        """Instalações e instâncias do Minecraft são abertas pela própria
        plataforma: o modo de abrir não é editável (nome, capa, categorias etc. são)."""
        from nexus_play.integrations import minecraft as mc

        if game.source not in mc.SOURCES:
            return
        tip = (f"Definido pela integração com {mc.SOURCE_LABELS[game.source]}. "
               "Use Atualizar na página Minecraft para sincronizar.")
        self.type_combo.setEnabled(False)
        self.type_combo.setToolTip(tip)
        for edit in (self.target_edit, self.installdir_edit, self.monitor_edit):
            edit.setReadOnly(True)
            edit.setToolTip(tip)
        self.browse_btn.setEnabled(False)

    def collect(self) -> Game:
        base = self.original
        game = Game(
            id=base.id if base else None,
            title=self.title_edit.text().strip(),
            launch_type=self.launch_type(),
            launch_target=self.target_edit.text().strip().strip('"'),
        )
        if base is not None:
            # Preserva o que este diálogo não edita (tempo de jogo, origem...).
            for attr in ("cover_path", "background_path", "icon_path", "source", "external_id",
                         "playtime_seconds", "play_count", "last_played_at", "added_at", "rating",
                         "platform_id", "path_checked_at"):
                setattr(game, attr, getattr(base, attr))
        from nexus_play.integrations import minecraft as mc

        if base is not None and base.source in mc.SOURCES:
            # Modo de abrir definido pela integração do Minecraft: mantido como está.
            for attr in ("launch_type", "launch_target", "install_dir", "monitor_process"):
                setattr(game, attr, getattr(base, attr))
        is_exe = game.launch_type == "executable"
        game.launch_args = (self.args_edit.text().strip() or None) if is_exe else None
        game.working_dir = (self.workdir_edit.text().strip() or None) if is_exe else None
        game.run_as_admin = is_exe and self.admin_check.isChecked()
        if base is None or base.source not in mc.SOURCES:
            game.install_dir = (self.installdir_edit.text().strip().strip('"') or None)                 if game.launch_type in ("url", "protocol") else (base.install_dir if base else None)
            monitor = self.monitor_edit.text().strip().strip('"')
            # Um nome simples ganha ".exe" se faltar; caminhos ficam como estão
            # para a validação apontar o erro.
            is_plain_name = not any(ch in monitor for ch in r"\/:")
            game.monitor_process = (normalize_process_name(monitor) if is_plain_name else monitor) or None
        game.developer = self.developer_edit.text().strip() or None
        game.publisher = self.publisher_edit.text().strip() or None
        game.genres = parse_genres(self.genres_edit.text())
        game.release_date = self.release_edit.text().strip() or None
        game.description = self.description_edit.toPlainText().strip() or None
        game.notes = self.notes_edit.toPlainText().strip() or None
        game.is_favorite = self.favorite_check.isChecked()
        game.is_hidden = self.hidden_check.isChecked()
        game.category_ids = self.checked_category_ids()
        return game

    def _show_field_error(self, key: str, message: str | None) -> None:
        err = self._field_errors.get(key)
        widget = self._inputs.get(key)
        if err is not None:
            err.setText(message or "")
            err.setVisible(bool(message))
        if isinstance(widget, QLineEdit):
            widget.setProperty("invalid", bool(message))
            widget.style().unpolish(widget)
            widget.style().polish(widget)

    def try_save(self) -> bool:
        for key in self._field_errors:
            self._show_field_error(key, None)
        self.error_label.clear()
        game = self.collect()
        result = validate_game(game, check_files=True)
        emulator = self.selected_emulator() if game.launch_type == "emulator" else None
        if game.launch_type == "emulator" and emulator is None:
            result.errors["emulator"] = (
                "Escolha o emulador ou player." if self.emulator_combo.count() > 1 else
                "Configure um emulador ou player em Plataformas → Emuladores e players antes.")
        if not result.ok:
            for key, message in result.errors.items():
                self._show_field_error(key, message)
            first = next(iter(result.errors))
            widget = self._inputs.get(first)
            if widget is not None:
                widget.setFocus()
            self.error_label.setText("Corrija os campos destacados.")
            return False
        game.release_date = normalize_release_date(game.release_date)

        if "launch_target" in result.warnings and not confirm.ask(
            self, "O arquivo de inicialização não foi encontrado.",
            f"{game.launch_target}\n\nEle pode estar num disco desconectado. O jogo será salvo "
            "e marcado com “Caminho inválido”. Deseja continuar?",
            confirm_text="Salvar mesmo assim",
        ):
            return False
        duplicates = self.library.duplicates_of(game)
        if duplicates and not confirm.ask(
            self, "Já existe um jogo com este mesmo arquivo ou endereço.",
            "Na biblioteca: " + ", ".join(d.title for d in duplicates[:3]) + "\n\nAdicionar mesmo assim?",
            confirm_text="Salvar mesmo assim",
        ):
            return False

        try:
            self.saved_game = self.library.save_game(
                game,
                platform_name=emulator.name if emulator is not None else self.platform_combo.currentText(),
                cover=self._cover_change,
                background=self._background_change,
            )
        except (LibraryError, ValueError) as exc:
            self.error_label.setText(str(exc))
            return False
        except Exception as exc:  # noqa: BLE001 - mostra e registra; não perde o formulário
            import logging

            logging.getLogger("nexus.ui").exception("Falha ao salvar jogo")
            self.error_label.setText(f"Não foi possível salvar: {exc}")
            return False
        self.accept()
        return True

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(940, 720)
