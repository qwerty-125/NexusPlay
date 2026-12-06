"""Curations do Flashpoint (aba Curar): leitura, importação, abertura pelo
backend do Launcher (com um servidor WebSocket de teste) e interface."""

from __future__ import annotations

import base64
import hashlib
import json
import socket
import struct
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage

from nexus_play.core.launcher import CURATION_SOURCE, LaunchError, LaunchHandle, start_game
from nexus_play.core.models import Game
from nexus_play.core.sessions import SessionService
from nexus_play.core.validation import validate_game
from nexus_play.integrations import flashpoint as fp
from nexus_play.integrations import flashpoint_curations as fc
from tests.test_flashpoint import ID_A, make_flashpoint

META_OK = """Title: Hot Air
Alternate Titles: ""
Library: arcade
Series: Hot Air
Developer: Nitrome
Publisher: Nitrome
Play Mode: Single Player
Release Date: 2005-12-06
Languages: en
Tags: Nitrome; Arcade; Dodge
Platforms: Flash
Status: Playable
Application Path: FPSoftware\\Flash\\flashplayer_32_sa.exe
Launch Command: http://cdn.nitrome.com/games/hotair/hotair.swf
Game Notes: >-
  Nota da curadoria.
Original Description: Use your fan to blow a balloon.
UUID: 9c8896ab-fffb-4242-8916-3426fec5974e
Additional Applications:
  Alt:
    Heading: Alt
    Application Path: FPSoftware\\Flash\\flashplayer_32_sa.exe
    Launch Command: http://www.miniclip.com/hotair.swf
"""

FOLDER_OK = "02932ef8-e256-4492-9289-b39c3997c666"
FOLDER_EMPTY = "aaaa0000-0000-4000-8000-000000000000"     # sem conteúdo
FOLDER_NOMETA = "Minha curation manual"                     # sem meta.yaml
FOLDER_BADYAML = "bbbb0000-0000-4000-8000-000000000000"
FOLDER_PUBLISHED = "cccc0000-0000-4000-8000-000000000000"  # UUID igual a um jogo publicado


def _png(path: Path, color: str = "#aa3355") -> None:
    img = QImage(40, 40, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    img.save(str(path))


def add_curations(root: Path) -> Path:
    work = root / "Curations" / "Working"
    ok = work / FOLDER_OK
    (ok / "content" / "cdn.nitrome.com" / "games" / "hotair").mkdir(parents=True)
    (ok / "content" / "cdn.nitrome.com" / "games" / "hotair" / "hotair.swf").write_bytes(b"FWS")
    (ok / "meta.yaml").write_text(META_OK, encoding="utf-8")
    _png(ok / "logo.png")
    _png(ok / "ss.png", "#225577")
    empty = work / FOLDER_EMPTY
    (empty / "content").mkdir(parents=True)
    (empty / "meta.yaml").write_text("Title: Vazia\nApplication Path: FPSoftware\\Flash\\x.exe\n"
                                     "Launch Command: http://x/y.swf\nUUID: 1\n", encoding="utf-8")
    (work / FOLDER_NOMETA / "content").mkdir(parents=True)
    bad = work / FOLDER_BADYAML
    (bad / "content").mkdir(parents=True)
    (bad / "content" / "a.swf").write_bytes(b"x")
    (bad / "meta.yaml").write_text("Title: [quebrado\n  : :", encoding="utf-8")
    pub = work / FOLDER_PUBLISHED
    (pub / "content").mkdir(parents=True)
    (pub / "content" / "a.swf").write_bytes(b"x")
    (pub / "meta.yaml").write_text(f"Title: Alpha Publicada\nApplication Path: FPSoftware\\Flash\\x.exe\n"
                                   f"Launch Command: http://a/b.swf\nUUID: {ID_A}\n", encoding="utf-8")
    (root / "Curations" / "Exported").mkdir(parents=True)
    (root / "Curations" / "Exported" / "pacote.7z").write_bytes(b"7z")
    # Arquivos do Launcher usados pelo canal da aba Curar
    res = root / "Launcher" / "resources"
    res.mkdir(parents=True)
    (res / "app.asar").write_bytes(
        b'xx BackIn[BackIn["LAUNCH_CURATION"] = 1045] = "LAUNCH_CURATION"; '
        b'BackIn[BackIn["CURATE_GET_LIST"] = 1096] = "CURATE_GET_LIST"; '
        b'BackIn[BackIn["CURATE_SCAN_NEW_CURATIONS"] = 1108] = "CURATE_SCAN_NEW_CURATIONS"; yy')
    (root / "Launcher" / "secret.dat").write_text("segredo-de-teste", encoding="utf-8")
    return root


@pytest.fixture
def fproot(tmp_path):
    return add_curations(make_flashpoint(tmp_path / "Flashpoint"))


@pytest.fixture
def install(fproot):
    return fp.load_install(fproot, command="")


def snapshot_tree(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


# ------------------------------------------------------------------ leitura
def test_read_curations(install, fproot):
    before = snapshot_tree(fproot / "Curations")
    curations = {c.folder: c for c in fc.list_curations(install)}
    assert set(curations) == {FOLDER_OK, FOLDER_EMPTY, FOLDER_NOMETA, FOLDER_BADYAML, FOLDER_PUBLISHED}
    ok = curations[FOLDER_OK]
    assert (ok.title, ok.uuid, ok.platform, ok.developer, ok.year) == \
        ("Hot Air", "9c8896ab-fffb-4242-8916-3426fec5974e", "Flash", "Nitrome", "2005")
    assert ok.tags == ["Nitrome", "Arcade", "Dodge"] and ok.additional_apps == 1
    assert ok.notes == "Nota da curadoria." and ok.logo and ok.screenshot
    assert ok.launchable
    assert any("content" in p for p in curations[FOLDER_EMPTY].problems)
    assert any("meta.yaml" in p for p in curations[FOLDER_NOMETA].problems)
    assert curations[FOLDER_NOMETA].title == FOLDER_NOMETA
    assert any("meta.yaml" in p for p in curations[FOLDER_BADYAML].problems)
    assert fc.exported_count(install) == 1
    assert fc.get_curation(install, "..") is None and fc.get_curation(install, "nao-existe") is None
    assert snapshot_tree(fproot / "Curations") == before   # nada foi alterado


def test_protocol_secret_ports(install, fproot):
    proto = fc.read_protocol(install)
    assert (proto.launch_curation, proto.get_list, proto.scan_new) == (1045, 1096, 1108)
    assert fc.read_secret(install) == "segredo-de-teste"
    assert list(fc.back_ports(install))[:1] == [12001]
    (fproot / "Launcher" / "config.json").write_text(json.dumps({"backPortMin": 13000, "backPortMax": 13002}))
    assert list(fc.back_ports(install)) == [13000, 13001, 13002]
    (fproot / "Launcher" / "resources" / "app.asar").write_bytes(b"outra versao")
    fc._protocol_cache.clear()
    with pytest.raises(fp.FlashpointError, match="versão"):
        fc.read_protocol(install)


# ------------------------------------------- servidor WebSocket de teste
class FakeBackend:
    """Servidor WebSocket mínimo que imita o backend do Launcher."""

    def __init__(self, secret: str, curations: list[dict]) -> None:
        self.secret = secret
        self.curations = curations
        self.requests: list[dict] = []
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        self.running = True
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self) -> None:
        self.running = False
        self.sock.close()

    def _serve(self) -> None:
        while self.running:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    @staticmethod
    def _recv_exact(conn, n: int) -> bytes:
        data = b""
        while len(data) < n:
            chunk = conn.recv(n - len(data))
            if not chunk:
                raise ConnectionError
            data += chunk
        return data

    def _recv(self, conn) -> str | None:
        b1, b2 = self._recv_exact(conn, 2)
        if b1 & 0x0F == 8:
            return None
        length = b2 & 0x7F
        if length == 126:
            length = struct.unpack(">H", self._recv_exact(conn, 2))[0]
        elif length == 127:
            length = struct.unpack(">Q", self._recv_exact(conn, 8))[0]
        mask = self._recv_exact(conn, 4)
        payload = bytearray(self._recv_exact(conn, length))
        for i in range(length):
            payload[i] ^= mask[i % 4]
        return payload.decode("utf-8")

    @staticmethod
    def _send(conn, text: str) -> None:
        data = text.encode("utf-8")
        header = bytes([0x81])
        if len(data) < 126:
            header += bytes([len(data)])
        elif len(data) < 65536:
            header += bytes([126]) + struct.pack(">H", len(data))
        else:
            header += bytes([127]) + struct.pack(">Q", len(data))
        conn.sendall(header + data)

    def _client(self, conn) -> None:
        try:
            request = b""
            while b"\r\n\r\n" not in request:
                request += conn.recv(4096)
            key = next(line.split(":", 1)[1].strip() for line in request.decode().split("\r\n")
                       if line.lower().startswith("sec-websocket-key"))
            accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11")
                                                   .encode()).digest()).decode()
            conn.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
            if self._recv(conn) != self.secret:
                conn.close()
                return
            self._send(conn, "auth successful")
            while True:
                text = self._recv(conn)
                if text is None:
                    break
                msg = json.loads(text)
                self.requests.append(msg)
                # um aviso para todos os clientes chega antes da resposta
                self._send(conn, json.dumps({"type": 2000, "args": ["aviso"]}))
                if msg["type"] == 1096:
                    self._send(conn, json.dumps({"id": msg["id"], "result": self.curations}))
                elif msg["type"] == 1108:
                    self.curations.append({"folder": FOLDER_OK, "game": {"title": "Hot Air"}})
                    self._send(conn, json.dumps({"id": msg["id"]}))
                else:
                    self._send(conn, json.dumps({"id": msg["id"]}))
        except (OSError, ConnectionError, StopIteration):
            pass
        finally:
            conn.close()


def _point_to(fproot: Path, port: int) -> None:
    (fproot / "Launcher" / "config.json").write_text(json.dumps({"backPortMin": port, "backPortMax": port}))


def test_launch_curation_over_websocket(install, fproot):
    curation = {"folder": FOLDER_OK, "game": {"title": "Hot Air", "platforms": [{"name": "Flash"}]}}
    backend = FakeBackend("segredo-de-teste", [curation])
    try:
        _point_to(fproot, backend.port)
        fc.launch_curation(install, FOLDER_OK)
        types = [r["type"] for r in backend.requests]
        assert types == [1096, 1045]
        args = backend.requests[1]["args"][0]
        # Mesma mensagem do botão "Executar" da aba Curar
        assert args == {"curation": curation, "mad4fp": False, "symlinkCurationContent": True, "override": None}
    finally:
        backend.close()


def test_launch_curation_scans_new_folder(install, fproot):
    backend = FakeBackend("segredo-de-teste", [{"folder": "outra", "game": {}}])
    try:
        _point_to(fproot, backend.port)
        fc.launch_curation(install, FOLDER_OK)
        assert [r["type"] for r in backend.requests] == [1096, 1108, 1096, 1045]
    finally:
        backend.close()


def test_launch_curation_wrong_secret_starts_launcher_and_fails(install, fproot):
    backend = FakeBackend("outro-segredo", [])
    started = []
    try:
        _point_to(fproot, backend.port)
        with pytest.raises(fp.FlashpointError, match="não respondeu"):
            fc.launch_curation(install, FOLDER_OK, start_timeout=1.5, start_launcher=lambda: started.append(1))
        assert started == [1]
        assert backend.requests == []
    finally:
        backend.close()


def _closed_range(fproot: Path, port: int, width: int = 100) -> None:
    """Faixa de 100 portas como a do Flashpoint, com só uma delas aberta."""
    (fproot / "Launcher" / "config.json").write_text(
        json.dumps({"backPortMin": max(1024, port - 50), "backPortMax": max(1024, port - 50) + width - 1}))


def test_find_backend_is_fast_in_wide_port_range(install, fproot):
    """Regressão: no Windows cada porta fechada custa ~1 s; varrer as 100 portas
    do Launcher em sequência levava mais de 1 minuto."""
    import time

    backend = FakeBackend("segredo-de-teste", [])
    try:
        _closed_range(fproot, backend.port)
        assert backend.port in fc.listening_ports(fc.back_ports(install))
        start = time.monotonic()
        conn = fc.find_backend(install, "segredo-de-teste")
        assert conn is not None and time.monotonic() - start < 3
        conn.close()
    finally:
        backend.close()
    start = time.monotonic()
    assert fc.find_backend(install, "segredo-de-teste") is None   # Launcher fechado
    assert time.monotonic() - start < 3


def test_find_backend_fallback_probes_in_parallel(install, fproot, monkeypatch):
    import time

    backend = FakeBackend("segredo-de-teste", [])
    try:
        _closed_range(fproot, backend.port)
        monkeypatch.setattr(fc, "listening_ports", lambda ports: None)   # sem como listar as portas
        start = time.monotonic()
        conn = fc.find_backend(install, "segredo-de-teste")
        assert conn is not None and time.monotonic() - start < 10
        conn.close()
    finally:
        backend.close()


def test_launch_curation_waits_for_launcher_that_opens_late(install, fproot):
    """O jogo é pedido assim que o backend aparece, sem esperar além disso."""
    import time

    curation = {"folder": FOLDER_OK, "game": {}}
    (fproot / "Launcher" / "config.json").write_text(json.dumps({"backPortMin": 12500, "backPortMax": 12599}))
    late = {}

    def open_late():
        time.sleep(1.0)    # o Launcher demora 1 s para abrir e escutar
        backend = FakeBackend("segredo-de-teste", [curation])
        late["b"] = backend
        _point_to(fproot, backend.port)

    started = time.monotonic()
    try:
        fc.launch_curation(install, FOLDER_OK, start_timeout=20,
                           start_launcher=lambda: threading.Thread(target=open_late, daemon=True).start())
        assert time.monotonic() - started < 6
        assert [r["type"] for r in late["b"].requests] == [1096, 1045]
    finally:
        if "b" in late:
            late["b"].close()


def test_launch_curation_missing_folder(install):
    with pytest.raises(fp.FlashpointError, match="não está mais"):
        fc.launch_curation(install, "nao-existe")
    with pytest.raises(fp.FlashpointError):
        fc.launch_curation(install, "../x")


# --------------------------------------------------------- lançador/sessão
def _curation_game(key: str = FOLDER_OK) -> Game:
    return Game(title="Hot Air", launch_type="flashpoint", launch_target=key, source=CURATION_SOURCE,
                external_id=key)


def test_start_game_curation_validates_and_defers(install, fproot, monkeypatch):
    calls = []
    monkeypatch.setattr(fc, "launch_curation", lambda inst, key: calls.append(key))
    handle = start_game(_curation_game(), flashpoint=lambda: install)
    assert handle.pid is None and handle.background is not None
    assert handle.watch_dirs == (str(fproot / "FPSoftware"),)
    assert calls == []                      # nada é enviado antes de a sessão começar
    errors = []
    handle.background(errors.append)
    assert calls == [FOLDER_OK] and errors == []

    with pytest.raises(LaunchError, match="incompleta"):
        start_game(_curation_game(FOLDER_EMPTY), flashpoint=lambda: install)
    with pytest.raises(LaunchError) as info:
        start_game(_curation_game("sumiu"), flashpoint=lambda: install)
    assert info.value.missing_file
    with pytest.raises(LaunchError, match="não foi encontrado"):
        start_game(_curation_game(), flashpoint=lambda: None)


def test_background_error_reaches_ui_and_ends_wait(context, install, qtbot):
    def launch(game):
        def job(report):
            report("O Flashpoint Launcher não respondeu.")
        return LaunchHandle(pid=None, watch_dirs=(str(install.players_dir),), appear_timeout=300, background=job)

    svc = SessionService(context.db, context.library, context.settings, poll_interval=0.1,
                         snapshot_fn=lambda **kw: {}, launch_fn=launch)
    game = context.library.save_game(_curation_game())
    with qtbot.waitSignal(svc.launch_failed, timeout=3000) as blocker:
        assert svc.launch(game.id).tracked
    assert blocker.args == [game.id, "O Flashpoint Launcher não respondeu."]
    qtbot.waitUntil(lambda: not svc.is_running(game.id), timeout=3000)
    assert "não respondeu" in svc.errors(game.id)[0].message
    svc.shutdown()


def test_validation_of_curation_key():
    assert validate_game(_curation_game()).ok
    assert "launch_target" in validate_game(_curation_game("a/b")).errors


# ------------------------------------------------------------------ serviço
def test_service_add_curations(context, fproot):
    service = context.flashpoint
    service.set_path(str(fproot))
    service.add_games(service.catalog().get_many([ID_A]))   # já publicada e na biblioteca
    curations = service.curations()
    report = service.add_curations(curations)
    titles = sorted(g.title for g in report.added)
    assert titles == sorted(["Hot Air", "Vazia", FOLDER_NOMETA, FOLDER_BADYAML])
    assert report.skipped == 1                                # a publicada não é duplicada
    hot = context.library.get(service.curation_ids()[FOLDER_OK])
    assert hot.platform_name == "Flashpoint (curations)" and hot.source == CURATION_SOURCE
    assert hot.cover_path and hot.background_path and hot.install_status == "installed"
    assert hot.notes.startswith("Notas da curation") and "Arcade" in hot.genres
    again = service.add_curations(curations)
    assert again.added == [] and again.skipped == 5

    # curation removida da aba Curar -> "Não instalado"
    import shutil

    shutil.rmtree(fproot / "Curations" / "Working" / FOLDER_OK)
    statuses = service.install_statuses([hot])
    assert statuses[hot.id] == "not_installed"


# --------------------------------------------------------------- interface
@pytest.fixture
def window(qtbot, qapp, context):
    from nexus_play.ui.main_window import MainWindow
    from nexus_play.ui.theme import apply_theme

    apply_theme(qapp)
    context.settings.set("library.check_paths_on_startup", False)
    win = MainWindow(context)
    qtbot.addWidget(win)
    win.resize(1280, 820)
    win.show()
    yield win
    context.sessions.shutdown()
    context.flashpoint.close()


def test_dialog_curations_tab(qtbot, window, context, fproot):
    from nexus_play.ui.dialogs.flashpoint_dialog import COL_STATUS, SCOPE_CURATIONS, FlashpointDialog

    context.flashpoint.set_path(str(fproot))
    context.flashpoint.add_games(context.flashpoint.catalog().get_many([ID_A]))
    dialog = FlashpointDialog(context, window, scope=SCOPE_CURATIONS)
    qtbot.addWidget(dialog)
    dialog.wait_search()
    qtbot.waitUntil(lambda: len(dialog.results) == 5, timeout=5000)
    status = {c.folder: dialog.table.item(r, COL_STATUS).text() for r, c in enumerate(dialog.results)}
    assert status[FOLDER_OK] == "Disponível"
    assert status[FOLDER_EMPTY] == "Incompleta"
    assert status[FOLDER_PUBLISHED] == "Publicada (já na biblioteca)"
    assert dialog.source_combo.isHidden()

    dialog.search_edit.setText("hot")
    dialog.run_search()
    dialog.wait_search()
    qtbot.waitUntil(lambda: [c.folder for c in dialog.results] == [FOLDER_OK], timeout=5000)
    dialog.set_checked([FOLDER_OK])

    # trocar para a biblioteca principal mantém a seleção
    dialog.scope_tabs.setCurrentIndex(0)
    dialog.search_edit.setText("beta")
    dialog.run_search()
    dialog.wait_search()
    qtbot.waitUntil(lambda: [g.title for g in dialog.results] == ["Beta Blaster"], timeout=5000)
    dialog.set_checked([dialog.results[0].id])
    assert "2 jogos" in dialog.add_btn.text()
    assert dialog.add_selected()
    assert sorted(g.title for g in dialog.report.added) == ["Beta Blaster", "Hot Air"]


def test_platforms_page_shows_curations(qtbot, window, context, fproot):
    context.flashpoint.set_path(str(fproot))
    window.navigate("platforms")
    page = window.pages["platforms"]
    page.refresh()
    page._info_task.wait()
    qtbot.waitUntil(lambda: "5 curations" in page.curations_row.description_label.text(), timeout=5000)
    text = page.curations_row.description_label.text()
    assert "incompleta" in text and "1 exportada" in text
    assert page.add_curations_btn.isEnabled()


def test_details_for_curation(qtbot, window, context, fproot, monkeypatch):
    context.flashpoint.set_path(str(fproot))
    game = context.flashpoint.add_curations(
        [c for c in context.flashpoint.curations() if c.folder == FOLDER_OK]).added[0]
    window.show_game(game.id)
    page = window.pages["details"]
    texts = [a.text() for a in page.build_more_menu().actions()]
    assert "Abrir pasta da curation" in texts and "Abrir o Flashpoint" in texts
    opened = []
    import nexus_play.ui.desktop as desktop

    monkeypatch.setattr(desktop, "open_path", lambda path: opened.append(Path(path)) or True)
    page.open_curation_folder()
    assert opened == [fproot / "Curations" / "Working" / FOLDER_OK]


@pytest.mark.skipif(not Path("C:/Flashpoint/Curations/Working").is_dir(),
                    reason="Flashpoint com curations não instalado em C:\\Flashpoint")
def test_real_curations_read_only():
    install = fp.load_install("C:/Flashpoint")
    work = install.root / fc.WORKING
    mtimes = {p: p.stat().st_mtime for p in work.glob("*/meta.yaml")}
    curations = fc.list_curations(install)
    assert len(curations) == len([p for p in work.iterdir() if p.is_dir() and not p.name.startswith(".")])
    proto = fc.read_protocol(install)
    assert proto.launch_curation and proto.get_list
    assert {p: p.stat().st_mtime for p in work.glob("*/meta.yaml")} == mtimes
