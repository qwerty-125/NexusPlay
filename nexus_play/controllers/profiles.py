"""Perfis de controle: zonas mortas, inversão, vibração e mapeamento de
botões; associação a jogos e a controles; exportação para o RetroArch.

Limitação (PLANEJAMENTO §6.4): os perfis valem para a navegação do Nexus
Play e para emuladores que leem o arquivo exportado. Não alteram o
controle para outros jogos (isso exigiria um driver virtual).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from nexus_play.controllers.inputs import (
    BUTTONS, CONTROLLER_TYPES, MAPPABLE, NONE_TARGET, STICK_AXES, TRIGGERS, Device, InputState,
)
from nexus_play.data.database import Database, utc_now_iso

PROFILE_TYPES = ("any",) + CONTROLLER_TYPES
MAX_DEADZONE = 0.9
NAME_MAX = 60


class ProfileError(ValueError):
    """Dados de perfil inválidos (mensagem pronta para o usuário)."""


@dataclass
class Profile:
    name: str = ""
    controller_type: str = "any"
    deadzone_left: float = 0.15
    deadzone_right: float = 0.15
    trigger_threshold: float = 0.10
    invert_y: bool = False          # eixo vertical do analógico direito
    vibration: bool = True          # vibração de confirmação no Nexus Play
    mappings: dict[str, str] = field(default_factory=dict)   # origem -> destino (só o que muda)
    id: int | None = None

    def target(self, source: str) -> str:
        return self.mappings.get(source, source)

    def changed_mappings(self) -> dict[str, str]:
        return {s: t for s, t in self.mappings.items() if s != t}


DEFAULT_PROFILE = Profile(name="Padrão")


# ------------------------------------------------------------------ validação
def clean_name(name: str) -> str:
    return " ".join((name or "").split())


def validate(profile: Profile) -> Profile:
    """Confere e normaliza o perfil. Levanta ``ProfileError``."""
    name = clean_name(profile.name)
    if not name:
        raise ProfileError("Informe o nome do perfil.")
    if len(name) > NAME_MAX:
        raise ProfileError(f"O nome do perfil pode ter até {NAME_MAX} caracteres.")
    if profile.controller_type not in PROFILE_TYPES:
        raise ProfileError("Tipo de controle inválido.")
    for label, value in (("Zona morta do analógico esquerdo", profile.deadzone_left),
                         ("Zona morta do analógico direito", profile.deadzone_right),
                         ("Sensibilidade dos gatilhos", profile.trigger_threshold)):
        if not isinstance(value, (int, float)) or math.isnan(value) or not 0 <= value <= MAX_DEADZONE:
            raise ProfileError(f"{label}: use um valor entre 0% e {int(MAX_DEADZONE * 100)}%.")
    mappings: dict[str, str] = {}
    for source, target in profile.mappings.items():
        if source not in MAPPABLE:
            raise ProfileError(f"Entrada desconhecida: {source}")
        if target != NONE_TARGET and target not in MAPPABLE:
            raise ProfileError(f"Ação desconhecida para {source}: {target}")
        if source != target:
            mappings[source] = target
    return Profile(name=name, controller_type=profile.controller_type,
                   deadzone_left=round(float(profile.deadzone_left), 3),
                   deadzone_right=round(float(profile.deadzone_right), 3),
                   trigger_threshold=round(float(profile.trigger_threshold), 3),
                   invert_y=bool(profile.invert_y), vibration=bool(profile.vibration),
                   mappings=mappings, id=profile.id)


# --------------------------------------------------------------- processamento
def apply_deadzone(x: float, y: float, deadzone: float) -> tuple[float, float]:
    """Zona morta radial: abaixo dela vale 0; acima, reescala para 0..1
    (sem "salto" ao sair da zona)."""
    magnitude = math.hypot(x, y)
    if magnitude <= deadzone or magnitude == 0:
        return 0.0, 0.0
    scaled = min(1.0, (magnitude - deadzone) / (1.0 - deadzone)) if deadzone < 1 else 0.0
    return x / magnitude * scaled, y / magnitude * scaled


def physical_sources(state: InputState, profile: Profile) -> set[str]:
    """Entradas físicas acionadas (gatilhos contam acima da sensibilidade)."""
    pressed = set(state.buttons)
    for trig in TRIGGERS:
        if state.axes.get(trig, 0.0) > profile.trigger_threshold:
            pressed.add(trig)
    return pressed


def process(state: InputState, profile: Profile) -> InputState:
    """Leitura física -> leitura "virtual" depois do perfil."""
    pressed = physical_sources(state, profile)
    buttons: set[str] = set()
    for source in pressed:
        target = source if source == "guide" else profile.target(source)
        if target != NONE_TARGET:
            buttons.add(target)
    lx, ly = apply_deadzone(state.axes.get("leftx", 0.0), state.axes.get("lefty", 0.0), profile.deadzone_left)
    rx, ry = apply_deadzone(state.axes.get("rightx", 0.0), state.axes.get("righty", 0.0), profile.deadzone_right)
    if profile.invert_y:
        ry = -ry
    axes = {"leftx": lx, "lefty": ly, "rightx": rx, "righty": ry}
    for trig in TRIGGERS:
        if trig in buttons:
            identity = trig in pressed and profile.target(trig) == trig
            axes[trig] = state.axes.get(trig, 1.0) if identity else 1.0
        else:
            axes[trig] = 0.0
    return InputState(buttons=buttons, axes=axes)


# ------------------------------------------------------------------- RetroArch
# Posição no layout padrão -> botão do RetroPad (o RetroPad segue o layout do
# Super Nintendo: B embaixo, A à direita, Y à esquerda, X em cima).
STANDARD_TO_RETROPAD = {
    "a": "b", "b": "a", "x": "y", "y": "x", "back": "select", "start": "start",
    "dpup": "up", "dpdown": "down", "dpleft": "left", "dpright": "right",
    "leftshoulder": "l", "rightshoulder": "r", "lefttrigger": "l2", "righttrigger": "r2",
    "leftstick": "l3", "rightstick": "r3",
}
# Ids RETRO_DEVICE_ID_JOYPAD_* da libretro.
RETROPAD_IDS = {
    "b": 0, "y": 1, "select": 2, "start": 3, "up": 4, "down": 5, "left": 6, "right": 7,
    "a": 8, "x": 9, "l": 10, "r": 11, "l2": 12, "r2": 13, "l3": 14, "r3": 15,
}
RETROARCH_UNMAPPED = -1
assert set(STANDARD_TO_RETROPAD) == set(MAPPABLE)


def export_retroarch_remap(profile: Profile, player: int = 1) -> str:
    """Arquivo de remapeamento do RetroArch (.rmp) com os botões do perfil.

    O remapeamento atua sobre o RetroPad, então funciona com qualquer driver
    de controle do RetroArch. Zonas mortas e inversão não fazem parte desse
    arquivo (o RetroArch as configura no próprio menu)."""
    if not 1 <= player <= 16:
        raise ProfileError("Jogador inválido (1 a 16).")
    lines = [
        f"# Remapeamento exportado pelo Nexus Play — perfil “{profile.name}”",
        "# Carregue no RetroArch: Menu rápido → Controles → Gerenciar arquivos de remapeamento.",
        f'input_libretro_device_p{player} = "1"',
        f'input_remap_port_p{player} = "{player - 1}"',
    ]
    for source in MAPPABLE:
        retro_source = STANDARD_TO_RETROPAD[source]
        target = profile.target(source)
        value = RETROARCH_UNMAPPED if target == NONE_TARGET else RETROPAD_IDS[STANDARD_TO_RETROPAD[target]]
        lines.append(f'input_player{player}_btn_{retro_source} = "{value}"')
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------- repositório
def _row(r, mappings: dict[str, str]) -> Profile:
    return Profile(
        id=r["id"], name=r["name"], controller_type=r["controller_type"],
        deadzone_left=r["deadzone_left"], deadzone_right=r["deadzone_right"],
        trigger_threshold=r["trigger_threshold"], invert_y=bool(r["invert_y"]),
        vibration=bool(r["vibration"]), mappings=mappings,
    )


@dataclass
class KnownController:
    guid: str
    name: str
    controller_type: str
    last_seen_at: str
    default_profile_id: int | None


class ProfileRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def _mappings(self, profile_id: int) -> dict[str, str]:
        rows = self.db.query_all(
            "SELECT source_input, target_action FROM controller_mappings WHERE profile_id = ?", (profile_id,))
        return {r["source_input"]: r["target_action"] for r in rows
                if r["source_input"] in MAPPABLE and (r["target_action"] in MAPPABLE
                                                       or r["target_action"] == NONE_TARGET)}

    def list(self) -> list[Profile]:
        rows = self.db.query_all("SELECT * FROM controller_profiles ORDER BY name COLLATE NOCASE")
        return [_row(r, self._mappings(r["id"])) for r in rows]

    def get(self, profile_id: int | None) -> Profile | None:
        if profile_id is None:
            return None
        r = self.db.query_one("SELECT * FROM controller_profiles WHERE id = ?", (profile_id,))
        return _row(r, self._mappings(r["id"])) if r else None

    def get_by_name(self, name: str) -> Profile | None:
        r = self.db.query_one("SELECT * FROM controller_profiles WHERE name = ? COLLATE NOCASE",
                              (clean_name(name),))
        return _row(r, self._mappings(r["id"])) if r else None

    def save(self, profile: Profile) -> Profile:
        p = validate(profile)
        other = self.get_by_name(p.name)
        if other is not None and other.id != p.id:
            raise ProfileError(f"Já existe um perfil chamado “{p.name}”.")
        now = utc_now_iso()
        values = (p.name, p.controller_type, p.deadzone_left, p.deadzone_right, p.trigger_threshold,
                  int(p.invert_y), int(p.vibration))
        with self.db.transaction() as conn:
            if p.id is None:
                cur = conn.execute(
                    "INSERT INTO controller_profiles (name, controller_type, deadzone_left, deadzone_right, "
                    "trigger_threshold, invert_y, vibration, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (*values, now, now))
                profile_id = int(cur.lastrowid)
            else:
                cur = conn.execute(
                    "UPDATE controller_profiles SET name = ?, controller_type = ?, deadzone_left = ?, "
                    "deadzone_right = ?, trigger_threshold = ?, invert_y = ?, vibration = ?, updated_at = ? "
                    "WHERE id = ?", (*values, now, p.id))
                if cur.rowcount == 0:
                    raise ProfileError("Este perfil não existe mais.")
                profile_id = p.id
                conn.execute("DELETE FROM controller_mappings WHERE profile_id = ?", (profile_id,))
            conn.executemany(
                "INSERT INTO controller_mappings (profile_id, source_input, target_action) VALUES (?, ?, ?)",
                [(profile_id, s, t) for s, t in sorted(p.mappings.items())])
        return self.get(profile_id)  # type: ignore[return-value]

    def delete(self, profile_id: int) -> None:
        """Remove o perfil. Jogos e controles associados voltam ao padrão
        (as chaves estrangeiras cuidam disso)."""
        self.db.execute("DELETE FROM controller_profiles WHERE id = ?", (profile_id,))

    def usage(self, profile_id: int) -> tuple[int, int]:
        """(jogos, controles) que usam o perfil."""
        games = self.db.query_one(
            "SELECT COUNT(*) AS n FROM game_controller_profiles WHERE profile_id = ?", (profile_id,))["n"]
        pads = self.db.query_one(
            "SELECT COUNT(*) AS n FROM known_controllers WHERE default_profile_id = ?", (profile_id,))["n"]
        return games, pads

    # ------------------------------------------------------------ por jogo
    def game_profile(self, game_id: int) -> Profile | None:
        r = self.db.query_one("SELECT profile_id FROM game_controller_profiles WHERE game_id = ?", (game_id,))
        return self.get(r["profile_id"]) if r else None

    def set_game_profile(self, game_id: int, profile_id: int | None) -> None:
        if profile_id is None:
            self.db.execute("DELETE FROM game_controller_profiles WHERE game_id = ?", (game_id,))
            return
        if self.get(profile_id) is None:
            raise ProfileError("Este perfil não existe mais.")
        self.db.execute(
            "INSERT INTO game_controller_profiles (game_id, profile_id) VALUES (?, ?) "
            "ON CONFLICT(game_id) DO UPDATE SET profile_id = excluded.profile_id", (game_id, profile_id))

    # ------------------------------------------------------------ por controle
    def remember(self, device: Device) -> None:
        if not device.guid:
            return
        self.db.execute_untracked(
            "INSERT INTO known_controllers (guid, name, controller_type, last_seen_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(guid) DO UPDATE SET name = excluded.name, controller_type = excluded.controller_type, "
            "last_seen_at = excluded.last_seen_at",
            (device.guid, device.name, device.controller_type, utc_now_iso()))

    def known(self, guid: str) -> KnownController | None:
        r = self.db.query_one("SELECT * FROM known_controllers WHERE guid = ?", (guid,))
        if r is None:
            return None
        return KnownController(r["guid"], r["name"], r["controller_type"], r["last_seen_at"],
                               r["default_profile_id"])

    def controller_profile(self, guid: str) -> Profile | None:
        known = self.known(guid)
        return self.get(known.default_profile_id) if known and known.default_profile_id else None

    def set_controller_profile(self, device: Device, profile_id: int | None) -> None:
        if profile_id is not None and self.get(profile_id) is None:
            raise ProfileError("Este perfil não existe mais.")
        self.remember(device)
        self.db.execute("UPDATE known_controllers SET default_profile_id = ? WHERE guid = ?",
                        (profile_id, device.guid))


def describe_mappings(profile: Profile, controller_type: str = "generic") -> list[str]:
    """Trocas de botões em texto ("A → B")."""
    from nexus_play.controllers.inputs import input_label
    kind = controller_type if controller_type != "any" else (
        profile.controller_type if profile.controller_type != "any" else "generic")
    return [f"{input_label(s, kind)} → {input_label(t, kind)}"
            for s, t in sorted(profile.changed_mappings().items(), key=lambda kv: MAPPABLE.index(kv[0]))]


__all__ = [
    "BUTTONS", "STICK_AXES", "DEFAULT_PROFILE", "Profile", "ProfileError", "ProfileRepository",
    "apply_deadzone", "describe_mappings", "export_retroarch_remap", "process", "validate",
]
