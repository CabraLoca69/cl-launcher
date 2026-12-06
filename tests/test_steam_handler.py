"""Dónde está instalado Steam: ahí está `appcache`, que no viaja con las bibliotecas."""

import sys
from pathlib import Path

import pytest

from platform_adapters.platform_handler import PlatformHandler
from platform_adapters.steam_handler import LinuxSteamLocator, WindowsSteamLocator

linux_only = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="rutas de Steam en Linux"
)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def _install(folder):
    (folder / "steamapps").mkdir(parents=True)
    return folder


@linux_only
@pytest.mark.parametrize(
    "where",
    [
        ".local/share/Steam",
        ".steam/steam",
        ".var/app/com.valvesoftware.Steam/.local/share/Steam",
    ],
)
def test_linux_root_finds_each_usual_place(home, where):
    folder = _install(home / where)
    assert LinuxSteamLocator().root() == folder


@linux_only
def test_linux_root_prefers_the_main_one(home):
    """`~/.steam/steam` suele ser un symlink a `~/.local/share/Steam`."""
    main = _install(home / ".local/share/Steam")
    _install(home / ".steam/steam")
    assert LinuxSteamLocator().root() == main


@linux_only
def test_linux_root_skips_a_folder_left_by_an_uninstall(home):
    (home / ".local/share/Steam").mkdir(parents=True)  # sin steamapps
    flatpak = _install(home / ".var/app/com.valvesoftware.Steam/.local/share/Steam")
    assert LinuxSteamLocator().root() == flatpak


@linux_only
def test_linux_root_none_without_steam(home):
    assert LinuxSteamLocator().root() is None


def test_platform_handler_offers_it():
    assert hasattr(PlatformHandler().get("steam"), "root")


# ______________ WINDOWS ______________
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="registro de Windows")


@pytest.fixture
def registry(monkeypatch):
    r"""`HKCU\Software\Valve\Steam` falso: lo que haya en el dict es lo que leyó."""
    import winreg

    values: dict[str, str] = {}

    class Key:
        def __enter__(self):
            if not values:
                raise FileNotFoundError("no está la clave")
            return self

        def __exit__(self, *_):
            return False

    monkeypatch.setattr(winreg, "OpenKey", lambda *_: Key())
    monkeypatch.setattr(winreg, "QueryValueEx", lambda _, name: (values[name], 1))
    return values


@windows_only
def test_windows_root_reads_steam_path_from_registry(registry):
    registry["SteamPath"] = "c:/program files (x86)/steam"  # así lo guarda Steam
    assert WindowsSteamLocator().root() == Path(r"C:\Program Files (x86)\Steam")


@windows_only
def test_windows_root_none_without_steam(registry):
    assert WindowsSteamLocator().root() is None
