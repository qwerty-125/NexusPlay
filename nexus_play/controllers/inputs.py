"""Entradas padronizadas de um controle e identificação do modelo.

Os nomes seguem o layout "gamecontroller" do SDL2 (posição física, não
rótulo): ``a`` é o botão de baixo (A no Xbox, ✕ no PlayStation, B no
Switch), ``b`` o da direita, ``x`` o da esquerda e ``y`` o de cima.
"""

from __future__ import annotations

from dataclasses import dataclass, field

BUTTONS = (
    "a", "b", "x", "y", "back", "guide", "start", "leftstick", "rightstick",
    "leftshoulder", "rightshoulder", "dpup", "dpdown", "dpleft", "dpright",
)
TRIGGERS = ("lefttrigger", "righttrigger")
STICK_AXES = ("leftx", "lefty", "rightx", "righty")
AXES = STICK_AXES + TRIGGERS

# Entradas que podem ser remapeadas (o botão central é reservado pelo Windows/Steam).
MAPPABLE = tuple(b for b in BUTTONS if b != "guide") + TRIGGERS
NONE_TARGET = "none"

CONTROLLER_TYPES = ("xbox", "playstation", "switch", "generic")
TYPE_LABELS = {
    "xbox": "Xbox", "playstation": "PlayStation", "switch": "Nintendo Switch",
    "generic": "Genérico", "any": "Qualquer controle",
}

_COMMON = {
    "dpup": "Direcional ↑", "dpdown": "Direcional ↓", "dpleft": "Direcional ←", "dpright": "Direcional →",
    "leftx": "Analógico esquerdo (horizontal)", "lefty": "Analógico esquerdo (vertical)",
    "rightx": "Analógico direito (horizontal)", "righty": "Analógico direito (vertical)",
}
_LABELS = {
    "xbox": {
        "a": "A", "b": "B", "x": "X", "y": "Y", "back": "View", "guide": "Xbox", "start": "Menu",
        "leftstick": "LS (clique)", "rightstick": "RS (clique)", "leftshoulder": "LB", "rightshoulder": "RB",
        "lefttrigger": "LT", "righttrigger": "RT",
    },
    "playstation": {
        "a": "✕ Cruz", "b": "○ Círculo", "x": "□ Quadrado", "y": "△ Triângulo", "back": "Share/Create",
        "guide": "PS", "start": "Options", "leftstick": "L3", "rightstick": "R3", "leftshoulder": "L1",
        "rightshoulder": "R1", "lefttrigger": "L2", "righttrigger": "R2",
    },
    "switch": {
        "a": "B", "b": "A", "x": "Y", "y": "X", "back": "−", "guide": "Home", "start": "+",
        "leftstick": "Analógico esq. (clique)", "rightstick": "Analógico dir. (clique)",
        "leftshoulder": "L", "rightshoulder": "R", "lefttrigger": "ZL", "righttrigger": "ZR",
    },
    "generic": {
        "a": "Botão de baixo", "b": "Botão da direita", "x": "Botão da esquerda", "y": "Botão de cima",
        "back": "Select/Back", "guide": "Botão central", "start": "Start", "leftstick": "Analógico esq. (clique)",
        "rightstick": "Analógico dir. (clique)", "leftshoulder": "Ombro esquerdo", "rightshoulder": "Ombro direito",
        "lefttrigger": "Gatilho esquerdo", "righttrigger": "Gatilho direito",
    },
}

# Fabricantes (USB vendor id) usados para reconhecer o modelo.
_VENDORS = {0x045E: "xbox", 0x054C: "playstation", 0x057E: "switch"}
_NAME_HINTS = (
    ("xbox", ("xbox", "xinput", "x-box")),
    ("playstation", ("playstation", "dualshock", "dualsense", "ps4", "ps5", "ps3", "wireless controller")),
    ("switch", ("switch", "joy-con", "nintendo", "pro controller")),
)


def input_label(name: str, controller_type: str = "generic") -> str:
    """Nome amigável de uma entrada (``none`` = desativado)."""
    if name == NONE_TARGET:
        return "Desativado"
    labels = _LABELS.get(controller_type, _LABELS["generic"])
    return labels.get(name) or _COMMON.get(name) or name


def parse_guid(guid: str) -> tuple[int | None, int | None]:
    """Fabricante e produto contidos no GUID do SDL2 (32 dígitos hex).

    Formato do SDL 2.0.5+: bytes 4-5 = vendor e 8-9 = product, little endian.
    GUIDs sem essa informação (ex.: dispositivos XInput antigos) retornam None.
    """
    text = (guid or "").strip().lower()
    if len(text) != 32:
        return None, None
    try:
        raw = bytes.fromhex(text)
    except ValueError:
        return None, None
    # Os bytes 2-3 e 6-7 são zero quando vendor/product estão presentes.
    if raw[2:4] != b"\x00\x00" or raw[6:8] != b"\x00\x00":
        return None, None
    vendor = int.from_bytes(raw[4:6], "little")
    product = int.from_bytes(raw[8:10], "little")
    return (vendor or None), (product or None)


def classify(name: str, guid: str = "") -> str:
    """Tipo do controle: xbox, playstation, switch ou generic."""
    vendor, _product = parse_guid(guid)
    if vendor in _VENDORS:
        return _VENDORS[vendor]
    lowered = (name or "").casefold()
    for kind, hints in _NAME_HINTS:
        if any(h in lowered for h in hints):
            return kind
    return "generic"


_BLUETOOTH_MARKERS = (
    "00001124-0000-1000-8000-00805f9b34fb",   # serviço HID clássico (DualShock 4, DualSense, Xbox BT)
    "00001812-0000-1000-8000-00805f9b34fb",   # HID sobre GATT (Bluetooth de baixa energia)
    "bthenum", "bthle", "bthhid",
)


def connection_from_path(path: str) -> str:
    """Forma de conexão pelo caminho HID do Windows: ``bluetooth``, ``usb`` ou ``""``.

    Controles Bluetooth têm o identificador do serviço HID Bluetooth no caminho; os
    demais caminhos ``hid#vid_…`` são de dispositivos USB (ou adaptadores USB)."""
    text = (path or "").casefold()
    if not text:
        return ""
    if any(marker in text for marker in _BLUETOOTH_MARKERS):
        return "bluetooth"
    if "hid#" in text or "usb" in text:
        return "usb"
    return ""


BATTERY_LABELS = {
    "empty": "Bateria vazia", "low": "Bateria fraca", "medium": "Bateria média", "full": "Bateria cheia",
    "wired": "Com fio", "max": "Com fio", "unknown": "",
}


@dataclass
class Device:
    """Controle conectado. ``mapped`` = reconhecido com o layout padrão;
    sem isso só os botões e eixos brutos podem ser testados."""
    instance_id: int
    name: str
    guid: str
    controller_type: str = "generic"
    mapped: bool = True
    # Vibração: "yes" (o driver informa que há motores), "no" (o driver informa que não há ou não
    # permite comandá-los; ``rumble_note`` explica) ou "unknown" (o protocolo não informa).
    rumble_state: str = "unknown"
    rumble_note: str = ""
    battery: str = "unknown"          # empty|low|medium|full|wired|max|unknown
    backend: str = "sdl"
    connection: str = ""              # bluetooth | usb | "" (desconhecida)
    path: str = ""                    # caminho do dispositivo no Windows (identifica o aparelho físico)
    raw_buttons: int = 0
    raw_axes: int = 0
    raw_hats: int = 0

    @property
    def has_rumble(self) -> bool:
        """Vale tentar vibrar? Só é falso quando o driver diz que não há suporte."""
        return self.rumble_state != "no"

    @property
    def connection_label(self) -> str:
        return {"bluetooth": "Bluetooth", "usb": "USB"}.get(self.connection, "")

    @property
    def type_label(self) -> str:
        return TYPE_LABELS.get(self.controller_type, "Genérico")

    @property
    def battery_label(self) -> str:
        return BATTERY_LABELS.get(self.battery, "")


@dataclass
class InputState:
    """Leitura instantânea. Eixos dos analógicos em -1..1 (para baixo = +1),
    gatilhos em 0..1. Para controles sem layout padrão, ``raw_*``."""
    buttons: set[str] = field(default_factory=set)
    axes: dict[str, float] = field(default_factory=dict)
    raw_buttons: list[bool] = field(default_factory=list)
    raw_axes: list[float] = field(default_factory=list)
    raw_hats: list[tuple[int, int]] = field(default_factory=list)

    def copy(self) -> "InputState":
        return InputState(set(self.buttons), dict(self.axes), list(self.raw_buttons),
                          list(self.raw_axes), list(self.raw_hats))
