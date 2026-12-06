import os
import sys

import pytest

from platform_adapters.executables_handler import (
    UnixExecutableDetector,
    WindowsExecutableDetector,
)


def test_windows_detects_by_extension():
    d = WindowsExecutableDetector()
    assert d.is_executable("C:/g/Game.EXE")
    assert d.is_executable("run.bat")
    assert not d.is_executable("readme.txt")


@pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="en Windows os.access(X_OK) siempre es True",
)
def test_unix_detects_by_exec_bit(tmp_path):
    f = tmp_path / "bin"
    f.write_text("")
    d = UnixExecutableDetector()
    assert not d.is_executable(str(f))
    os.chmod(f, 0o755)
    assert d.is_executable(str(f))
    assert not d.is_executable(str(tmp_path))  # un directorio no cuenta


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("C:/g/Hollow.exe", "Hollow"),
        ("C:/g/Game.v2.exe", "Game.v2"),
        ("run.BAT", "run"),
    ],
)
def test_windows_game_name(path, expected):
    assert WindowsExecutableDetector().game_name(path) == expected


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/g/Hollow.exe", "Hollow"),  # Wine
        ("/g/game.x86_64", "game"),
        ("/g/Game.AppImage", "Game"),
        ("/g/start.sh", "start"),
        ("/g/game", "game"),
        ("/g/Game.v2", "Game.v2"),  # sufijo desconocido: es parte del nombre
        ("/g/Game.v2.x86_64", "Game.v2"),
    ],
)
def test_unix_game_name(path, expected):
    assert UnixExecutableDetector().game_name(path) == expected


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="detección por bit de ejecución"
)
@pytest.mark.parametrize(
    ("name", "expected"),
    [
        # en NTFS/exFAT montados en Linux todo tiene el bit de ejecución
        ("libfoo.so", False),
        ("libSDL2-2.0.so.0", False),  # versión después del .so
        ("data.pak", False),
        ("README.TXT", False),  # sin importar mayúsculas
        ("UnityPlayer.dll", False),
        ("game", True),
        ("Game.v2", True),
        ("hollow_knight.x86_64", True),
        ("start.sh", True),
    ],
)
def test_unix_skips_files_that_are_never_the_game(tmp_path, name, expected):
    f = tmp_path / name
    f.write_text("")
    os.chmod(f, 0o755)
    assert UnixExecutableDetector().is_executable(str(f)) is expected
