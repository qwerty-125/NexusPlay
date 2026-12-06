"""Preferências do usuário persistidas na tabela ``settings`` (valores JSON)."""

from __future__ import annotations

import json
import logging
from typing import Any, Callable

from nexus_play.data.database import Database, utc_now_iso

log = logging.getLogger("nexus.settings")

# Chave -> valor padrão. Somente chaves listadas aqui são aceitas, o que evita
# erros de digitação silenciosos e garante tipos consistentes.
DEFAULTS: dict[str, Any] = {
    "ui.animations": True,
    "window.geometry": None,        # base64 de QWidget.saveGeometry()
    "window.last_page": "home",
    "backup.auto_daily": True,
    "backup.on_exit": True,
    "library.view_mode": "grid",    # grid | list
    "library.sort": "title",
    "library.filter_view": "all",
    "playtime.min_session_seconds": 10,   # sessões mais curtas não contam
    "launch.minimize_on_play": False,     # minimizar o Nexus Play ao abrir um jogo
    "library.check_paths_on_startup": True,  # verificar arquivos dos jogos ao abrir
    "scan.on_startup": False,             # procurar jogos novos nas pastas monitoradas ao abrir
    "flashpoint.path": None,              # pasta do Flashpoint escolhida (None = detectar)
    "controllers.navigation": True,       # navegar pelo Nexus Play com o controle
    "controllers.ps_bluetooth_rumble": False,  # modo estendido: vibração de controles PlayStation via Bluetooth
    "ui.theme": "nexus",                  # tema (ver ui.theme.THEMES)
    "ui.accent_color": None,              # cor de destaque personalizada (#RRGGBB) ou None
    "ui.pin_color": "#FACC15",            # contorno dos jogos fixados (#RRGGBB; padrão amarelo)
    "tray.enabled": True,                 # ícone na bandeja do Windows
    "tray.close_to_tray": False,          # fechar a janela mantém o Nexus Play na bandeja
    "notifications.system": True,         # avisos do Windows quando a janela não está à vista
    "startup.minimized": True,            # ao iniciar com o Windows, abrir minimizado/na bandeja
    "shortcuts.custom": {},               # id da ação -> tecla escolhida pelo usuário
    "performance.lower_priority": True,   # baixar a prioridade do Nexus Play durante os jogos
    "performance.cover_memory": "normal",  # baixo | normal | alto (miniaturas na memória)
    "performance.thumb_cache_mb": 300,    # limite do cache de miniaturas no disco
    # Minecraft Java: marcar a instalação escolhida como a mais recente no
    # launcher_profiles.json antes de abrir o launcher (None = ainda não perguntado).
    "minecraft.java_preselect": None,
}

# Estado de interface que não justifica um backup ao sair.
UNTRACKED_KEYS = frozenset({
    "window.geometry", "window.last_page", "library.view_mode", "library.sort", "library.filter_view",
})

Listener = Callable[[str, Any], None]


class SettingsService:
    def __init__(self, db: Database) -> None:
        self._db = db
        self._cache: dict[str, Any] = {}
        self._listeners: list[Listener] = []
        self.reload()

    def reload(self) -> None:
        self._cache = dict(DEFAULTS)
        for row in self._db.query_all("SELECT key, value FROM settings"):
            key = row["key"]
            if key not in DEFAULTS:
                continue
            try:
                value = json.loads(row["value"])
            except json.JSONDecodeError:
                log.warning("Valor inválido ignorado para %s", key)
                continue
            if self._type_ok(key, value):
                self._cache[key] = value

    @staticmethod
    def _type_ok(key: str, value: Any) -> bool:
        default = DEFAULTS[key]
        if default is None or value is None:
            return True
        if isinstance(default, bool):
            return isinstance(value, bool)
        if isinstance(default, (int, float)):
            return isinstance(value, (int, float)) and not isinstance(value, bool)
        return isinstance(value, type(default))

    def get(self, key: str) -> Any:
        if key not in DEFAULTS:
            raise KeyError(f"Configuração desconhecida: {key}")
        return self._cache[key]

    def set(self, key: str, value: Any) -> None:
        if key not in DEFAULTS:
            raise KeyError(f"Configuração desconhecida: {key}")
        if not self._type_ok(key, value):
            raise TypeError(f"Tipo inválido para {key}: {type(value).__name__}")
        if self._cache.get(key) == value:
            return
        write = self._db.execute_untracked if key in UNTRACKED_KEYS else self._db.execute
        write(
            "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (key, json.dumps(value), utc_now_iso()),
        )
        self._cache[key] = value
        for listener in list(self._listeners):
            try:
                listener(key, value)
            except Exception:  # um ouvinte com erro não pode impedir os demais
                log.exception("Erro em ouvinte de configuração")

    def subscribe(self, listener: Listener) -> None:
        self._listeners.append(listener)

    def unsubscribe(self, listener: Listener) -> None:
        if listener in self._listeners:
            self._listeners.remove(listener)
