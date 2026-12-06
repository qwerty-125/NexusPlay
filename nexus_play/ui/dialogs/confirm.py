"""Caixas de confirmação padronizadas.

Os módulos chamam ``confirm.ask(...)`` (e não importam a função direto),
o que permite substituí-la nos testes.
"""

from __future__ import annotations

from PySide6.QtWidgets import QMessageBox, QWidget

from nexus_play import APP_DISPLAY_NAME


def ask(parent: QWidget | None, text: str, informative: str = "", *,
        confirm_text: str = "Confirmar", cancel_text: str = "Cancelar",
        danger: bool = False, title: str = APP_DISPLAY_NAME) -> bool:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setIcon(QMessageBox.Icon.Warning if danger else QMessageBox.Icon.Question)
    box.setText(text)
    if informative:
        box.setInformativeText(informative)
    yes = box.addButton(confirm_text, QMessageBox.ButtonRole.AcceptRole)
    no = box.addButton(cancel_text, QMessageBox.ButtonRole.RejectRole)
    yes.setProperty("variant", "danger" if danger else "primary")
    box.setDefaultButton(no if danger else yes)
    box.setEscapeButton(no)
    box.exec()
    return box.clickedButton() is yes


def error(parent: QWidget | None, text: str, informative: str = "") -> None:
    box = QMessageBox(parent)
    box.setWindowTitle(APP_DISPLAY_NAME)
    box.setIcon(QMessageBox.Icon.Critical)
    box.setText(text)
    if informative:
        box.setInformativeText(informative)
    box.exec()
