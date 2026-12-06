"""Vibração: resultado das tentativas e explicação das falhas.

Nunca se promete vibração que o driver não oferece, e nunca se mostra uma
recusa genérica: o motivo vem do que foi investigado (tipo e conexão do
controle, capacidade informada pelo driver, erro devolvido pelo SDL e o que
foi tentado em seguida).
"""

from __future__ import annotations

from dataclasses import dataclass

from nexus_play.controllers.inputs import Device

# Motores: o grande (esquerdo, vibração grave) e o pequeno (direito, vibração aguda).
STRONG = "strong"
WEAK = "weak"
BOTH = "both"


@dataclass(frozen=True)
class RumbleResult:
    ok: bool
    method: str = ""            # SDL2 | XInput | Simulado
    reason: str = ""            # explicação em português quando falhou
    detail: str = ""            # detalhe técnico (erro do SDL etc.), para o log e o "Ver detalhes"
    offer_extended: bool = False  # o modo estendido do PlayStation via Bluetooth resolveria

    def __bool__(self) -> bool:
        return self.ok


def motor_levels(motor: str, intensity: float) -> tuple[float, float]:
    """(grave, agudo) em 0..1 para o motor pedido e a intensidade (0..1)."""
    level = max(0.0, min(1.0, float(intensity)))
    if motor == STRONG:
        return level, 0.0
    if motor == WEAK:
        return 0.0, level
    return level, level


def support_text(device: Device) -> str:
    """Frase curta sobre o suporte à vibração, para a lista de controles."""
    if device.rumble_state == "yes":
        return "Vibração disponível"
    if device.rumble_state == "no":
        return "Sem vibração"
    return "Vibração não confirmada"


def explain_unsupported(device: Device, *, error: str = "", extended_enabled: bool = False,
                        tried_xinput: bool = False) -> tuple[str, bool]:
    """Explica por que o controle não vibra. Retorna (texto, oferecer_modo_estendido)."""
    kind, conn = device.controller_type, device.connection
    detail = f" (resposta do driver: {error})" if error else ""
    if kind == "playstation" and conn == "bluetooth":
        if extended_enabled:
            return ("O modo estendido para controles PlayStation via Bluetooth está ativado, mas o controle ainda "
                    "não aceitou a vibração. Desligue o controle, ligue-o de novo e abra o teste outra vez; se "
                    "continuar, conecte-o por cabo USB." + detail, False)
        return ("Este controle PlayStation está conectado por Bluetooth. Nesse modo o Windows o apresenta como um "
                "controle simples e o SDL2 (biblioteca usada pelo Nexus Play) não envia vibração. O modo que "
                "libera a vibração por Bluetooth altera o controle para outros programas até ele ser desligado e "
                "religado, por isso não é ativado automaticamente. Conecte o controle por cabo USB ou ative o "
                "modo estendido abaixo." + detail, True)
    if kind == "playstation":
        return ("O controle PlayStation foi encontrado, mas o driver recusou o comando de vibração" + detail +
                ". Confira se outro programa (Steam, DS4Windows, PlayStation Accessories) está usando o controle "
                "e feche-o.", False)
    if kind == "xbox":
        extra = " O XInput direto também foi tentado e não funcionou." if tried_xinput else ""
        return ("O driver deste controle Xbox recusou o comando de vibração" + detail + "." + extra +
                " Verifique se outro programa está usando o controle e se ele está conectado por cabo, adaptador "
                "sem fio ou Bluetooth com o driver do Windows atualizado.", False)
    if kind == "switch":
        return ("Controles Nintendo Switch só vibram pelo Nexus Play quando o driver HIDAPI do SDL2 os reconhece; "
                "este foi lido de outra forma" + detail + ".", False)
    return ("Este controle não informa motores de vibração ao Windows" + detail + ". Controles genéricos costumam "
            "não ter vibração ou usar um protocolo próprio que o SDL2 e o XInput não conhecem.", False)


def not_connected() -> RumbleResult:
    return RumbleResult(False, reason="O controle não está mais conectado.")


def unavailable_reason(device: Device) -> str:
    """Texto para o controle que o driver diz não ter vibração (não tentamos prometer)."""
    reason, _ = explain_unsupported(device, error="")
    return device.rumble_note or reason
