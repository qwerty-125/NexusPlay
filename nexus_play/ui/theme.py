"""Identidade visual: tokens de cor, tipografia e folha de estilo (QSS).

Todas as cores da interface saem daqui. Widgets pintados à mão leem
``current_palette()``; o restante é estilizado pelo QSS gerado.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QProxyStyle, QStyle


@dataclass(frozen=True)
class Palette:
    name: str
    window: str          # fundo da área de conteúdo
    sidebar: str         # fundo da barra lateral
    surface: str         # cartões e painéis
    surface_hover: str
    surface_alt: str     # campos de entrada
    border: str
    border_strong: str
    text: str
    text_muted: str
    text_faint: str
    accent: str          # azul principal
    accent_2: str        # roxo (gradientes)
    accent_text: str     # texto sobre o destaque
    success: str
    warning: str
    danger: str


DARK = Palette(
    name="Nexus Escuro",
    window="#0A0B10",
    sidebar="#0D0F15",
    surface="#13161F",
    surface_hover="#1A1E2A",
    surface_alt="#0F1219",
    border="#1F2331",
    border_strong="#2C3245",
    text="#ECEEF6",
    text_muted="#959CB3",
    text_faint="#5E6479",
    accent="#5B7CFF",
    accent_2="#9B5CFF",
    accent_text="#FFFFFF",
    success="#34D399",
    warning="#FBBF24",
    danger="#F87171",
)

def _variant(name: str, **colors: str) -> Palette:
    base = {k: getattr(DARK, k) for k in Palette.__dataclass_fields__ if k != "name"}
    base.update(colors)
    return Palette(name=name, **base)


# Temas escuros prontos. Todos mantêm o contraste de texto do tema original.
THEMES: dict[str, Palette] = {
    "nexus": DARK,
    "grafite": _variant(
        "Grafite", window="#0B0C0E", sidebar="#0F1013", surface="#16181C", surface_hover="#1E2126",
        surface_alt="#111317", border="#23262D", border_strong="#31353E", text="#ECEDEF",
        text_muted="#9A9EA8", text_faint="#62666F", accent="#2EC4B6", accent_2="#3B82F6"),
    "meia-noite": _variant(
        "Meia-noite", window="#070B14", sidebar="#0A0F1C", surface="#0F1626", surface_hover="#16203A",
        surface_alt="#0C1322", border="#1A2540", border_strong="#26345A", text="#E8EEFB",
        text_muted="#8E9BBA", text_faint="#56637F", accent="#38BDF8", accent_2="#6366F1"),
    "ametista": _variant(
        "Ametista", window="#0D0A12", sidebar="#110D18", surface="#18131F", surface_hover="#211A2B",
        surface_alt="#130F19", border="#2A2135", border_strong="#3A2E4A", text="#F0EBF7",
        text_muted="#A397B5", text_faint="#6A5F7A", accent="#A855F7", accent_2="#EC4899"),
    "esmeralda": _variant(
        "Esmeralda", window="#090D0C", sidebar="#0C1110", surface="#121917", surface_hover="#19231F",
        surface_alt="#0E1412", border="#1F2B27", border_strong="#2C3B35", text="#EAF2EE",
        text_muted="#93A8A0", text_faint="#5C6E67", accent="#10B981", accent_2="#22D3EE"),
    "brasa": _variant(
        "Brasa", window="#0F0B09", sidebar="#130E0B", surface="#1B1411", surface_hover="#251B16",
        surface_alt="#160F0C", border="#2E221C", border_strong="#3F2F27", text="#F6EEE9",
        text_muted="#B09D92", text_faint="#74645B", accent="#F97316", accent_2="#EF4444"),
}
MIN_ACCENT_CONTRAST = 3.0   # destaque contra o fundo dos cartões (elementos gráficos, WCAG 1.4.11)


def relative_luminance(color: str) -> float:
    c = QColor(color)

    def channel(v: int) -> float:
        s = v / 255
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(c.red()) + 0.7152 * channel(c.green()) + 0.0722 * channel(c.blue())


def contrast_ratio(a: str, b: str) -> float:
    la, lb = sorted((relative_luminance(a), relative_luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def text_on(color: str) -> str:
    """Texto sobre a cor de destaque: branco (texto dos botões é em negrito) enquanto
    tiver contraste de pelo menos 3:1; em cores claras, quase preto."""
    return "#FFFFFF" if contrast_ratio(color, "#FFFFFF") >= 3.0 else "#0A0B10"


def accent_problem(color: str, theme: str = "nexus") -> str | None:
    """Motivo para recusar uma cor de destaque (None se ela serve)."""
    c = QColor(color)
    if not c.isValid() or not color.startswith("#") or len(color) != 7:
        return "Cor inválida."
    surface = THEMES.get(theme, DARK).surface
    if contrast_ratio(color, surface) < MIN_ACCENT_CONTRAST:
        return ("Essa cor fica escura demais sobre o fundo do tema e os destaques ficariam difíceis de ver. "
                "Escolha uma cor mais clara ou mais viva.")
    return None


def build_palette(theme: str = "nexus", accent: str | None = None) -> Palette:
    """Paleta do tema escolhido, com a cor de destaque personalizada (se houver).
    O segundo tom do gradiente é derivado da cor escolhida."""
    base = THEMES.get(theme, DARK)
    accent_2 = base.accent_2
    if accent and accent_problem(accent, theme) is None:
        c = QColor(accent)
        hue = c.hsvHue() if c.hsvHue() >= 0 else 0
        second = QColor.fromHsv((hue + 40) % 360, min(255, c.hsvSaturation()), max(150, c.value()))
        accent, accent_2 = c.name().upper(), second.name().upper()
    else:
        accent = base.accent
    fields = {k: getattr(base, k) for k in Palette.__dataclass_fields__ if k != "name"}
    fields.update(accent=accent, accent_2=accent_2, accent_text=text_on(accent))
    return Palette(name=base.name, **fields)


FONT_FAMILIES = ["Segoe UI Variable Text", "Segoe UI", "Inter", "Arial"]
DISPLAY_FAMILIES = ["Segoe UI Variable Display", "Segoe UI Semibold", "Segoe UI", "Arial"]

_current: Palette = DARK


def current_palette() -> Palette:
    return _current


def with_alpha(color: str, alpha: float) -> QColor:
    c = QColor(color)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


def rgba(color: str, alpha: float) -> str:
    c = QColor(color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha:.3f})"


def ui_font(point_size: float = 10, weight: QFont.Weight = QFont.Weight.Normal, display: bool = False) -> QFont:
    font = QFont()
    font.setFamilies(DISPLAY_FAMILIES if display else FONT_FAMILIES)
    font.setPointSizeF(point_size)
    font.setWeight(weight)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return font


def build_stylesheet(p: Palette) -> str:
    from nexus_play.ui.icons import qss_icon_path

    check_icon = qss_icon_path("check", p.accent_text, stroke=2.6)
    arrow_icon = qss_icon_path("chevron-down", p.text_muted, stroke=2.0)
    return f"""
* {{
    outline: none;
}}
QWidget {{
    color: {p.text};
    selection-background-color: {rgba(p.accent, 0.45)};
    selection-color: {p.text};
}}
QMainWindow, #ContentArea {{
    background: {p.window};
}}
#Sidebar {{
    background: {p.sidebar};
    border-right: 1px solid {p.border};
}}
QToolTip {{
    background: {p.surface_hover};
    color: {p.text};
    border: 1px solid {p.border_strong};
    border-radius: 6px;
    padding: 5px 8px;
}}

/* ---- Tipografia ---- */
QLabel[role="page-title"] {{
    font-size: 22pt;
    font-weight: 600;
    color: {p.text};
}}
QLabel[role="page-subtitle"] {{
    font-size: 10.5pt;
    color: {p.text_muted};
}}
QLabel[role="section-title"] {{
    font-size: 12pt;
    font-weight: 600;
    color: {p.text};
}}
QLabel[role="muted"] {{
    color: {p.text_muted};
}}
QLabel[role="faint"] {{
    color: {p.text_faint};
    font-size: 9pt;
}}
QLabel[role="empty-title"] {{
    font-size: 15pt;
    font-weight: 600;
}}
QLabel[role="badge"] {{
    color: {p.accent};
    background: {rgba(p.accent, 0.12)};
    border: 1px solid {rgba(p.accent, 0.35)};
    border-radius: 10px;
    padding: 2px 10px;
    font-size: 8.5pt;
    font-weight: 600;
}}
QLabel[role="warning-text"] {{
    color: {p.warning};
}}
QLabel[role="danger-text"] {{
    color: {p.danger};
}}
QLabel[role="success-text"] {{
    color: {p.success};
}}
QLabel[role="mono"] {{
    font-family: "Cascadia Mono", "Consolas", monospace;
    color: {p.text_muted};
    font-size: 9pt;
}}

/* ---- Cartões ---- */
QFrame[card="true"] {{
    background: {p.surface};
    border: 1px solid {p.border};
    border-radius: 14px;
}}
QFrame[divider="true"] {{
    background: {p.border};
    max-height: 1px;
    min-height: 1px;
    border: none;
}}

/* ---- Botões ---- */
QPushButton {{
    background: {p.surface_hover};
    color: {p.text};
    border: 1px solid {p.border_strong};
    border-radius: 9px;
    padding: 8px 16px;
    font-weight: 500;
}}
QPushButton:hover {{
    background: {QColor(p.surface_hover).lighter(118).name()};
    border-color: {QColor(p.border_strong).lighter(130).name()};
}}
QPushButton:pressed {{
    background: {p.surface};
}}
QPushButton:disabled {{
    color: {p.text_faint};
    background: {p.surface};
    border-color: {p.border};
}}
QPushButton:focus {{
    border: 1px solid {p.accent};
}}
QPushButton[variant="primary"] {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {p.accent}, stop:1 {p.accent_2});
    color: {p.accent_text};
    border: 2px solid transparent;
    padding: 6px 14px;
    font-weight: 600;
}}
QPushButton[variant="primary"]:focus {{
    border: 2px solid {p.text};
}}
QPushButton[variant="primary"]:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 {QColor(p.accent).lighter(112).name()}, stop:1 {QColor(p.accent_2).lighter(112).name()});
}}
QPushButton[variant="primary"]:pressed {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 {QColor(p.accent).darker(110).name()}, stop:1 {QColor(p.accent_2).darker(110).name()});
}}
QPushButton[variant="running"], QPushButton[variant="running"]:disabled {{
    background: {rgba(p.success, 0.12)};
    color: {p.success};
    border: 1px solid {rgba(p.success, 0.45)};
    font-weight: 600;
}}
QPushButton[size="hero"] {{
    font-size: 11.5pt;
    padding: 11px 26px;
    border-radius: 11px;
}}
QPushButton[variant="primary"][size="hero"] {{
    padding: 9px 24px;
}}
QLabel[role="hero-title"] {{
    font-size: 26pt;
    font-weight: 700;
    color: #FFFFFF;
}}
QLabel[role="hero-meta"] {{
    font-size: 10.5pt;
    color: rgba(236, 238, 246, 0.78);
}}
QLabel[role="eyebrow"] {{
    font-size: 8.5pt;
    font-weight: 700;
    letter-spacing: 1px;
    color: {p.accent};
}}
QLabel[role="stat-value"] {{
    font-size: 15pt;
    font-weight: 600;
    color: {p.text};
}}
QLabel[role="chip"] {{
    background: {p.surface_hover};
    border: 1px solid {p.border_strong};
    border-radius: 10px;
    padding: 2px 10px;
    font-size: 9pt;
    color: {p.text_muted};
}}
QFrame[banner="warning"] {{
    background: {rgba(p.warning, 0.10)};
    border: 1px solid {rgba(p.warning, 0.40)};
    border-radius: 12px;
}}
QPushButton[variant="ghost"] {{
    background: transparent;
    border: 1px solid transparent;
    color: {p.text_muted};
}}
QPushButton[variant="ghost"]:hover {{
    background: {p.surface_hover};
    color: {p.text};
}}
QPushButton[variant="ghost"]:focus {{
    border: 1px solid {p.accent};
    color: {p.text};
}}
QPushButton[variant="danger"] {{
    background: {rgba(p.danger, 0.12)};
    border: 1px solid {rgba(p.danger, 0.4)};
    color: {p.danger};
}}
QPushButton[variant="danger"]:hover {{
    background: {rgba(p.danger, 0.2)};
}}
QPushButton[variant="danger"]:focus {{
    border: 1px solid {p.danger};
    background: {rgba(p.danger, 0.2)};
}}

/* ---- Entradas ---- */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QComboBox {{
    background: {p.surface_alt};
    border: 1px solid {p.border_strong};
    border-radius: 9px;
    padding: 7px 10px;
    color: {p.text};
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QComboBox:focus {{
    border: 1px solid {p.accent};
}}
QLineEdit[invalid="true"] {{
    border: 1px solid {p.danger};
}}
QComboBox {{
    padding-right: 28px;
    min-height: 20px;
}}
QComboBox:hover {{
    border-color: {QColor(p.border_strong).lighter(130).name()};
}}
QComboBox::drop-down {{
    border: none;
    width: 28px;
    subcontrol-origin: padding;
    subcontrol-position: center right;
}}
QComboBox::down-arrow {{
    image: url("{arrow_icon}");
    width: 14px;
    height: 14px;
}}
QComboBox QLineEdit {{
    border: none;
    padding: 0;
    background: transparent;
}}

/* ---- Listas e tabelas ---- */
QListView#GameGrid, QTableView#GameTable {{
    background: transparent;
    border: none;
}}
QTableView#GameTable {{
    selection-background-color: {rgba(p.accent, 0.18)};
    selection-color: {p.text};
}}
QTableView#GameTable::item {{
    padding: 0 10px;
    border-bottom: 1px solid {p.border};
}}
QTableView#GameTable::item:selected {{
    background: {rgba(p.accent, 0.18)};
}}
QHeaderView {{
    background: transparent;
}}
QHeaderView::section {{
    background: transparent;
    color: {p.text_faint};
    border: none;
    border-bottom: 1px solid {p.border_strong};
    padding: 8px 10px;
    font-size: 9pt;
    font-weight: 600;
}}
QListWidget {{
    background: {p.surface_alt};
    border: 1px solid {p.border_strong};
    border-radius: 10px;
    padding: 4px;
}}
QListWidget::item {{
    padding: 7px 8px;
    border-radius: 6px;
}}
QListWidget::item:hover {{
    background: {p.surface_hover};
}}
QListWidget::item:selected {{
    background: {rgba(p.accent, 0.22)};
    color: {p.text};
}}
QListWidget::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {p.border_strong};
    background: {p.surface};
}}
QListWidget::indicator:checked {{
    background: {p.accent};
    border-color: {p.accent};
    image: url("{check_icon}");
}}
QPushButton[segmented="true"] {{
    padding: 7px 10px;
    border-radius: 9px;
    background: transparent;
    border: 1px solid transparent;
}}
QPushButton[segmented="true"]:checked {{
    background: {rgba(p.accent, 0.18)};
    border-color: {rgba(p.accent, 0.45)};
}}
QPushButton[segmented="true"]:hover:!checked {{
    background: {p.surface_hover};
}}
QPushButton[segmented="true"]:focus {{
    border-color: {p.accent};
}}
QFrame#Toolbar {{
    background: {p.surface};
    border: 1px solid {p.border};
    border-radius: 12px;
}}
QLabel[role="count"] {{
    color: {p.text_muted};
    background: {p.surface_hover};
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 9pt;
    font-weight: 600;
}}
QComboBox QAbstractItemView {{
    background: {p.surface};
    border: 1px solid {p.border_strong};
    border-radius: 8px;
    selection-background-color: {rgba(p.accent, 0.25)};
    padding: 4px;
}}
QCheckBox {{
    spacing: 10px;
}}
QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    border-radius: 5px;
    border: 1px solid {p.border_strong};
    background: {p.surface_alt};
}}
QCheckBox::indicator:hover {{
    border-color: {p.accent};
}}
QCheckBox::indicator:focus {{
    border: 2px solid {p.accent};
    width: 16px;
    height: 16px;
}}
QCheckBox:focus {{
    color: {p.text};
}}
QCheckBox::indicator:checked {{
    background: {p.accent};
    border-color: {p.accent};
    image: url("{check_icon}");
}}
QSlider::groove:horizontal {{
    height: 6px;
    border-radius: 3px;
    background: {p.surface_hover};
}}
QSlider::sub-page:horizontal {{
    border-radius: 3px;
    background: {p.accent};
}}
QSlider::handle:horizontal {{
    width: 16px;
    height: 16px;
    margin: -6px 0;
    border-radius: 8px;
    background: {p.text};
    border: 2px solid {p.accent};
}}
QSlider::handle:horizontal:focus {{
    background: {p.accent};
}}

/* ---- Rolagem ---- */
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 4px 2px 4px 0;
}}
QScrollBar::handle:vertical {{
    background: {p.border_strong};
    border-radius: 4px;
    min-height: 40px;
}}
QScrollBar::handle:vertical:hover {{
    background: {p.text_faint};
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 0 4px 2px 4px;
}}
QScrollBar::handle:horizontal {{
    background: {p.border_strong};
    border-radius: 4px;
    min-width: 40px;
}}
QScrollBar::add-line, QScrollBar::sub-line,
QScrollBar::add-page, QScrollBar::sub-page {{
    background: none;
    border: none;
    width: 0;
    height: 0;
}}

/* ---- Menus e diálogos ---- */
QMenu {{
    background: {p.surface};
    border: 1px solid {p.border_strong};
    border-radius: 10px;
    padding: 6px;
}}
QMenu::item {{
    padding: 7px 18px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background: {rgba(p.accent, 0.2)};
}}
QMenu::separator {{
    height: 1px;
    background: {p.border};
    margin: 5px 8px;
}}
QDialog, QMessageBox {{
    background: {p.surface};
}}
QMessageBox QLabel {{
    color: {p.text};
}}
"""


class KeyboardFocusStyle(QProxyStyle):
    """Fusion com botões e caixas de seleção que recebem foco só pelo teclado
    (Tab), como no Windows: clicar não deixa um contorno de foco para trás, e
    quem navega pelo teclado sempre vê onde está."""

    def styleHint(self, hint, option=None, widget=None, return_data=None):  # noqa: N802
        if hint == QStyle.StyleHint.SH_Button_FocusPolicy:
            return int(Qt.FocusPolicy.TabFocus.value)
        return super().styleHint(hint, option, widget, return_data)


def apply_theme(app: QApplication, palette: Palette = DARK) -> None:
    global _current
    _current = palette
    # (com folha de estilo ativa, app.style() devolve o estilo do QSS: marca-se o app)
    if not app.property("nxKeyboardFocusStyle"):
        app.setStyle(KeyboardFocusStyle("Fusion"))
        app.setProperty("nxKeyboardFocusStyle", True)
    qp = QPalette()
    qp.setColor(QPalette.ColorRole.Window, QColor(palette.window))
    qp.setColor(QPalette.ColorRole.WindowText, QColor(palette.text))
    qp.setColor(QPalette.ColorRole.Base, QColor(palette.surface_alt))
    qp.setColor(QPalette.ColorRole.AlternateBase, QColor(palette.surface))
    qp.setColor(QPalette.ColorRole.Text, QColor(palette.text))
    qp.setColor(QPalette.ColorRole.Button, QColor(palette.surface_hover))
    qp.setColor(QPalette.ColorRole.ButtonText, QColor(palette.text))
    qp.setColor(QPalette.ColorRole.Highlight, QColor(palette.accent))
    qp.setColor(QPalette.ColorRole.HighlightedText, QColor(palette.accent_text))
    qp.setColor(QPalette.ColorRole.ToolTipBase, QColor(palette.surface_hover))
    qp.setColor(QPalette.ColorRole.ToolTipText, QColor(palette.text))
    qp.setColor(QPalette.ColorRole.PlaceholderText, QColor(palette.text_faint))
    qp.setColor(QPalette.ColorRole.Link, QColor(palette.accent))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        qp.setColor(QPalette.ColorGroup.Disabled, role, QColor(palette.text_faint))
    app.setPalette(qp)
    app.setFont(ui_font(10))
    app.setStyleSheet(build_stylesheet(palette))
