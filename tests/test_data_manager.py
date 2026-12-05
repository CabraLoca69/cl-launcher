import os
from types import SimpleNamespace

from data_access.datafiles import ICONS
from helpers import data_manager
from helpers.data_manager import DataManager


def test_toggle_favorite_adds_then_removes(store):
    store.add_game("steam", "a", "/a")
    dm = DataManager()
    ok, _ = dm.toggle_favorite("steam", "a")
    assert ok and store.get_game("steam", "a").favorite

    ok, _ = dm.toggle_favorite("steam", "a")
    assert ok and not store.get_game("steam", "a").favorite


def test_toggle_favorite_respects_limit(store):
    for name in "abc":
        store.add_game("steam", name, f"/{name}")
    store.set_favorite("steam", "a", True)
    store.set_favorite("steam", "b", True)
    ok, _ = DataManager().toggle_favorite("steam", "c", limit=2)
    assert ok is False
    assert [g.name for g in store.list_favorites("steam")] == ["a", "b"]


def test_toggle_favorite_unknown_game(store):
    ok, _ = DataManager().toggle_favorite("steam", "nope")
    assert ok is False


# ---------------- íconos aparte (para no congelar la UI) ----------------
class _Icons:
    def __init__(self, result=None, fail=False):
        self.result, self.fail, self.calls = result, fail, []

    def get_icon(self, path, size=(16, 16)):
        if self.fail:
            raise AssertionError("no tendría que buscar íconos")
        self.calls.append(path)
        return self.result


def _use_icons(monkeypatch, provider, steam_root=None):
    """`steam_root`: la instalación de Steam que "encuentra" el SO (None: no hay)."""

    class Handler:
        def get(self, name):
            if name == "steam":
                return SimpleNamespace(root=lambda: steam_root)
            assert name == "icons"
            return provider

    monkeypatch.setattr(data_manager, "PlatformHandler", Handler)


def test_collect_without_icons_does_not_look_for_them(store, monkeypatch):
    _use_icons(monkeypatch, _Icons(fail=True))
    store.add_game("steam", "a", "/a.exe")
    data = DataManager().collect_platform_data("steam", with_icons=False)
    assert data == {
        "platform": "steam",
        "grouped": [{"name": "a", "path": "/a.exe", "steam_appid": None, "icon": None}],
    }


def test_collect_with_icons_by_default(store, monkeypatch):
    _use_icons(monkeypatch, _Icons(result="/cache/a.png"))
    store.add_game("steam", "a", "/a.exe")
    data = DataManager().collect_platform_data("steam")
    assert data["grouped"][0]["icon"] == "/cache/a.png"


def test_collect_with_icons_falls_back_to_generic(store, monkeypatch):
    _use_icons(monkeypatch, _Icons(result=None))
    store.add_game("steam", "a", "/a.exe")
    icon = DataManager().collect_platform_data("steam")["grouped"][0]["icon"]
    assert icon == os.path.join(ICONS, "no_icon.ico")


def test_game_icon(monkeypatch):
    provider = _Icons(result="/cache/a.png")
    _use_icons(monkeypatch, provider)
    assert DataManager().game_icon("/a.exe") == "/cache/a.png"
    assert provider.calls == ["/a.exe"]


def test_game_icon_generic_when_exe_has_none(monkeypatch):
    _use_icons(monkeypatch, _Icons(result=None))
    assert DataManager().game_icon("/a.exe") == os.path.join(ICONS, "no_icon.ico")


# ---------------- juegos de Steam: el ícono de la biblioteca de Steam ----------------
def _steam_icon(root):
    icon = root / "appcache" / "librarycache" / "892970" / f"{'a' * 40}.jpg"
    icon.parent.mkdir(parents=True)
    icon.touch()
    return icon


def test_game_icon_of_a_steam_game_comes_from_steam(tmp_path, monkeypatch):
    """El exe puede ser un lanzador con el ícono del anti-cheat (Sea of Thieves)."""
    icon = _steam_icon(tmp_path)
    _use_icons(monkeypatch, _Icons(fail=True), steam_root=tmp_path)
    assert DataManager().game_icon("/a.exe", "892970") == str(icon)


def test_game_icon_without_steam_icon_uses_the_exe(tmp_path, monkeypatch):
    _steam_icon(tmp_path)
    _use_icons(monkeypatch, _Icons(result="/cache/a.png"), steam_root=tmp_path)
    assert DataManager().game_icon("/a.exe", "367520") == "/cache/a.png"


def test_game_icon_without_steam_installed_uses_the_exe(monkeypatch):
    _use_icons(monkeypatch, _Icons(result="/cache/a.png"), steam_root=None)
    assert DataManager().game_icon("/a.exe", "892970") == "/cache/a.png"


def test_collect_passes_the_appid_to_the_ui_and_uses_it(store, tmp_path, monkeypatch):
    """La UI saca los íconos después, en otro hilo: necesita el appid de cada juego."""
    icon = _steam_icon(tmp_path)
    _use_icons(monkeypatch, _Icons(fail=True), steam_root=tmp_path)
    store.add_game("steam", "Valheim", "/v/valheim.exe")
    store.set_steam_appid("steam", "Valheim", "892970")

    [game] = DataManager().collect_platform_data("steam")["grouped"]

    assert (game["steam_appid"], game["icon"]) == ("892970", str(icon))
