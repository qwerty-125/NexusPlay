"""Janelas limitadas à área útil da tela (notebooks e telas pequenas)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QDialog

from nexus_play.ui import screen_fit
from nexus_play.ui.theme import apply_theme


@pytest.fixture
def small_screen(monkeypatch):
    area = QRect(0, 0, 900, 460)
    monkeypatch.setattr(screen_fit, "available_geometry", lambda widget=None: area)
    return area


def test_fit_to_screen_limits_size_and_centers(qtbot, small_screen):
    dialog = QDialog()
    qtbot.addWidget(dialog)
    screen_fit.fit_to_screen(dialog, 1000, 680, 760, 520)
    assert dialog.width() <= small_screen.width() and dialog.height() <= small_screen.height()
    assert dialog.minimumWidth() == 760 and dialog.minimumHeight() <= small_screen.height()
    assert small_screen.contains(dialog.frameGeometry().topLeft())


def test_fit_to_screen_keeps_preferred_size_on_large_screens(qtbot, monkeypatch):
    monkeypatch.setattr(screen_fit, "available_geometry", lambda widget=None: QRect(0, 0, 1920, 1040))
    dialog = QDialog()
    qtbot.addWidget(dialog)
    screen_fit.fit_to_screen(dialog, 1000, 680, 760, 520)
    assert (dialog.width(), dialog.height()) == (1000, 680)
    assert (dialog.minimumWidth(), dialog.minimumHeight()) == (760, 520)


def test_game_dialog_fits_small_screen(qtbot, qapp, context, small_screen):
    from nexus_play.ui.dialogs.game_dialog import GameDialog

    apply_theme(qapp)
    dialog = GameDialog(context.library)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitExposed(dialog)
    hint = dialog.minimumSizeHint()
    assert hint.width() <= small_screen.width() and hint.height() <= small_screen.height()
    assert dialog.width() <= small_screen.width() and dialog.height() <= small_screen.height()
    for btn in (dialog.save_btn, dialog.cancel_btn):
        rect = btn.rect().translated(btn.mapTo(dialog, btn.rect().topLeft()))
        assert dialog.rect().contains(rect)
    # O formulário cabe na largura (nada cortado à direita). Só com a fonte real do Windows:
    # sem ela o Qt usa uma fonte reserva bem mais larga e a medida não vale.
    from PySide6.QtGui import QFontDatabase

    if QFontDatabase.hasFamily("Segoe UI"):
        form = dialog.form_layout.parentWidget()
        assert form.minimumSizeHint().width() <= form.parentWidget().width()
