import os
import sys

import pytest

from platform_adapters.paths_handler import WindowsGoToFolder

windows = pytest.mark.skipif(sys.platform != "win32", reason="explorador de Windows")


@pytest.fixture
def opened(monkeypatch):
    """Lo que se le pasa a `os.startfile`, sin abrir nada de verdad."""
    calls: list[str] = []
    monkeypatch.setattr(os, "startfile", calls.append, raising=False)
    return calls


@windows
@pytest.mark.xfail(
    strict=True,
    reason="hoy hace os.startfile(exe): 'Archivos locales' lanza el juego",
)
def test_game_files_open_its_folder_not_the_exe(tmp_path, opened):
    exe = tmp_path / "Hollow Knight" / "hollow_knight.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    WindowsGoToFolder().goto_folder(str(exe))
    assert opened == [str(exe.parent)]


@windows
def test_platform_folder_opens_itself(tmp_path, opened):
    """Propiedades de la plataforma → abrir una de sus carpetas."""
    WindowsGoToFolder().goto_folder(str(tmp_path))
    assert opened == [str(tmp_path)]
