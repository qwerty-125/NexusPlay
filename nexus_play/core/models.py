"""Entidades do domínio."""

from __future__ import annotations

from dataclasses import dataclass, field

# Tipos de inicialização: chave -> rótulo exibido.
LAUNCH_TYPES: dict[str, str] = {
    "executable": "Programa do Windows (.exe, .bat, .lnk)",
    "file": "Arquivo (HTML5, SWF, ROM…) aberto pelo programa padrão",
    "url": "Endereço web (jogo de navegador)",
    "protocol": "Link de loja ou protocolo (steam://, com.epicgames…)",
    "emulator": "Emulador ou player (ROM, SWF, HTML…)",
    "flashpoint": "Flashpoint",
}
# Rótulos curtos (tela de detalhes).
LAUNCH_TYPE_SHORT: dict[str, str] = {
    "executable": "Programa do Windows",
    "file": "Arquivo",
    "url": "Endereço web",
    "protocol": "Link de loja",
    "emulator": "Emulador ou player",
    "flashpoint": "Flashpoint",
}

SESSION_REASON_LABELS: dict[str, str] = {
    "normal": "",
    "crash": "Fechou com erro",
    "app_closed": "Nexus Play fechado durante o jogo",
    "recovered": "Recuperada após encerramento inesperado",
    "too_short": "Curta demais (não contada)",
}

# Disponíveis no cadastro manual (o Flashpoint tem tela própria).
MANUAL_LAUNCH_TYPES = ("executable", "file", "url", "protocol", "emulator")

INSTALL_STATUS_LABELS: dict[str, str] = {
    "installed": "Disponível",
    "missing": "Caminho inválido",
    "not_installed": "Não instalado",
    "unknown": "Não verificado",
}

PLATFORM_KINDS: dict[str, str] = {
    "native": "Windows",
    "browser": "Navegador",
    "flash": "Flash",
    "emulator": "Emulador",
    "flashpoint": "Flashpoint",
    "store": "Loja",
    "other": "Outra",
}


@dataclass
class Game:
    title: str
    launch_type: str
    launch_target: str
    id: int | None = None
    sort_title: str | None = None
    description: str | None = None
    developer: str | None = None
    publisher: str | None = None
    release_date: str | None = None
    platform_id: int | None = None
    platform_name: str | None = None          # somente leitura (JOIN)
    launch_args: str | None = None
    working_dir: str | None = None
    run_as_admin: bool = False
    monitor_process: str | None = None
    install_dir: str | None = None
    cover_path: str | None = None
    background_path: str | None = None
    icon_path: str | None = None
    source: str = "manual"
    external_id: str | None = None
    install_status: str = "unknown"
    is_favorite: bool = False
    is_hidden: bool = False
    rating: int | None = None
    notes: str | None = None
    playtime_seconds: int = 0
    play_count: int = 0
    last_played_at: str | None = None
    added_at: str | None = None
    updated_at: str | None = None
    path_checked_at: str | None = None
    genres: list[str] = field(default_factory=list)
    category_ids: list[int] = field(default_factory=list)
    pinned_order: int | None = None           # fixado no topo (ordem da fixação); None = não fixado

    @property
    def is_pinned(self) -> bool:
        return self.pinned_order is not None


@dataclass
class Category:
    name: str
    id: int | None = None
    color: str | None = None
    icon: str | None = None
    sort_order: int = 0
    game_count: int = 0


@dataclass
class Platform:
    name: str
    kind: str
    id: int | None = None
    executable: str | None = None
    args_template: str | None = None
    working_dir: str | None = None
    icon_path: str | None = None
    is_builtin: bool = False
    enabled: bool = True
    game_count: int = 0
    extensions: str | None = None             # ".sfc .smc" (emuladores e players)
    preset: str | None = None                 # predefinição usada na configuração


@dataclass
class GameQuery:
    text: str = ""
    platform_id: int | None = None
    category_id: int | None = None
    genre: str | None = None
    view: str = "all"        # all | favorites | installed | missing | hidden | never_played
    sort: str = "title"      # ver SORT_OPTIONS
    limit: int | None = None
    pinned_first: bool = False   # fixados antes dos demais (biblioteca)
    # Instalações e instâncias do Minecraft ficam só na página Minecraft; a
    # biblioteca principal (e Início, bandeja) mostra apenas os demais jogos.
    include_minecraft: bool = False


# Origens exibidas só na página Minecraft (mesmos valores de integrations.minecraft.SOURCES).
MINECRAFT_SOURCES: tuple[str, ...] = ("minecraft_java", "minecraft_bedrock", "curseforge", "modrinth")
_MC_SQL_LIST = ", ".join(f"'{s}'" for s in MINECRAFT_SOURCES)
# Condição SQL "não é do Minecraft" (para a tabela games com o apelido indicado).
def not_minecraft_sql(alias: str = "g") -> str:
    return f"{alias}.source NOT IN ({_MC_SQL_LIST})"


SORT_OPTIONS: dict[str, str] = {
    "title": "Nome (A–Z)",
    "title_desc": "Nome (Z–A)",
    "added": "Adicionados recentemente",
    "last_played": "Jogados recentemente",
    "playtime": "Mais jogados",
    "release": "Lançamento (mais novos)",
}

VIEW_OPTIONS: dict[str, str] = {
    "all": "Todos os jogos",
    "favorites": "Favoritos",
    "installed": "Disponíveis",
    "missing": "Caminho inválido ou desinstalado",
    "never_played": "Nunca jogados",
    "hidden": "Ocultos",
}
