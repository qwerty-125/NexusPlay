"""Etapa 7 (vibração e modo de teste) — SDL2 real, em outro processo.

Cria controles virtuais do próprio SDL (existem só dentro do processo da sonda) e confere,
com a DLL real, a detecção, a leitura e a vibração de ponta a ponta. Nenhum controle físico
é acionado, e o SDL nunca é iniciado dentro do processo do pytest."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PROBE = Path(__file__).with_name("sdl_probe.py")


def run_probe(mode: str) -> dict:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    proc = subprocess.run([sys.executable, str(PROBE), mode], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=90, env=env)
    assert proc.returncode == 0, proc.stderr[-2000:]
    lines = [line for line in proc.stdout.splitlines() if line.startswith("{")]
    assert lines, proc.stdout[-2000:] + proc.stderr[-2000:]
    return json.loads(lines[-1])


@pytest.fixture(scope="module")
def virtual():
    data = run_probe("virtual")
    if "skip" in data:
        pytest.skip(data["skip"])
    return data


def test_virtual_controllers_are_detected(virtual):
    assert virtual["found"] == ["Virtual Xbox com vibracao", "Virtual generico sem vibracao"]
    assert virtual["xbox"] == [True, "xbox", "yes"]          # layout padrão, identificado pelo fabricante


def test_rumble_reaches_the_driver_with_the_right_motors(virtual):
    ok, method, calls = virtual["both"]
    assert ok and method == "SDL2"
    assert calls == [[32768, 16384]]              # grave 50%, agudo 25% (16 bits)
    assert virtual["strong"] == [[65535, 0]]      # forte = motor grande (grave)
    assert virtual["weak"] == [[0, 65535]]        # fraca = motor pequeno (agudo)
    assert virtual["stop"] == [[0, 0]]            # parar chega ao driver


def test_controller_without_rumble_is_reported_with_the_real_reason(virtual):
    _mapped, state, note = virtual["generic"]
    assert state == "no" and "não informa motores" in note
    ok, detail, reason, offer = virtual["refused"]
    assert not ok and not offer
    assert "That operation is not supported" in detail          # erro verdadeiro do SDL
    assert detail in reason and "não informa motores" in reason


def test_real_sdl_reads_buttons_triggers_and_sticks(virtual):
    buttons, trigger, stick = virtual["state"]
    assert buttons == ["a"] and trigger == 1.0 and stick == -1.0


def test_sdl_options_do_not_leak_into_the_environment(virtual):
    assert virtual["hints"] == ["dummy", "1"]
    assert virtual["env_leak"] == []


def test_extended_mode_hints_are_off_by_default():
    hints = run_probe("hints")
    assert hints["False"] == [None, None]           # nada é alterado nos controles por padrão
    assert hints["True"] == ["1", "1"]              # só quando o usuário liga o modo estendido
