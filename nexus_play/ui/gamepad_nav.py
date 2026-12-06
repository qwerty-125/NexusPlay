"""Navegação do Nexus Play pelo controle (modo "sofá").

Traduz as ações do ``ControllerService`` em movimentos de foco e cliques:
direcional/analógico esquerdo movem a seleção (dentro das listas de jogos e
entre os elementos da tela, pela posição na tela), A confirma, B volta ou
fecha, X abre o menu do jogo, Y busca, Start joga, LB/RB trocam de página e
o analógico direito rola. Só age com uma janela do Nexus Play em primeiro
plano; um contorno mostra o elemento selecionado enquanto o controle estiver
em uso.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractItemView, QAbstractScrollArea, QAbstractSlider, QAbstractSpinBox, QApplication,
    QComboBox, QLineEdit, QMenu, QScrollArea, QTabBar, QWidget,
)

from nexus_play.ui.theme import current_palette

log = logging.getLogger("nexus.ui")

GAME_VIEWS = {"GameGrid", "GameTable"}
SCROLL_SPEED = 28          # pixels por leitura com o analógico no máximo
_KEYS = {"up": Qt.Key.Key_Up, "down": Qt.Key.Key_Down, "left": Qt.Key.Key_Left, "right": Qt.Key.Key_Right}


class FocusRing(QWidget):
    """Contorno sobre o elemento selecionado pelo controle."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.hide()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(current_palette().accent), 2.5)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5), 10, 10)
        painter.end()


def _focusable(widget: QWidget) -> bool:
    return (widget.isVisible() and widget.isEnabled()
            and bool(widget.focusPolicy() & Qt.FocusPolicy.TabFocus)
            and not isinstance(widget, (FocusRing, QScrollArea))
            and widget.width() > 2 and widget.height() > 2)


def _global_rect(widget: QWidget) -> QRect:
    return QRect(widget.mapToGlobal(QPoint(0, 0)), widget.size())


def pick_neighbor(current: QRect, candidates: list[tuple[QWidget, QRect]], direction: str) -> QWidget | None:
    """Escolhe o vizinho mais próximo na direção (navegação espacial)."""
    best, best_score = None, None
    cx, cy = current.center().x(), current.center().y()
    for widget, rect in candidates:
        x, y = rect.center().x(), rect.center().y()
        if direction == "down":
            ok, primary = y > cy + 2 and rect.top() >= current.top() + 4, rect.top() - current.bottom()
            lateral = max(0, max(rect.left(), current.left()) - min(rect.right(), current.right()))
        elif direction == "up":
            ok, primary = y < cy - 2 and rect.bottom() <= current.bottom() - 4, current.top() - rect.bottom()
            lateral = max(0, max(rect.left(), current.left()) - min(rect.right(), current.right()))
        elif direction == "right":
            ok, primary = x > cx + 2 and rect.left() >= current.left() + 4, rect.left() - current.right()
            lateral = max(0, max(rect.top(), current.top()) - min(rect.bottom(), current.bottom()))
        else:
            ok, primary = x < cx - 2 and rect.right() <= current.right() - 4, current.left() - rect.right()
            lateral = max(0, max(rect.top(), current.top()) - min(rect.bottom(), current.bottom()))
        if not ok:
            continue
        score = max(0, primary) + lateral * 3 + (abs(x - cx) + abs(y - cy)) * 0.05
        if best_score is None or score < best_score:
            best, best_score = widget, score
    return best


def _safe(fn, *args) -> None:
    try:
        fn(*args)
    except RuntimeError:  # objeto Qt já destruído
        pass


class GamepadNavigator(QObject):
    def __init__(self, window, service, settings) -> None:
        super().__init__(window)
        self.window = window
        self.service = service
        self.settings = settings
        self._ring: FocusRing | None = None
        self._active = False          # contorno visível (controle em uso)
        self._sending = False
        self.service.action.connect(self.handle_action)
        self.service.scroll.connect(self.handle_scroll)
        self.service.exclusive_changed.connect(self._on_exclusive)
        # Métodos (e não lambdas): o Qt desconecta sozinho quando o objeto é destruído.
        app = QApplication.instance()
        app.applicationStateChanged.connect(self._on_app_state)
        app.focusChanged.connect(self._on_focus_changed)
        self._filtering = False
        settings.subscribe(self._on_setting)
        listener = self._on_setting
        self.destroyed.connect(lambda *_: (settings.unsubscribe(listener),
                                           _safe(service.set_fast, "navigation", False)))
        self._ring_timer = QTimer(self)
        self._ring_timer.setSingleShot(True)
        self._ring_timer.setInterval(0)
        self._ring_timer.timeout.connect(self._place_ring)
        self.service.navigation_enabled = bool(settings.get("controllers.navigation"))
        self._update_polling()

    # ------------------------------------------------------------ estado
    @property
    def enabled(self) -> bool:
        return bool(self.settings.get("controllers.navigation"))

    def _on_setting(self, key: str, value) -> None:
        if key == "controllers.navigation":
            self.service.navigation_enabled = bool(value)
            if not value:
                self._deactivate()
            self._update_polling()

    def _on_exclusive(self, on: bool) -> None:
        """Controles reservados (modo de teste): some o contorno de seleção."""
        if on:
            self._deactivate()

    def _on_app_state(self, _state) -> None:
        self._update_polling()

    def _on_focus_changed(self, _old, _new) -> None:
        self._schedule_ring()

    def _update_polling(self) -> None:
        active = QApplication.applicationState() == Qt.ApplicationState.ApplicationActive
        self.service.set_fast("navigation", self.enabled and active)
        if not active:
            self._deactivate()

    def _top(self) -> QWidget | None:
        """Janela que recebe a navegação (menu aberto, diálogo ou principal)."""
        return (QApplication.activePopupWidget() or QApplication.activeModalWidget()
                or QApplication.activeWindow())

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        # Mouse ou teclado de verdade escondem o contorno.
        if self._active and not self._sending and event.type() in (
                QEvent.Type.MouseButtonPress, QEvent.Type.Wheel, QEvent.Type.KeyPress):
            self._deactivate()
        return False

    def _set_active(self) -> None:
        self._active = True
        if not self._filtering:   # o filtro só existe enquanto o controle está em uso
            QApplication.instance().installEventFilter(self)
            self._filtering = True

    def _deactivate(self) -> None:
        self._active = False
        if self._filtering:
            QApplication.instance().removeEventFilter(self)
            self._filtering = False
        if self._ring is not None:
            self._ring.hide()

    # ----------------------------------------------------------- ações
    def handle_action(self, action: str, instance_id: int = -1) -> bool:
        """Executa uma ação do controle. Retorna se algo foi feito."""
        if not self.enabled or self.service.exclusive:
            return False      # navegação desligada ou controles reservados para o modo de teste
        top = self._top()
        if top is None or not top.isVisible():
            return False      # o Nexus Play não está em primeiro plano
        self._set_active()
        try:
            handler = getattr(self, f"_do_{action}", None)
            if action in _KEYS:
                done = self._move(action, top)
            elif handler is not None:
                done = handler(top)
                if done and action in ("play",) and instance_id >= 0:
                    self.service.feedback(instance_id)
            else:
                done = False
        except Exception:  # navegação nunca pode derrubar o app
            log.exception("Falha na navegação pelo controle (%s)", action)
            done = False
        self._schedule_ring()
        return done

    def _send_key(self, target: QWidget, key: Qt.Key) -> None:
        self._sending = True
        try:
            for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                QApplication.sendEvent(target, QKeyEvent(kind, key, Qt.KeyboardModifier.NoModifier))
        finally:
            self._sending = False

    def _focus_widget(self, top: QWidget) -> QWidget | None:
        w = QApplication.focusWidget()
        if w is not None and w.window() is top.window() and _focusable(w):
            return w
        return None

    def _candidates(self, top: QWidget) -> list[tuple[QWidget, QRect]]:
        root = top.window()
        out = []
        for w in root.findChildren(QWidget):
            if w.window() is root and _focusable(w) and not self._inside_closed_area(w):
                out.append((w, _global_rect(w)))
        return out

    @staticmethod
    def _inside_closed_area(widget: QWidget) -> bool:
        """Ignora filhos de campos compostos (ex.: o QLineEdit de um QComboBox)."""
        parent = widget.parentWidget()
        while parent is not None:
            if isinstance(parent, (QComboBox, QAbstractSpinBox)):
                return True
            parent = parent.parentWidget()
        return False

    def _set_focus(self, widget: QWidget) -> None:
        widget.setFocus(Qt.FocusReason.TabFocusReason)
        parent = widget.parentWidget()
        while parent is not None:
            if isinstance(parent, QScrollArea) and parent.widget() is not None \
                    and parent.widget().isAncestorOf(widget):
                parent.ensureWidgetVisible(widget, 24, 24)
            parent = parent.parentWidget()
        if isinstance(widget, QAbstractItemView) and not widget.currentIndex().isValid():
            model = widget.model()
            if model is not None and model.rowCount() > 0:
                widget.setCurrentIndex(model.index(0, 0))

    def _initial_focus(self, top: QWidget) -> bool:
        candidates = self._candidates(top)
        if not candidates:
            return False
        # Prefere a primeira lista de jogos visível; senão, o elemento mais acima e à esquerda.
        views = [w for w, _ in candidates if w.objectName() in GAME_VIEWS]
        target = views[0] if views else min(candidates, key=lambda c: (c[1].top(), c[1].left()))[0]
        self._set_focus(target)
        return True

    def _move(self, direction: str, top: QWidget) -> bool:
        popup = QApplication.activePopupWidget()
        if popup is not None:
            self._send_key(popup.focusWidget() or popup, _KEYS[direction])
            return True
        w = self._focus_widget(top)
        if w is None:
            return self._initial_focus(top)
        if self._widget_handles(w, direction):
            if isinstance(w, QAbstractItemView):
                before = w.currentIndex()
                self._send_key(w, _KEYS[direction])
                if w.currentIndex() != before and before.isValid():
                    return True
                if not before.isValid() and w.currentIndex().isValid():
                    return True
            else:
                self._send_key(w, _KEYS[direction])
                return True
        target = pick_neighbor(_global_rect(w), [c for c in self._candidates(top) if c[0] is not w], direction)
        if target is None:
            return False
        self._set_focus(target)
        return True

    @staticmethod
    def _widget_handles(w: QWidget, direction: str) -> bool:
        horizontal = direction in ("left", "right")
        if isinstance(w, QAbstractItemView):
            return True
        if isinstance(w, QLineEdit):
            if not horizontal or not w.text():
                return False
            pos = w.cursorPosition()
            return (direction == "left" and pos > 0) or (direction == "right" and pos < len(w.text()))
        if isinstance(w, QAbstractSlider):
            return horizontal == (w.orientation() == Qt.Orientation.Horizontal)
        if isinstance(w, QAbstractSpinBox):
            return not horizontal
        if isinstance(w, QTabBar):
            return horizontal
        return False

    def _do_accept(self, top: QWidget) -> bool:
        popup = QApplication.activePopupWidget()
        if popup is not None:
            self._send_key(popup.focusWidget() or popup, Qt.Key.Key_Return)
            return True
        w = self._focus_widget(top)
        if w is None:
            return self._initial_focus(top)
        if isinstance(w, QAbstractButton):
            w.animateClick()
        elif isinstance(w, QComboBox):
            w.showPopup()
        elif w.objectName() in GAME_VIEWS:
            self._send_key(w, Qt.Key.Key_Space)        # abre os detalhes do jogo
        else:
            self._send_key(w, Qt.Key.Key_Return)
        return True

    def _do_back(self, top: QWidget) -> bool:
        popup = QApplication.activePopupWidget()
        if popup is not None:
            popup.close()
            return True
        modal = QApplication.activeModalWidget()
        if modal is not None:
            self._send_key(modal, Qt.Key.Key_Escape)
            return True
        if top.window() is self.window:
            self.window.go_back()
            return True
        top.window().close()
        return True

    def _do_details(self, top: QWidget) -> bool:
        """X: menu de opções do jogo selecionado."""
        w = self._focus_widget(top)
        if isinstance(w, QAbstractItemView) and w.currentIndex().isValid() \
                and w.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu:
            w.scrollTo(w.currentIndex())
            w.customContextMenuRequested.emit(w.visualRect(w.currentIndex()).center())
            self._focus_menu()
            return True
        if top.window() is self.window and self.window.current_page_id == "details":
            self.window.pages["details"]._show_more_menu()
            self._focus_menu()
            return True
        return False

    def _focus_menu(self) -> None:
        menu = QApplication.activePopupWidget()
        if isinstance(menu, QMenu) and menu.actions():
            first = next((a for a in menu.actions() if a.isEnabled() and not a.isSeparator()), None)
            if first is not None:
                menu.setActiveAction(first)

    def _do_search(self, top: QWidget) -> bool:
        if top.window() is not self.window or QApplication.activeModalWidget() is not None:
            return False
        self.window.navigate("library")
        self.window.pages["library"].focus_search()
        return True

    def _do_play(self, top: QWidget) -> bool:
        w = self._focus_widget(top)
        if w is not None and w.objectName() in GAME_VIEWS and isinstance(w, QAbstractItemView) \
                and w.currentIndex().isValid():
            self._send_key(w, Qt.Key.Key_Return)
            return True
        if top.window() is self.window and QApplication.activeModalWidget() is None \
                and self.window.current_page_id == "details":
            self.window.pages["details"].play()
            return True
        return False

    def _cycle_page(self, top: QWidget, step: int) -> bool:
        if top.window() is not self.window or QApplication.activeModalWidget() is not None:
            return False
        from nexus_play.ui.main_window import FOOTER_ITEMS, NAV_ITEMS
        order = [i.page_id for i in NAV_ITEMS + FOOTER_ITEMS]
        current = self.window.current_page_id
        index = order.index(current) if current in order else 0
        self.window.navigate(order[(index + step) % len(order)])
        QTimer.singleShot(0, lambda: self._initial_focus(self.window) if self._active else None)
        return True

    def _do_prev_page(self, top: QWidget) -> bool:
        return self._cycle_page(top, -1)

    def _do_next_page(self, top: QWidget) -> bool:
        return self._cycle_page(top, 1)

    def handle_scroll(self, dy: float) -> None:
        if not self.enabled or self.service.exclusive:
            return
        top = self._top()
        if top is None:
            return
        w = self._focus_widget(top) or top.window().childAt(top.window().rect().center())
        area = None
        while w is not None:
            if isinstance(w, QAbstractScrollArea) and w.verticalScrollBar().maximum() > 0:
                area = w
                break
            w = w.parentWidget()
        if area is None:
            page = getattr(self.window, "stack", None)
            current = page.currentWidget() if page is not None else None
            if current is not None and top.window() is self.window:
                area = next((a for a in current.findChildren(QAbstractScrollArea)
                             if a.isVisible() and a.verticalScrollBar().maximum() > 0), None)
        if area is not None:
            bar = area.verticalScrollBar()
            bar.setValue(bar.value() + int(dy * SCROLL_SPEED))

    # ------------------------------------------------------------ contorno
    def _schedule_ring(self) -> None:
        if self._active:
            self._ring_timer.start()

    def _place_ring(self) -> None:
        if not self._active:
            return
        top = self._top()
        w = self._focus_widget(top) if top is not None else None
        if w is None or QApplication.activePopupWidget() is not None:
            if self._ring is not None:
                self._ring.hide()
            return
        host = w.window()
        if self._ring is None or self._ring.parentWidget() is not host:
            if self._ring is not None:
                self._ring.deleteLater()
            self._ring = FocusRing(host)
        rect = QRect(w.mapTo(host, QPoint(0, 0)), w.size())
        if isinstance(w, QAbstractItemView) and w.currentIndex().isValid():
            item = w.visualRect(w.currentIndex())
            if w.objectName() == "GameTable":
                item.setLeft(0)
                item.setRight(w.viewport().width())
            item.moveTopLeft(w.viewport().mapTo(host, item.topLeft()))
            rect = item.intersected(QRect(w.viewport().mapTo(host, QPoint(0, 0)), w.viewport().size()))
        if rect.isEmpty():
            self._ring.hide()
            return
        self._ring.setGeometry(rect.adjusted(-4, -4, 4, 4))
        self._ring.raise_()
        self._ring.show()
