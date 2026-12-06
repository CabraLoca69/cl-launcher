import sys
import time
from types import SimpleNamespace

import pytest

from platform_adapters.runners_handler import (
    LaunchError,
    LinuxSteamRunner,
    LinuxWineRunner,
    WindowsRunner,
)


def proc(name, cmdline):
    return SimpleNamespace(name=lambda: name, cmdline=lambda: cmdline)


@pytest.mark.parametrize(
    ("p", "expected"),
    [
        (proc("game.exe", ["C:/users/x/.wine/drive_c/Games/Game.exe"]), True),
        (proc("game.exe", ["/home/x/prefix/drive_c/Game.exe"]), True),
        (proc("wineserver", ["/home/x/.wine/drive_c/Game.exe"]), False),
        (proc("game.exe", ["/usr/bin/Game.exe"]), False),
        (proc("other.exe", ["/home/x/.wine/drive_c/Other.exe"]), False),
        (proc("game.exe", []), False),
    ],
)
def test_cmdline_matches(p, expected):
    assert LinuxWineRunner("/tmp/prefix")._cmdline_matches(p, "game.exe") is expected


# ---------------- find_steam_launch (Steam en Linux, vía reaper) ----------------
VALHEIM = "892970"
SHORTCUT = (
    "14205050379556618240"  # acceso directo externo: (3307371023 << 32) | 0x02000000
)


def snap(name, cmdline, age_s=60.0):
    """Proceso como lo da `process_iter([...])`: los datos en `.info`."""
    info = {"name": name, "cmdline": cmdline, "create_time": time.time() - age_s}
    return SimpleNamespace(pid=hash(name) % 10_000, info=info)


def reaper(appid, age_s=60.0):
    cmd = ["/s/reaper", "SteamLaunch", f"AppId={appid}", "--", "/g/game"]
    return snap("reaper", cmd, age_s)


def fossilize(appid):
    foz = f"/lib/steamapps/shadercache/{appid}/fozpipelinesv6/steam_pipeline_cache.foz"
    return snap("fossilize_replay", ["/s/fossilize_replay", foz])


def wrapper(appid):
    """steam-runtime-launch-client: el AppId va adentro del string de `sh -c`."""
    sh = f"mangohud /s/reaper SteamLaunch AppId={appid} -- /g/game"
    return snap("steam-runtime-launch-client", ["launch-client", "/bin/sh", "-c", sh])


@pytest.fixture
def scans(monkeypatch):
    """Cada vuelta del bucle ve la siguiente foto; el reloj avanza 0,5 s por vuelta."""
    from platform_adapters import runners_handler

    clock = {"now": 0.0}
    photos: list[list] = []
    seen = {"n": 0}

    def process_iter(_attrs=None):
        i = min(seen["n"], len(photos) - 1)
        seen["n"] += 1
        return iter(photos[i])

    def sleep(s):
        clock["now"] += s

    monkeypatch.setattr(runners_handler.psutil, "process_iter", process_iter)
    monkeypatch.setattr(runners_handler.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(runners_handler.time, "sleep", sleep)
    return photos


def find(appid, timeout=10, on_compiling=None):
    return LinuxSteamRunner().find_steam_launch(
        appid, timeout=timeout, on_compiling=on_compiling
    )


def test_finds_the_reaper_of_the_game(scans):
    game = reaper(VALHEIM)
    scans.append([snap("bash", ["bash"]), wrapper(VALHEIM), game])
    assert find(VALHEIM) is game


def test_ignores_the_reaper_of_another_appid(scans):
    """`AppId=89297` no es `AppId=892970`: se compara el argumento entero."""
    scans.append([reaper("89297"), reaper("8929701"), snap("x", None)])
    assert find(VALHEIM) is None


def test_young_reaper_is_not_trusted(scans):
    """Con sombreadores por compilar, Steam abre un reaper que muere a los 1-2 s."""
    scans.append([reaper(VALHEIM, age_s=1)])
    assert find(VALHEIM) is None


def test_compiling_shaders_extends_the_deadline(scans):
    game = reaper(VALHEIM)
    # 30 vueltas (15 s) compilando con un plazo de 10 s: sin estirarlo, no llega
    scans.extend([[fossilize(VALHEIM)]] * 30 + [[game]])
    assert find(VALHEIM, timeout=10) is game


def test_shaders_of_another_game_do_not_extend_it(scans):
    scans.extend([[fossilize("8929701")]] * 30 + [[reaper(VALHEIM)]])
    assert find(VALHEIM, timeout=10) is None


def test_non_steam_shortcut_uses_the_short_id(scans):
    game = reaper("3307371023")
    scans.append(
        [fossilize(SHORTCUT), game]
    )  # el id largo no aparece en ningún proceso
    assert find(SHORTCUT) is game


def test_run_raises_when_steam_never_launches(scans, monkeypatch):
    from platform_adapters import runners_handler

    launched = []
    monkeypatch.setattr(runners_handler.subprocess, "Popen", launched.append)
    monkeypatch.setattr(runners_handler, "TIMEOUT_STEAM_SEARCH", 1)
    scans.append([])
    with pytest.raises(LaunchError):
        LinuxSteamRunner().run("/g/game", VALHEIM)
    assert launched == [["steam", f"steam://rungameid/{VALHEIM}"]]


def test_compiling_shaders_is_announced_once(scans):
    """El aviso sale una sola vez, aunque se vea compilando en muchas vueltas."""
    calls = []
    scans.extend([[fossilize(VALHEIM), fossilize(VALHEIM)]] * 30 + [[reaper(VALHEIM)]])
    find(VALHEIM, on_compiling=lambda: calls.append(1))
    assert calls == [1]


def test_no_announcement_without_shaders(scans):
    calls = []
    scans.extend([[fossilize("8929701")]] * 3 + [[reaper(VALHEIM)]])
    find(VALHEIM, on_compiling=lambda: calls.append(1))
    assert calls == []


def test_announcement_is_optional(scans):
    scans.extend([[fossilize(VALHEIM)]] * 3 + [[reaper(VALHEIM)]])
    assert find(VALHEIM) is not None  # sin callback no rompe


# ______________ WINDOWS ______________
@pytest.mark.skipif(sys.platform != "win32", reason="CreateProcess de Windows")
def test_windows_runs_from_game_folder_with_spaces(tmp_path):
    """Ruta con espacios y cwd en la carpeta del juego (lee sus archivos relativos)."""
    game_dir = tmp_path / "Hollow Knight"
    game_dir.mkdir()
    bat = game_dir / "juego.bat"
    bat.write_text("@echo off\r\necho %CD%> cwd.txt\r\n")

    process = WindowsRunner().run(str(bat))

    assert process.wait(timeout=10) == 0
    assert (game_dir / "cwd.txt").read_text().strip() == str(game_dir)
