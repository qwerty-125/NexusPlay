"""Lançamento de jogos, rastreamento de processos e sessões de jogo."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

from nexus_play.core.launcher import LaunchError, LaunchHandle, start_game
from nexus_play.core.models import Game
from nexus_play.core.process_watch import ProcessWatcher, ProcInfo, normalize_process_name, snapshot
from nexus_play.core.sessions import SessionService
from nexus_play.core.validation import validate_game
from nexus_play.data.repositories.sessions import SessionRepository

# Interpretador base (o do venv é um iniciador que cria outro processo).
PYTHONW = str(Path(getattr(sys, "_base_executable", sys.executable)).with_name("pythonw.exe"))
if not Path(PYTHONW).exists():  # pragma: no cover
    PYTHONW = sys.executable


def proc(pid, ppid, name="x.exe", ctime=1000.0):
    return ProcInfo(pid, ppid, name, ctime)


# ------------------------------------------------------------ ProcessWatcher
def test_normalize_process_name():
    assert normalize_process_name("Jogo") == "Jogo.exe"
    assert normalize_process_name(r"C:\Jogos\Game.EXE") == "Game.EXE"
    assert normalize_process_name('  "x.exe" ') == "x.exe"
    assert normalize_process_name("") is None


def test_watcher_follows_children_after_launcher_exits():
    w = ProcessWatcher(10, started_at=1000.0)
    assert w.update({10: proc(10, 1), 11: proc(11, 10, ctime=1001)}, now=1002)
    # O iniciador fechou, o jogo (filho) continua aberto.
    assert w.update({11: proc(11, 10, ctime=1001)}, now=1060)
    assert not w.update({}, now=1070)
    assert w.duration() == 60


def test_watcher_finds_child_when_root_already_gone():
    w = ProcessWatcher(10, started_at=1000.0)
    # O primeiro retrato já não tem o processo inicial, só o filho.
    assert w.update({12: proc(12, 10, ctime=1000.5)}, now=1002)


def test_watcher_ignores_reused_pid_and_old_processes():
    w = ProcessWatcher(10, started_at=1000.0)
    w.update({10: proc(10, 1, ctime=999.5)}, now=1001)
    # Processo antigo cujo "pai" tinha o mesmo PID antes: criado bem antes, não conta.
    assert not w.update({50: proc(50, 10, ctime=500.0)}, now=1003)
    # PID reaproveitado por outro programa com hora de criação diferente.
    w2 = ProcessWatcher(20, started_at=1000.0)
    w2.update({20: proc(20, 1, ctime=999.0)}, now=1001)
    assert not w2.update({20: proc(20, 1, ctime=1500.0)}, now=1600)


def test_watcher_waits_for_monitored_process():
    w = ProcessWatcher(None, "Game.exe", started_at=1000.0, appear_timeout=60)
    assert w.trackable
    assert w.update({}, now=1010)                       # aguardando a loja abrir o jogo
    assert w.update({70: proc(70, 5, "game.EXE", 1020)}, now=1021)
    assert w.monitor_seen
    assert not w.update({}, now=1100)
    assert w.duration() == 21


def test_watcher_gives_up_when_monitored_never_appears():
    w = ProcessWatcher(None, "Game.exe", started_at=1000.0, appear_timeout=60)
    assert w.update({}, now=1030)
    assert not w.update({}, now=1061)
    assert w.duration() == 0


def test_watcher_without_pid_or_name_is_untracked():
    assert not ProcessWatcher(None, None).trackable


def test_snapshot_contains_current_process():
    import os

    procs = snapshot()
    assert os.getpid() in procs
    assert procs[os.getpid()].name


# ------------------------------------------------------------------ launcher
def _exe_game(code: str, **kw) -> Game:
    return Game(title="Teste", launch_type="executable", launch_target=PYTHONW,
                launch_args=subprocess.list2cmdline(["-c", code]), **kw)


def test_start_game_executable_runs_process(tmp_path):
    flag = tmp_path / "ok.txt"
    code = f"open(r'{flag}', 'w').write('1')"
    handle = start_game(_exe_game(code, working_dir=str(tmp_path)))
    assert handle.pid and handle.popen is not None
    assert handle.popen.wait(15) == 0
    assert flag.read_text() == "1"


def test_start_game_missing_file():
    game = Game(title="X", launch_type="executable", launch_target=r"C:\nao\existe\jogo.exe")
    with pytest.raises(LaunchError) as info:
        start_game(game)
    assert info.value.missing_file


def test_start_game_bad_working_dir(tmp_path):
    with pytest.raises(LaunchError, match="pasta de trabalho"):
        start_game(_exe_game("pass", working_dir=str(tmp_path / "nao-existe")))


def test_start_game_unsupported_type():
    with pytest.raises(LaunchError):
        start_game(Game(title="X", launch_type="emulator", launch_target=r"C:\x.exe"))


def test_start_game_protocol_without_handler():
    game = Game(title="X", launch_type="protocol", launch_target="nexusplay-teste-inexistente://abc")
    with pytest.raises(LaunchError, match="Nenhum programa"):
        start_game(game)


def test_validation_of_monitor_process():
    game = Game(title="X", launch_type="url", launch_target="https://exemplo.com", monitor_process=r"C:\a\b.exe")
    assert "monitor_process" in validate_game(game).errors
    game.monitor_process = "Jogo.exe"
    assert validate_game(game).ok


# ------------------------------------------------------------------- serviço
@pytest.fixture
def service(context, qtbot):
    context.settings.set("playtime.min_session_seconds", 1)
    svc = SessionService(context.db, context.library, context.settings, poll_interval=0.2)
    yield svc
    svc.shutdown()


def _add(context, game: Game) -> Game:
    return context.library.save_game(game, extract_icon=False)


def test_session_tracks_real_process(context, service, qtbot):
    game = _add(context, _exe_game("import time; time.sleep(1.6)"))
    with qtbot.waitSignal(service.session_started, timeout=3000):
        result = service.launch(game.id)
    assert result.tracked
    assert service.is_running(game.id)
    with pytest.raises(LaunchError, match="já está em execução"):
        service.launch(game.id)
    with qtbot.waitSignal(service.session_ended, timeout=15000) as blocker:
        pass
    game_id, seconds, reason = blocker.args
    assert game_id == game.id and reason == "normal" and seconds >= 1
    assert not service.is_running(game.id)
    saved = context.library.get(game.id)
    assert saved.play_count == 1 and saved.last_played_at
    assert saved.playtime_seconds == seconds
    history = service.history(game.id)
    assert len(history) == 1 and history[0].ended_reason == "normal" and history[0].exit_code == 0
    stats = service.stats(game.id)
    assert stats.sessions == 1 and stats.total_seconds == seconds


def test_session_follows_child_after_launcher_exits(context, service, qtbot):
    code = ("import subprocess, sys; "
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(2.5)'])")
    game = _add(context, _exe_game(code))
    with qtbot.waitSignal(service.session_ended, timeout=15000) as blocker:
        service.launch(game.id)
    _, seconds, reason = blocker.args
    assert reason == "normal"
    assert seconds >= 2  # contou o filho, não só o iniciador (que fecha na hora)


def test_session_crash_is_recorded(context, service, qtbot):
    game = _add(context, _exe_game("import sys; sys.exit(3)"))
    with qtbot.waitSignal(service.session_ended, timeout=10000) as blocker:
        service.launch(game.id)
    assert blocker.args[2] == "crash"
    assert service.history(game.id)[0].exit_code == 3
    assert "código de erro 3" in service.errors(game.id)[0].message


def test_short_session_does_not_count(context, qtbot):
    context.settings.set("playtime.min_session_seconds", 30)
    svc = SessionService(context.db, context.library, context.settings, poll_interval=0.2)
    game = _add(context, _exe_game("pass"))
    with qtbot.waitSignal(svc.session_ended, timeout=10000) as blocker:
        svc.launch(game.id)
    assert blocker.args[1:] == [0, "too_short"]
    assert context.library.get(game.id).playtime_seconds == 0
    assert svc.stats(game.id).sessions == 0
    svc.shutdown()


def test_missing_file_marks_game_and_records_error(context, service, tmp_path):
    exe = tmp_path / "jogo.exe"
    exe.write_bytes(b"MZ")
    game = _add(context, Game(title="Sumiu", launch_type="executable", launch_target=str(exe)))
    exe.unlink()
    with pytest.raises(LaunchError):
        service.launch(game.id)
    assert context.library.get(game.id).install_status == "missing"
    assert "não foi encontrado" in service.errors(game.id)[0].message
    assert context.library.get(game.id).play_count == 0


def test_untracked_launch_counts_play_without_session(context, qtbot):
    svc = SessionService(context.db, context.library, context.settings,
                         launch_fn=lambda game: LaunchHandle(pid=None))
    game = _add(context, Game(title="Web", launch_type="url", launch_target="https://exemplo.com/jogo"))
    result = svc.launch(game.id)
    assert not result.tracked
    saved = context.library.get(game.id)
    assert saved.play_count == 1 and saved.last_played_at
    assert svc.history(game.id) == []


def test_monitored_name_makes_link_trackable(context, qtbot):
    fake = {"procs": {}}
    svc = SessionService(context.db, context.library, context.settings, poll_interval=0.1,
                         snapshot_fn=lambda: fake["procs"], launch_fn=lambda game: LaunchHandle(pid=None))
    game = _add(context, Game(title="Loja", launch_type="protocol", launch_target="steam://rungameid/1",
                              monitor_process="Game.exe"))
    assert svc.launch(game.id).tracked
    fake["procs"] = {900: ProcInfo(900, 4, "Game.exe", time.time())}
    qtbot.wait(400)
    assert svc.is_running(game.id)
    with qtbot.waitSignal(svc.session_ended, timeout=5000):
        fake["procs"] = {}
    svc.shutdown()


def test_recover_interrupted_session(context, qtbot):
    repo = SessionRepository(context.db)
    game = _add(context, Game(title="Travou", launch_type="url", launch_target="https://exemplo.com"))
    session_id = repo.start(game.id)
    repo.heartbeat(session_id, 125)
    svc = SessionService(context.db, context.library, context.settings)
    recovered = svc.recover_interrupted()
    assert [s.id for s in recovered] == [session_id]
    saved = context.library.get(game.id)
    assert saved.playtime_seconds == 125
    assert svc.history(game.id)[0].ended_reason == "recovered"
    assert svc.recover_interrupted() == []  # não recupera duas vezes


def test_shutdown_closes_running_sessions(context, qtbot):
    context.settings.set("playtime.min_session_seconds", 0)
    svc = SessionService(context.db, context.library, context.settings, poll_interval=0.2)
    game = _add(context, _exe_game("import time; time.sleep(30)"))
    svc.launch(game.id)
    qtbot.wait(1200)
    pid = None
    for s in svc._active.values():
        pid = s.watcher.root_pid
    svc.shutdown()
    try:
        assert svc.history(game.id)[0].ended_reason == "app_closed"
        assert not svc.running_game_ids()
    finally:
        import psutil

        if pid and psutil.pid_exists(pid):
            psutil.Process(pid).kill()


def test_totals(context, qtbot):
    repo = SessionRepository(context.db)
    game = _add(context, Game(title="A", launch_type="url", launch_target="https://exemplo.com"))
    sid = repo.start(game.id)
    repo.finish(sid, 600, "normal")
    svc = SessionService(context.db, context.library, context.settings)
    totals = svc.totals()
    assert totals.games == 1 and totals.total_seconds == 600 and totals.sessions == 1 and totals.week_seconds == 600


def test_removing_game_removes_sessions(context):
    repo = SessionRepository(context.db)
    game = _add(context, Game(title="A", launch_type="url", launch_target="https://exemplo.com"))
    sid = repo.start(game.id)
    context.library.remove_games([game.id])
    repo.finish(sid, 100, "normal")  # sessão de jogo removido: ignorada sem erro
    assert context.db.query_one("SELECT COUNT(*) FROM play_sessions")[0] == 0
