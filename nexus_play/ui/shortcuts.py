"""Atalhos de teclado: ações globais (personalizáveis) e atalhos fixos das páginas."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QKeySequence


@dataclass(frozen=True)
class ShortcutAction:
    id: str
    description: str
    default: str


GLOBAL_ACTIONS: list[ShortcutAction] = [
    ShortcutAction("page.home", "Ir para Início", "Ctrl+1"),
    ShortcutAction("page.library", "Ir para Biblioteca", "Ctrl+2"),
    ShortcutAction("page.controllers", "Ir para Controles", "Ctrl+3"),
    ShortcutAction("page.platforms", "Ir para Plataformas", "Ctrl+4"),
    ShortcutAction("page.stats", "Ir para Estatísticas", "Ctrl+5"),
    ShortcutAction("page.settings", "Ir para Configurações", "Ctrl+6"),
    ShortcutAction("page.minecraft", "Ir para Minecraft", "Ctrl+7"),
    ShortcutAction("game.add", "Adicionar jogo", "Ctrl+N"),
    ShortcutAction("import", "Importar jogos", "Ctrl+I"),
    ShortcutAction("scan", "Procurar jogos novos (pastas monitoradas e lojas)", "F5"),
    ShortcutAction("fullscreen", "Tela cheia", "F11"),
    ShortcutAction("back", "Voltar", "Alt+Left"),
]
ACTIONS_BY_ID = {a.id: a for a in GLOBAL_ACTIONS}

# Atalhos das páginas (fixos): tecla como exibida -> descrição.
PAGE_SHORTCUTS: list[tuple[str, str]] = [
    ("Ctrl+F", "Buscar na biblioteca"),
    ("Ctrl+G", "Alternar grade/lista"),
    ("Enter", "Jogar o jogo selecionado"),
    ("Espaço", "Ver detalhes do jogo selecionado"),
    ("F2", "Editar jogo selecionado"),
    ("Del", "Remover jogos selecionados"),
    ("Esc", "Voltar (na página do jogo)"),
]
# As mesmas teclas no formato do Qt (para detectar conflitos).
RESERVED = {"Ctrl+F", "Ctrl+G", "Return", "Enter", "Space", "F2", "Del", "Esc", "Tab", "Shift+Tab"}


def normalize(keys: str) -> str:
    """Forma canônica de uma combinação ("ctrl+n" -> "Ctrl+N"). Vazio = sem atalho."""
    if not keys:
        return ""
    sequence = QKeySequence(keys)
    if sequence.count() == 0:
        return ""
    return QKeySequence(sequence[0]).toString(QKeySequence.SequenceFormat.PortableText)


def native_text(keys: str) -> str:
    """Texto para exibir (Ctrl, Alt, nomes das teclas no idioma do sistema)."""
    return QKeySequence(keys).toString(QKeySequence.SequenceFormat.NativeText) if keys else "Sem atalho"


def effective(custom: dict | None) -> dict[str, str]:
    """Atalho em uso por ação (personalizado ou padrão)."""
    custom = custom or {}
    result = {}
    for action in GLOBAL_ACTIONS:
        value = custom.get(action.id)
        result[action.id] = normalize(value) if isinstance(value, str) else action.default
    # Um atalho personalizado vence o padrão de uma ação nova que use a mesma
    # tecla (ex.: Ctrl+7 escolhido antes de existir a página Minecraft).
    chosen = {result[a.id] for a in GLOBAL_ACTIONS if isinstance(custom.get(a.id), str) and result[a.id]}
    for action in GLOBAL_ACTIONS:
        if not isinstance(custom.get(action.id), str) and result[action.id] in chosen:
            result[action.id] = ""
    return result


def conflict(custom: dict | None, action_id: str, keys: str) -> str | None:
    """Mensagem se ``keys`` não puder ser usado por ``action_id`` (None se puder)."""
    keys = normalize(keys)
    if not keys:
        return None
    if keys in RESERVED:
        return f"{native_text(keys)} já é usado dentro das páginas e não pode ser trocado."
    if keys in ("Alt+F4",):
        return "Essa combinação é do Windows."
    for other, current in effective(custom).items():
        if other != action_id and current == keys:
            return f"{native_text(keys)} já é o atalho de “{ACTIONS_BY_ID[other].description}”."
    return None


def with_change(custom: dict | None, action_id: str, keys: str) -> dict:
    """Novo dicionário de personalizações (só guarda o que difere do padrão)."""
    result = {k: v for k, v in (custom or {}).items() if k in ACTIONS_BY_ID}
    keys = normalize(keys)
    if keys == ACTIONS_BY_ID[action_id].default:
        result.pop(action_id, None)
    else:
        result[action_id] = keys
    return result
