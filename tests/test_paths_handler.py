import os
import subprocess

import pytest

from platform_adapters.paths_handler import LinuxGoToFolder, WindowsGoToFolder

# No abren nada de verdad: `os.startfile` y `subprocess.Popen` están reemplazados,
# así que los tests de Windows corren también en Linux.


@pytest.fixture
def opened(monkeypatch):
    """Lo que se le pasa a `os.startfile`."""
    calls: list[str] = []
    monkeypatch.setattr(os, "startfile", calls.append, raising=False)
    return calls


@pytest.fixture
def xdg_opened(monkeypatch):
    """La carpeta que se le pasa a `xdg-open`."""
    calls: list[str] = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd: calls.append(cmd[1]))
    return calls


@pytest.fixture
def exe(tmp_path):
    exe = tmp_path / "Hollow Knight" / "hollow_knight.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    return exe


def test_game_files_open_its_folder_not_the_exe(exe, opened):
    WindowsGoToFolder().goto_folder(str(exe))
    assert opened == [str(exe.parent)]


def test_platform_folder_opens_itself(tmp_path, opened):
    """Propiedades de la plataforma → abrir una de sus carpetas."""
    WindowsGoToFolder().goto_folder(str(tmp_path))
    assert opened == [str(tmp_path)]


def test_linux_game_files_open_its_folder(exe, xdg_opened):
    LinuxGoToFolder().goto_folder(str(exe))
    assert xdg_opened == [str(exe.parent)]


def test_linux_platform_folder_opens_itself(tmp_path, xdg_opened):
    LinuxGoToFolder().goto_folder(str(tmp_path))
    assert xdg_opened == [str(tmp_path)]
