import subprocess
import sys
import uuid
from pathlib import Path

from nexus_play.single_instance import SingleInstance

ROOT = Path(__file__).resolve().parent.parent

SECOND_INSTANCE = """
import sys
from PySide6.QtCore import QCoreApplication
from nexus_play.single_instance import SingleInstance
app = QCoreApplication([])
sys.exit(0 if SingleInstance(sys.argv[1]).acquire() is False else 3)
"""


def test_second_process_is_refused_and_notifies(qtbot, qapp):
    name = f"NexusPlayTest-{uuid.uuid4().hex[:8]}"
    first = SingleInstance(name)
    assert first.acquire() is True
    received = []
    first.message_received.connect(received.append)

    proc = subprocess.Popen([sys.executable, "-c", SECOND_INSTANCE, name], cwd=ROOT)
    qtbot.waitUntil(lambda: proc.poll() is not None, timeout=15000)
    assert proc.returncode == 0, "a segunda instância deveria ter sido recusada"
    qtbot.waitUntil(lambda: received == ["activate"], timeout=3000)
    first.release()


def test_acquire_after_release(qapp):
    name = f"NexusPlayTest-{uuid.uuid4().hex[:8]}"
    first = SingleInstance(name)
    assert first.acquire() is True
    first.release()
    again = SingleInstance(name)
    assert again.acquire() is True
    again.release()
