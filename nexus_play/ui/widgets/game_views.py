"""Modelo de jogos e as duas visualizações: grade de capas e lista."""

from __future__ import annotations

from PySide6.QtCore import (
    QAbstractTableModel, QModelIndex, QPersistentModelIndex, QRectF, QSize, Qt, Signal,
)
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QHeaderView, QListView, QStyle, QStyledItemDelegate,
    QStyleOptionViewItem, QTableView, QToolTip, QWidget,
)

from nexus_play.core.models import INSTALL_STATUS_LABELS, Game
from nexus_play.core.text import format_duration, format_relative
from nexus_play.ui import icons
from nexus_play.ui.theme import current_palette, ui_font, with_alpha
from nexus_play.ui.widgets.cover_art import paint_placeholder, rounded_clip
from nexus_play.ui.widgets.cover_cache import CoverCache

GAME_ROLE = Qt.ItemDataRole.UserRole + 1
GAME_ID_ROLE = Qt.ItemDataRole.UserRole + 2
RUNNING_ROLE = Qt.ItemDataRole.UserRole + 3

# Contorno dos jogos fixados: cor escolhida em Configurações → Aparência.
DEFAULT_PIN_COLOR = "#FACC15"
_pin_color = QColor(DEFAULT_PIN_COLOR)


def pin_color() -> QColor:
    return QColor(_pin_color)


def set_pin_color(color: str | None) -> None:
    """Troca a cor do contorno dos fixados e redesenha as grades abertas."""
    global _pin_color
    new = QColor(color or DEFAULT_PIN_COLOR)
    _pin_color = new if new.isValid() else QColor(DEFAULT_PIN_COLOR)
    app = QApplication.instance()
    if app is None:
        return
    for widget in app.allWidgets():
        if isinstance(widget, QAbstractItemView) and isinstance(widget.model(), GameTableModel):
            widget.model().refresh_all()
            widget.viewport().update()


COVER_PX = (240, 360)   # resolução fixa das miniaturas de capa (2:3)
ICON_PX = (96, 96)
THUMB_PX = (64, 64)


class GameTableModel(QAbstractTableModel):
    COLUMNS = ("Nome", "Plataforma", "Desenvolvedora", "Gêneros", "Tempo de jogo", "Última vez", "Situação")

    def __init__(self, covers: CoverCache, parent=None) -> None:
        super().__init__(parent)
        self.covers = covers
        self._games: list[Game] = []
        self._rows_by_rel: dict[str, list[int]] = {}
        self._running: set[int] = set()
        covers.loaded.connect(self._on_cover_loaded)

    def set_running(self, game_ids) -> None:
        """Jogos em execução (selo "Jogando" e situação "Em execução")."""
        running = set(game_ids)
        if running == self._running:
            return
        self._running = running
        if self._games:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._games) - 1, len(self.COLUMNS) - 1))

    def refresh_all(self) -> None:
        if self._games:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._games) - 1, len(self.COLUMNS) - 1))

    # ----------------------------------------------------------------- dados
    def set_games(self, games: list[Game]) -> None:
        self.beginResetModel()
        self._games = list(games)
        self._rows_by_rel = {}
        for row, game in enumerate(self._games):
            for rel in (game.cover_path, game.icon_path):
                if rel:
                    self._rows_by_rel.setdefault(rel, []).append(row)
        self.endResetModel()

    def games(self) -> list[Game]:
        return list(self._games)

    def game_at(self, row: int) -> Game | None:
        return self._games[row] if 0 <= row < len(self._games) else None

    def row_of(self, game_id: int) -> int:
        for row, game in enumerate(self._games):
            if game.id == game_id:
                return row
        return -1

    def _on_cover_loaded(self, rel: str) -> None:
        for row in self._rows_by_rel.get(rel, []):
            self.dataChanged.emit(self.index(row, 0), self.index(row, 0))

    # ------------------------------------------------------------ Qt model
    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._games)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.COLUMNS[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        game = self._games[index.row()]
        col = index.column()
        if role == GAME_ROLE:
            return game
        if role == GAME_ID_ROLE:
            return game.id
        if role == RUNNING_ROLE:
            return game.id in self._running
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 6 and game.id in self._running:
                return "Em execução"
            return self._display(game, col)
        if role == Qt.ItemDataRole.ToolTipRole and col == 0:
            return game.title
        if role == Qt.ItemDataRole.DecorationRole and col == 0:
            return self._thumb(game)
        if role == Qt.ItemDataRole.ForegroundRole:
            p = current_palette()
            if col == 6 and game.id in self._running:
                return QColor(p.success)
            if col == 6 and game.install_status == "missing":
                return QColor(p.danger)
            if col > 0:
                return QColor(p.text_muted)
        return None

    @staticmethod
    def _display(game: Game, col: int) -> str:
        if col == 0:
            return ("★  " if game.is_favorite else "") + game.title
        if col == 1:
            return game.platform_name or "—"
        if col == 2:
            return game.developer or "—"
        if col == 3:
            return ", ".join(game.genres) or "—"
        if col == 4:
            return format_duration(game.playtime_seconds)
        if col == 5:
            return format_relative(game.last_played_at) if game.last_played_at else "—"
        return INSTALL_STATUS_LABELS.get(game.install_status, game.install_status)

    def _thumb(self, game: Game) -> QIcon:
        # QIcon (e não QPixmap) para a lista redimensionar ao iconSize.
        rel = game.icon_path or game.cover_path
        pm = self.covers.get(rel, *THUMB_PX) if rel else None
        if pm is not None and not pm.isNull():
            return QIcon(self._pin_frame(pm) if game.is_pinned else pm)
        placeholder = QPixmap(*THUMB_PX)
        placeholder.fill(Qt.GlobalColor.transparent)
        painter = QPainter(placeholder)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipPath(rounded_clip(QRectF(placeholder.rect()), 10))
        paint_placeholder(painter, QRectF(placeholder.rect()), game.title, compact=True)
        painter.end()
        return QIcon(self._pin_frame(placeholder) if game.is_pinned else placeholder)

    @staticmethod
    def _pin_frame(pm: QPixmap) -> QPixmap:
        """Miniatura da lista com o contorno dos fixados."""
        framed = QPixmap(*THUMB_PX)
        framed.fill(Qt.GlobalColor.transparent)
        painter = QPainter(framed)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = QRectF(framed.rect())
        painter.save()
        painter.setClipPath(rounded_clip(rect, 10))
        painter.drawPixmap(rect, pm, QRectF(pm.rect()))
        painter.restore()
        painter.setPen(QPen(pin_color(), 5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(rounded_clip(rect.adjusted(2.5, 2.5, -2.5, -2.5), 8))
        painter.end()
        return framed


class GameCardDelegate(QStyledItemDelegate):
    """Cartão com capa 2:3, título e plataforma."""

    TEXT_AREA = 54
    RADIUS = 12

    def __init__(self, covers: CoverCache, parent=None) -> None:
        super().__init__(parent)
        self.covers = covers
        self.card_width = 176
        # Opcionais (página Minecraft): texto abaixo do título no lugar da
        # plataforma e rótulos próprios para a situação do jogo.
        self.subtitle_fn = None
        self.status_texts: dict[str, str] = {}

    PIN_SIZE = 26

    def card_size(self) -> QSize:
        return QSize(self.card_width, int(self.card_width * 1.5) + self.TEXT_AREA)

    def cover_rect(self, item_rect, lifted: bool = False) -> QRectF:
        size = self.card_size()
        x = item_rect.x() + (item_rect.width() - size.width()) / 2
        y = item_rect.y() + (item_rect.height() - size.height()) / 2
        cover = QRectF(x, y, size.width(), size.width() * 1.5)
        if lifted:
            cover.translate(0, -3)
        return cover

    def pin_rect(self, item_rect, lifted: bool = True) -> QRectF:
        """Área do botão de fixar (canto superior esquerdo da capa)."""
        cover = self.cover_rect(item_rect, lifted)
        return QRectF(cover.left() + 8, cover.top() + 8, self.PIN_SIZE, self.PIN_SIZE)

    def helpEvent(self, event, view, option, index) -> bool:  # noqa: N802
        game: Game = index.data(GAME_ROLE)
        if game is not None and self.pin_rect(option.rect).adjusted(-3, -3, 3, 3).contains(event.pos()):
            QToolTip.showText(event.globalPos(), "Desafixar" if game.is_pinned else "Fixar no topo", view)
            return True
        return super().helpEvent(event, view, option, index)

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return self.card_size()

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        game: Game = index.data(GAME_ROLE)
        if game is None:
            return
        p = current_palette()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        size = self.card_size()
        x = option.rect.x() + (option.rect.width() - size.width()) / 2
        y = option.rect.y() + (option.rect.height() - size.height()) / 2
        cover = QRectF(x, y, size.width(), size.width() * 1.5)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        # Item atual de uma grade com foco (teclado/controle) aparece como selecionado.
        selected = bool(option.state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_HasFocus))
        if hovered or selected:
            cover.translate(0, -3)  # leve elevação

        clip = rounded_clip(cover, self.RADIUS)
        painter.save()
        painter.setClipPath(clip)
        pm = self.covers.get(game.cover_path, *COVER_PX) if game.cover_path else None
        if pm is not None and not pm.isNull():
            painter.drawPixmap(cover, pm, QRectF(pm.rect()))
        else:
            icon = self.covers.get(game.icon_path, *ICON_PX) if game.icon_path else None
            paint_placeholder(painter, cover, game.title, icon)
        if hovered:
            painter.fillRect(cover, QColor(255, 255, 255, 14))
        painter.restore()

        # Borda: sutil, destaque no foco/seleção; fixados com contorno na cor escolhida
        # (e a seleção logo por dentro, para os dois estados ficarem visíveis).
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if game.is_pinned:
            painter.setPen(QPen(pin_color(), 2.5))
            painter.drawPath(clip)
            if selected or hovered:
                inner = rounded_clip(cover.adjusted(3.5, 3.5, -3.5, -3.5), self.RADIUS - 3)
                painter.setPen(QPen(QColor(p.accent) if selected else with_alpha(p.accent, 0.55),
                                    2 if selected else 1.5))
                painter.drawPath(inner)
        else:
            if selected:
                painter.setPen(QPen(QColor(p.accent), 2))
            elif hovered:
                painter.setPen(QPen(with_alpha(p.accent, 0.55), 1.5))
            else:
                painter.setPen(QPen(with_alpha("#FFFFFF", 0.06), 1))
            painter.drawPath(clip)

        # Botão de fixar: sempre visível nos fixados; nos demais, ao passar o mouse ou selecionar.
        pin_shown = game.is_pinned or hovered or selected
        if pin_shown:
            pin = QRectF(cover.left() + 8, cover.top() + 8, self.PIN_SIZE, self.PIN_SIZE)
            painter.setPen(Qt.PenStyle.NoPen)
            if game.is_pinned:
                painter.setBrush(pin_color())
                glyph = icons.pixmap("pin", "#15161C", 15, stroke=2.4)
            else:
                painter.setBrush(QColor(10, 11, 16, 190))
                glyph = icons.pixmap("pin", "#FFFFFF", 15, stroke=2.2)
            painter.drawEllipse(pin)
            painter.drawPixmap(int(pin.center().x() - 7.5), int(pin.center().y() - 7.5), glyph)

        # Selos
        if game.is_favorite:
            badge = QRectF(cover.right() - 34, cover.top() + 8, 26, 26)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(10, 11, 16, 190))
            painter.drawEllipse(badge)
            star = icons.pixmap("star", p.warning, 14, stroke=2.2)
            painter.drawPixmap(int(badge.center().x() - 7), int(badge.center().y() - 7), star)
        if index.data(RUNNING_ROLE):
            font = ui_font(7.5, QFont.Weight.DemiBold)
            painter.setFont(font)
            text = "Jogando"
            w = painter.fontMetrics().horizontalAdvance(text) + 26
            pill = QRectF(cover.left() + 8 + (self.PIN_SIZE + 6 if pin_shown else 0), cover.top() + 10, w, 22)
            path = QPainterPath()
            path.addRoundedRect(pill, 11, 11)
            painter.fillPath(path, QColor(10, 11, 16, 215))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(p.success))
            painter.drawEllipse(QRectF(pill.left() + 9, pill.center().y() - 3.5, 7, 7))
            painter.setPen(QColor(p.success))
            painter.drawText(pill.adjusted(16, 0, 0, 0), Qt.AlignmentFlag.AlignCenter, text)
        elif game.install_status in ("missing", "not_installed"):
            font = ui_font(7.5, QFont.Weight.DemiBold)
            painter.setFont(font)
            missing = game.install_status == "missing"
            text = self.status_texts.get(game.install_status) or (
                "Caminho inválido" if missing else "Não instalado")
            w = painter.fontMetrics().horizontalAdvance(text) + 16
            pill = QRectF(cover.left() + 8, cover.bottom() - 30, w, 22)
            path = QPainterPath()
            path.addRoundedRect(pill, 11, 11)
            painter.fillPath(path, with_alpha(p.danger, 0.9) if missing else QColor(10, 11, 16, 215))
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)

        # Textos
        text_top = y + size.width() * 1.5 + 9
        painter.setPen(QColor(p.text))
        title_font = ui_font(10, QFont.Weight.DemiBold)
        painter.setFont(title_font)
        title = painter.fontMetrics().elidedText(game.title, Qt.TextElideMode.ElideRight, size.width() - 4)
        painter.drawText(QRectF(x + 2, text_top, size.width() - 4, 20),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
        painter.setFont(ui_font(8.5))
        painter.setPen(QColor(p.text_muted))
        sub = (self.subtitle_fn(game) if self.subtitle_fn else None) or game.platform_name or ""
        if game.playtime_seconds:
            sub = f"{sub} · {format_duration(game.playtime_seconds)}" if sub else format_duration(game.playtime_seconds)
        sub = painter.fontMetrics().elidedText(sub, Qt.TextElideMode.ElideRight, size.width() - 4)
        painter.drawText(QRectF(x + 2, text_top + 20, size.width() - 4, 18),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, sub)
        painter.restore()


class _ActivationMixin:
    """Comportamento comum às visualizações. As classes concretas declaram os
    sinais ``activated_game(int)`` (duplo clique/Espaço: detalhes),
    ``play_requested(int)`` (Enter) e ``context_requested(QPoint)``."""

    def _setup_common(self) -> None:
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos: self.context_requested.emit(self.viewport().mapToGlobal(pos)))
        self.doubleClicked.connect(self._emit_activated)
        self.setMouseTracking(True)

    def _pin_hit(self, pos) -> int | None:
        """Id do jogo cujo botão de fixar está sob ``pos`` (só nos cartões)."""
        delegate = getattr(self, "card_delegate", None)
        if delegate is None:
            return None
        point = pos.toPoint() if hasattr(pos, "toPoint") else pos
        index = self.indexAt(point)
        if not index.isValid():
            return None
        if delegate.pin_rect(self.visualRect(index)).adjusted(-3, -3, 3, 3).contains(pos):
            game_id = index.data(GAME_ID_ROLE)
            return int(game_id) if game_id is not None else None
        return None

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            hit = self._pin_hit(event.position())
            if hit is not None:
                self._pin_pressed = hit         # não seleciona nem abre o jogo
                event.accept()
                return
        self._pin_pressed = None
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        pressed = getattr(self, "_pin_pressed", None)
        if pressed is not None and event.button() == Qt.MouseButton.LeftButton:
            self._pin_pressed = None
            if self._pin_hit(event.position()) == pressed:
                self.pin_requested.emit(pressed)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if self._pin_hit(event.position()) is not None:
            event.accept()                       # duplo clique no alfinete não abre os detalhes
            return
        super().mouseDoubleClickEvent(event)

    def _emit_activated(self, index) -> None:
        game_id = index.data(GAME_ID_ROLE)
        if game_id is not None:
            self.activated_game.emit(int(game_id))

    def focusInEvent(self, event) -> None:  # noqa: N802
        super().focusInEvent(event)
        # Entrando pelo teclado sem item atual: destaca o primeiro, para o foco ficar visível.
        if (event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
                and not self.currentIndex().isValid() and self.model() is not None
                and self.model().rowCount() > 0):
            self.setCurrentIndex(self.model().index(0, 0))

    def keyPressEvent(self, event) -> None:  # noqa: N802
        index = self.currentIndex()
        if index.isValid() and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            game_id = index.data(GAME_ID_ROLE)
            if game_id is not None:
                self.play_requested.emit(int(game_id))
            return
        if index.isValid() and event.key() == Qt.Key.Key_Space:
            self._emit_activated(index)
            return
        super().keyPressEvent(event)

    def selected_ids(self) -> list[int]:
        rows = sorted({i.row() for i in self.selectionModel().selectedIndexes()})
        model = self.model()
        return [int(model.index(r, 0).data(GAME_ID_ROLE)) for r in rows]

    def select_ids(self, ids: list[int]) -> None:
        from PySide6.QtCore import QItemSelection, QItemSelectionModel

        model = self.model()
        selection = QItemSelection()
        first = None
        for gid in ids:
            row = model.row_of(gid)
            if row >= 0:
                selection.select(model.index(row, 0), model.index(row, model.columnCount() - 1))
                first = first if first is not None else row
        flags = QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows
        self.selectionModel().select(selection, flags)
        if first is not None:
            self.selectionModel().setCurrentIndex(model.index(first, 0), QItemSelectionModel.SelectionFlag.NoUpdate)


class GameGridView(_ActivationMixin, QListView):
    activated_game = Signal(int)
    play_requested = Signal(int)
    context_requested = Signal(object)
    pin_requested = Signal(int)              # botão de fixar do cartão

    GAP = 22
    MIN_CARD = 150
    MAX_CARD = 220

    def __init__(self, model: GameTableModel, covers: CoverCache, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("GameGrid")
        self.setModel(model)
        self.card_delegate = GameCardDelegate(covers, self)
        self.setItemDelegate(self.card_delegate)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(True)
        self.setWrapping(True)
        self.setSpacing(0)
        self.setFrameShape(QListView.Shape.NoFrame)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(28)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._setup_common()
        self._relayout()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._relayout()

    def _relayout(self) -> None:
        available = max(1, self.viewport().width() - 4)
        columns = max(1, (available + self.GAP) // (self.MIN_CARD + self.GAP))
        width = (available - self.GAP * columns) // columns
        width = max(self.MIN_CARD - 20, min(self.MAX_CARD, width))
        self.card_delegate.card_width = width
        size = self.card_delegate.card_size()
        self.setGridSize(QSize(width + self.GAP, size.height() + self.GAP))


class GameTableView(_ActivationMixin, QTableView):
    activated_game = Signal(int)
    play_requested = Signal(int)
    context_requested = Signal(object)
    pin_requested = Signal(int)              # botão de fixar do cartão

    def __init__(self, model: GameTableModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("GameTable")
        self.setModel(model)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setAlternatingRowColors(False)
        self.setFrameShape(QTableView.Shape.NoFrame)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(52)
        self.setIconSize(QSize(36, 36))
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setMinimumSectionSize(60)
        for col, width in ((1, 120), (2, 150), (3, 130), (4, 110), (5, 110), (6, 130)):
            self.setColumnWidth(col, width)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._setup_common()

    # Colunas menos importantes somem em janelas estreitas, para o nome
    # sempre ter espaço: (coluna, largura mínima da tabela para exibir).
    RESPONSIVE_COLUMNS = ((3, 1080), (2, 960), (5, 820), (4, 700))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        width = self.viewport().width()
        for col, min_width in self.RESPONSIVE_COLUMNS:
            self.setColumnHidden(col, width < min_width)


class GameShelfView(_ActivationMixin, QListView):
    """Fileira horizontal de capas (página Início)."""

    activated_game = Signal(int)
    play_requested = Signal(int)
    context_requested = Signal(object)
    pin_requested = Signal(int)              # botão de fixar do cartão

    GAP = 18

    def __init__(self, model: GameTableModel, covers: CoverCache, card_width: int = 150,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("GameGrid")
        self.setModel(model)
        self.card_delegate = GameCardDelegate(covers, self)
        self.card_delegate.card_width = card_width
        self.setItemDelegate(self.card_delegate)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(False)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(True)
        self.setSpacing(0)
        self.setFrameShape(QListView.Shape.NoFrame)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.horizontalScrollBar().setSingleStep(40)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        size = self.card_delegate.card_size()
        self.setGridSize(QSize(card_width + self.GAP, size.height() + 12))
        self.setFixedHeight(size.height() + 12 + 14)
        self._setup_common()
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)

    def wheelEvent(self, event) -> None:  # noqa: N802
        # A roda do mouse rola a página; Shift+roda (ou touchpad lateral) rola a fileira.
        if event.angleDelta().x() == 0 and not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            event.ignore()
            return
        super().wheelEvent(event)
