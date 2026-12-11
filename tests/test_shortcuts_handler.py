import sys

import pytest

from platform_adapters import shortcuts_handler
from platform_adapters.shortcuts_handler import (
    LinuxShortcutCreator,
    WindowsShortcutCreator,
    launch_args,
)

SCRIPT = shortcuts_handler._SCRIPT


def test_launch_args_include_game_and_platform():
    assert launch_args("steam", "Hollow Knight") == (
        f'"{SCRIPT}" --launch "Hollow Knight" --platform "steam"'
    )


def test_frozen_launcher_needs_no_script(monkeypatch):
    """Congelado, el ejecutable es el launcher: no se le pasa `cl_launcher.py`."""
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert launch_args("steam", "Hollow") == '--launch "Hollow" --platform "steam"'


def test_script_path_points_to_entry_point():
    assert SCRIPT.is_file()


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="accesos .desktop")
def test_linux_desktop_shortcut_launches_with_platform(home):
    LinuxShortcutCreator().create_direct_access("gog", "Hollow", "/g/Hollow.exe")
    content = (home / "Desktop" / "Hollow.desktop").read_text()
    assert (
        f'Exec="{sys.executable}" "{SCRIPT}" --launch "Hollow" --platform "gog"'
        in content
    )


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="accesos .desktop")
def test_linux_start_menu_shortcut_launches_with_platform(home):
    LinuxShortcutCreator().create_start_menu_shortcut("gog", "Hollow", "/g/Hollow.exe")
    content = (home / ".local/share/applications/hollow.desktop").read_text()
    assert (
        f'Exec="{sys.executable}" "{SCRIPT}" --launch "Hollow" --platform "gog"'
        in content
    )


# ______________ WINDOWS ______________
windows = pytest.mark.skipif(sys.platform != "win32", reason="accesos .lnk")
GAME_EXE = r"C:\Games\Hollow Knight\hollow_knight.exe"


def _read_lnk(path):
    import win32com.client

    return win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(path))


@windows
def test_windows_desktop_shortcut_launches_with_platform(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # destino_desktop=False lo deja en el cwd
    WindowsShortcutCreator().create_direct_access(
        "gog", "Hollow Knight", GAME_EXE, destino_desktop=False
    )
    lnk = _read_lnk(tmp_path / "Hollow Knight Launcher.lnk")
    assert lnk.TargetPath.lower() == sys.executable.lower()
    assert lnk.Arguments == launch_args("gog", "Hollow Knight")
    assert lnk.IconLocation.startswith(GAME_EXE)


@windows
def test_windows_start_menu_shortcut_launches_with_platform(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    WindowsShortcutCreator().create_start_menu_shortcut(
        "gog", "Hollow Knight", GAME_EXE
    )
    programs = tmp_path / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    lnk = _read_lnk(programs / "Hollow Knight.lnk")
    assert lnk.Arguments == launch_args("gog", "Hollow Knight")
    assert lnk.IconLocation.startswith(GAME_EXE)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Hollow Knight", "Hollow Knight"),
        ("Batman: Arkham Knight", "Batman Arkham Knight"),
        ('a<b>c:d"e/f\\g|h?i*j', "abcdefghij"),
    ],
)
def test_safe_filename_drops_chars_windows_rejects(name, expected):
    """Solo para el nombre del archivo: el `--launch` lleva el nombre real."""
    assert shortcuts_handler.safe_filename(name) == expected


@windows
def test_windows_shortcut_for_steam_name_with_colon(tmp_path, monkeypatch):
    """Muchos nombres de la tienda tienen ':' (ej. 'Batman: Arkham Knight')."""
    monkeypatch.chdir(tmp_path)
    WindowsShortcutCreator().create_direct_access(
        "steam", "Batman: Arkham Knight", GAME_EXE, destino_desktop=False
    )
    assert len(list(tmp_path.glob("*.lnk"))) == 1
