import os
import subprocess
import sys
from datetime import datetime, timedelta
from types import SimpleNamespace

import psutil
import pytest

from helpers import games_launcher
from helpers.games_launcher import GameLauncherController

DEAD_PID = 2**22 + 12345  # por encima de pid_max por defecto en Linux


@pytest.fixture
def fake_launch(monkeypatch):
    """Corre la partida de forma síncrona con un runner falso que 'termina' al instante."""
    runner = SimpleNamespace(calls=[])

    def run(path, steam_appid=None, on_compiling=None):
        runner.calls.append((path, steam_appid))
        return SimpleNamespace(pid=DEAD_PID)

    runner.run = run

    def sync_thread(target, *args, daemon=True, **kwargs):
        if target.__name__ == "_run_session":  # el heartbeat no se corre (espera 60s)
            target(*args, **kwargs)

    monkeypatch.setattr(games_launcher, "safe_thread", sync_thread)
    monkeypatch.setattr(
        games_launcher, "PlatformHandler", lambda: SimpleNamespace(get=lambda k: runner)
    )
    return runner


def test_launch_game_runs_and_records_closed_session(store, fake_launch):
    store.add_game("steam", "a", "/g/a.exe")
    store.set_steam_appid("steam", "a", "620")

    GameLauncherController().launch_game("a")

    assert fake_launch.calls == [("/g/a.exe", "620")]
    [session] = store.recent_sessions("steam", "a")
    assert session.ended_at is not None
    assert store.open_sessions() == []


def test_launch_game_with_platform_uses_that_platform(store, fake_launch):
    store.add_game("steam", "a", "/steam/a.exe")
    store.add_game("gog", "a", "/gog/a.exe")

    GameLauncherController().launch_game("a", "gog")

    assert fake_launch.calls == [("/gog/a.exe", None)]
    assert store.recent_sessions("steam", "a") == []
    assert len(store.recent_sessions("gog", "a")) == 1


def test_launch_game_unknown_raises(store, fake_launch):
    store.add_game("steam", "a", "/steam/a.exe")
    with pytest.raises(ValueError):
        GameLauncherController().launch_game("a", "gog")
    with pytest.raises(ValueError):
        GameLauncherController().launch_game("nope")
    assert fake_launch.calls == []


def test_upload_on_close_runs_in_the_session_thread(store, fake_launch, monkeypatch):
    """Con `--launch` el proceso sale al terminar la partida: la subida no puede
    quedar en un hilo daemon que muera antes de terminar."""
    uploads = []
    monkeypatch.setattr(
        games_launcher, "sync_once", lambda upload: uploads.append(upload)
    )
    store.set_setting("cloud_sync_enabled", True)
    store.add_game("steam", "a", "/g/a.exe")

    GameLauncherController().launch_game("a")  # el fixture lo corre síncrono

    assert uploads == [True]


def _running(store, platform, game):
    store.add_game(platform, game, f"/{game}")
    return store.start_session(store.get_game(platform, game).id, "pc", pid=os.getpid())


def test_launch_game_skips_game_already_running(store, fake_launch):
    _running(store, "steam", "a")
    GameLauncherController().launch_game("a")
    assert fake_launch.calls == []


def test_launch_game_without_multiple_allowed_and_nothing_running(store, fake_launch):
    store.set_setting("allow_multiple_games", False)
    store.add_game("steam", "a", "/g/a.exe")
    GameLauncherController().launch_game("a")
    assert len(fake_launch.calls) == 1


def test_launch_game_blocked_when_another_is_running(store, fake_launch):
    store.set_setting("allow_multiple_games", False)
    store.add_game("steam", "a", "/g/a.exe")
    _running(store, "steam", "otro")
    GameLauncherController().launch_game("a")
    assert fake_launch.calls == []


def _session(pid, started_at):
    return SimpleNamespace(pid=pid, started_at=started_at.isoformat(timespec="seconds"))


def test_session_alive_only_for_the_process_we_launched():
    me = psutil.Process()
    after_me = datetime.fromtimestamp(me.create_time()) + timedelta(seconds=1)
    assert games_launcher.is_session_alive(_session(os.getpid(), after_me))
    assert not games_launcher.is_session_alive(_session(DEAD_PID, after_me))


def test_reused_pid_after_reboot_is_not_the_game():
    """La sesión empezó antes de que existiera el proceso con ese PID: es otro."""
    long_ago = datetime(2020, 1, 1)
    assert not games_launcher.is_session_alive(_session(os.getpid(), long_ago))


def test_launch_error_is_reported_and_opens_no_session(store, fake_launch, monkeypatch):
    from platform_adapters.runners_handler import LaunchError

    def fail(path, steam_appid=None, on_compiling=None):
        raise LaunchError("Steam no lanzo el juego")

    monkeypatch.setattr(fake_launch, "run", fail)
    events = []
    bus = SimpleNamespace(
        notify_game_failed=lambda *a: events.append(("failed", *a)),
        notify_game_started=lambda *a: events.append(("started", *a)),
        notify_game_closed=lambda *a: events.append(("closed", *a)),
    )
    monkeypatch.setattr(GameLauncherController(), "event_bus", bus)
    store.add_game("steam", "a", "/g/a.exe")

    GameLauncherController().launch_game("a")

    assert events == [("failed", "steam", "a", "Steam no lanzo el juego")]
    assert store.recent_sessions("steam", "a") == []


# --- Lanzamientos lentos (Steam compilando sombreadores) fuera del lock ---

WAIT_S = 2


@pytest.fixture
def slow_runner(fake_launch, monkeypatch):
    """`run` queda bloqueado hasta `release(path)`, como Steam compilando shaders."""
    import threading

    started: dict[str, threading.Event] = {}
    gates: dict[str, threading.Event] = {}

    def gate(path):
        started.setdefault(path, threading.Event())
        return gates.setdefault(path, threading.Event())

    def run(path, steam_appid=None, on_compiling=None):
        fake_launch.calls.append((path, steam_appid))
        g = gate(path)
        started[path].set()
        g.wait(10)  # tope para que un test roto no cuelgue la suite
        return SimpleNamespace(pid=DEAD_PID)

    monkeypatch.setattr(fake_launch, "run", run)
    fake_launch.gate = gate
    fake_launch.started = lambda path: gate(path) and started[path].wait(WAIT_S)
    fake_launch.release_all = lambda: [g.set() for g in gates.values()]
    return fake_launch


def _in_thread(store, ctrl, platform, game):
    import threading

    t = threading.Thread(
        target=ctrl._run_session, args=(store.get_game(platform, game),)
    )
    t.start()
    return t


def test_slow_launch_does_not_block_another_game(store, slow_runner):
    store.add_game("steam", "a", "/g/a")
    store.add_game("steam", "b", "/g/b")
    ctrl = GameLauncherController()
    ta = _in_thread(store, ctrl, "steam", "a")
    try:
        assert slow_runner.started("/g/a")
        tb = _in_thread(store, ctrl, "steam", "b")
        assert slow_runner.started("/g/b"), "b quedó esperando el lock de a"
    finally:
        slow_runner.release_all()
        ta.join(WAIT_S)
        tb.join(WAIT_S)


def test_double_launch_while_still_launching_runs_once(store, slow_runner):
    store.add_game("steam", "a", "/g/a")
    ctrl = GameLauncherController()
    t1 = _in_thread(store, ctrl, "steam", "a")
    try:
        assert slow_runner.started("/g/a")
        t2 = _in_thread(store, ctrl, "steam", "a")
        t2.join(WAIT_S)
        assert not t2.is_alive(), "el segundo click esperó en vez de volver"
        assert slow_runner.calls == [("/g/a", None)]
    finally:
        slow_runner.release_all()
        t1.join(WAIT_S)
        t2.join(WAIT_S)
    assert len(store.recent_sessions("steam", "a")) == 1


def test_single_game_mode_counts_a_game_still_launching(store, slow_runner):
    store.set_setting("allow_multiple_games", False)
    store.add_game("steam", "a", "/g/a")
    store.add_game("steam", "b", "/g/b")
    ctrl = GameLauncherController()
    ta = _in_thread(store, ctrl, "steam", "a")
    try:
        assert slow_runner.started("/g/a")
        tb = _in_thread(store, ctrl, "steam", "b")
        tb.join(WAIT_S)
        assert not tb.is_alive()
        assert ("/g/b", None) not in slow_runner.calls
    finally:
        slow_runner.release_all()
        ta.join(WAIT_S)
        tb.join(WAIT_S)


@pytest.mark.parametrize("error", ["launch", "unexpected"])
def test_failed_launch_frees_the_game_for_a_retry(
    store, fake_launch, monkeypatch, error
):
    from platform_adapters.runners_handler import LaunchError

    ok_run = fake_launch.run

    def fail_once(path, steam_appid=None, on_compiling=None):
        monkeypatch.setattr(fake_launch, "run", ok_run)
        raise LaunchError("no") if error == "launch" else RuntimeError("boom")

    monkeypatch.setattr(fake_launch, "run", fail_once)
    monkeypatch.setattr(
        GameLauncherController(),
        "event_bus",
        SimpleNamespace(
            notify_game_failed=lambda *a: None,
            notify_game_started=lambda *a: None,
            notify_game_closed=lambda *a: None,
        ),
    )
    store.add_game("steam", "a", "/g/a")

    GameLauncherController().launch_game("a")  # falla
    GameLauncherController().launch_game("a")  # reintento

    assert fake_launch.calls == [("/g/a", None)]  # el primero no registra
    assert len(store.recent_sessions("steam", "a")) == 1


def test_compiling_shaders_reaches_the_bus(store, fake_launch, monkeypatch):
    """El runner avisa por callback; el controlador lo traduce a evento del bus."""

    def run(path, steam_appid=None, on_compiling=None):
        on_compiling()
        return SimpleNamespace(pid=DEAD_PID)

    monkeypatch.setattr(fake_launch, "run", run)
    events = []
    bus = SimpleNamespace(
        notify_game_compiling=lambda *a: events.append(("compiling", *a)),
        notify_game_started=lambda *a: events.append(("started", *a)),
        notify_game_closed=lambda *a: events.append(("closed", *a)),
    )
    monkeypatch.setattr(GameLauncherController(), "event_bus", bus)
    store.add_game("steam", "a", "/g/a.exe")

    GameLauncherController().launch_game("a")

    assert events[:2] == [("compiling", "steam", "a"), ("started", "steam", "a")]


# Un padre que lanza un hijo y lo espera, como el reaper de Steam con el juego.
PARENT = """
import subprocess, sys
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
print(child.pid, flush=True)
child.wait()
"""


def test_force_close_also_closes_the_child_processes(store):
    """En Steam el pid de la sesión es el reaper: el juego es uno de sus hijos."""
    with subprocess.Popen([sys.executable, "-c", PARENT], stdout=subprocess.PIPE) as p:
        assert p.stdout is not None
        child = psutil.Process(int(p.stdout.readline()))
        try:
            store.add_game("steam", "a", "/g/a")
            store.start_session(store.get_game("steam", "a").id, "pc", p.pid)

            GameLauncherController().force_close_game("steam", "a")

            _, alive = psutil.wait_procs([psutil.Process(p.pid), child], timeout=5)
            assert alive == []
        finally:
            for proc in (child, p):
                try:
                    proc.kill()
                except psutil.NoSuchProcess:
                    pass


def test_force_close_continues_if_a_child_is_already_gone(store, monkeypatch):
    """Al cerrar uno, otros se cierran solos antes de que les toque."""
    closed = []

    def proc(name, gone=False, children=()):
        def terminate():
            if gone:
                raise psutil.NoSuchProcess(1)
            closed.append(name)

        return SimpleNamespace(
            terminate=terminate, children=lambda recursive=False: list(children)
        )

    reaper = proc("reaper", children=[proc("wine", gone=True), proc("game")])
    controller = GameLauncherController()  # al crearse cierra las sesiones huérfanas
    store.add_game("steam", "a", "/g/a")
    store.start_session(store.get_game("steam", "a").id, "pc", 1234)
    monkeypatch.setattr(games_launcher.psutil, "Process", lambda pid: reaper)
    monkeypatch.setattr(games_launcher, "is_session_alive", lambda session: True)

    controller.force_close_game("steam", "a")

    assert sorted(closed) == ["game", "reaper"]


def test_force_close_does_not_touch_a_reused_pid(store, monkeypatch):
    """La sesión quedó abierta y su PID ahora es de otro programa: no se cierra."""
    with subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"]
    ) as other:
        try:
            stale = _session(other.pid, datetime(2020, 1, 1))
            monkeypatch.setattr(store, "open_session_for", lambda platform, game: stale)

            GameLauncherController().force_close_game("steam", "a")

            _, alive = psutil.wait_procs([psutil.Process(other.pid)], timeout=1)
            assert [p.pid for p in alive] == [other.pid]
        finally:
            other.kill()
