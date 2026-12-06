import os
import sys
from pathlib import Path

import pytest

# Executa os testes de interface sem abrir janelas reais.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nexus_play.core.context import AppContext  # noqa: E402
from nexus_play.data.database import Database  # noqa: E402
from nexus_play.paths import AppPaths  # noqa: E402


@pytest.fixture
def app_paths(tmp_path: Path) -> AppPaths:
    return AppPaths(tmp_path / "dados").ensure()


@pytest.fixture
def database(app_paths: AppPaths):
    db = Database(app_paths.database, app_paths.backups).open()
    db.migrate()
    yield db
    db.close()


@pytest.fixture
def context(app_paths: AppPaths, database: Database) -> AppContext:
    return AppContext.create(app_paths, database)


@pytest.fixture(autouse=True)
def no_real_flashpoint(monkeypatch):
    """Os testes não usam o Flashpoint instalado neste computador (exceto os
    marcados explicitamente), para serem previsíveis."""
    from nexus_play.integrations import flashpoint

    monkeypatch.setattr(flashpoint, "protocol_command", lambda: None)
    monkeypatch.setattr(flashpoint, "candidate_roots", lambda command=None: [])


@pytest.fixture(autouse=True)
def no_real_emulators(monkeypatch):
    """A procura de emuladores instalados não olha este computador nos testes."""
    from nexus_play.core import emulators

    monkeypatch.setattr(emulators, "detect_installed", lambda: {})
    monkeypatch.setattr(emulators, "find_installed", lambda preset: None)


TEST_REGISTRY_ROOT = r"Software\NexusPlayTests"


@pytest.fixture(autouse=True)
def isolated_startup_registry(monkeypatch):
    """"Iniciar com o Windows" usa uma chave própria dos testes no registro,
    nunca a chave Run real do usuário; a chave é apagada ao final."""
    import uuid

    from nexus_play.integrations import windows
    from nexus_play.ui.pages import settings as settings_page

    base = rf"{TEST_REGISTRY_ROOT}\{uuid.uuid4().hex}"
    registry = windows.StartupRegistry(rf"{base}\Run", rf"{base}\StartupApproved", "Nexus Play Teste")
    monkeypatch.setattr(settings_page, "make_startup_registry", lambda: registry)
    yield registry
    if sys.platform == "win32":
        import winreg

        def delete_tree(root, path):
            try:
                with winreg.OpenKey(root, path, 0, winreg.KEY_ALL_ACCESS) as key:
                    while True:
                        try:
                            child = winreg.EnumKey(key, 0)
                        except OSError:
                            break
                        delete_tree(root, rf"{path}\{child}")
                winreg.DeleteKey(root, path)
            except OSError:
                pass

        delete_tree(winreg.HKEY_CURRENT_USER, base)
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, TEST_REGISTRY_ROOT)  # só se estiver vazia
        except OSError:
            pass


@pytest.fixture(autouse=True)
def no_real_controllers(monkeypatch):
    """Os testes nunca leem os controles deste computador: o serviço usa um
    controle simulado vazio."""
    from nexus_play.controllers import service
    from nexus_play.controllers.backends import SimulatedBackend

    monkeypatch.setattr(service, "default_backends", lambda **_kw: [SimulatedBackend()])


@pytest.fixture(autouse=True)
def no_real_minecraft(monkeypatch, tmp_path_factory):
    """Os testes nunca leem o Minecraft, o CurseForge ou o Modrinth deste
    computador: por padrão, nenhuma plataforma está instalada."""
    from nexus_play.integrations import minecraft as mc

    empty = tmp_path_factory.mktemp("sem-minecraft")
    monkeypatch.setattr(mc, "find_package", lambda name, publisher: None)
    monkeypatch.setattr(mc, "protocol_command", lambda scheme: None)
    monkeypatch.setattr(mc, "_uninstall_location", lambda name: None)
    monkeypatch.setattr(mc, "default_work_dir", lambda: empty / ".minecraft")
    monkeypatch.setattr(mc, "curseforge_root", lambda: empty / "curseforge")
    monkeypatch.setattr(mc, "modrinth_data_dir", lambda: None)
    monkeypatch.setattr(mc, "java_launcher_running", lambda: False)
    monkeypatch.setenv("ProgramFiles", str(empty))
    monkeypatch.setenv("ProgramFiles(x86)", str(empty))
