import ntpath
import os
import sys

import pytest

from data_access.datafiles import ICONS_CACHE_DIR
from helpers import file_manager
from helpers.file_manager import FileManager
from helpers.icon_utils import icon_cache_name


@pytest.fixture
def fm():
    return FileManager()


def test_add_game_uses_detector_name(fm, store):
    ok, name = fm.add_game("steam", "/games/Hollow.exe")
    assert (ok, name) == (True, "Hollow")
    assert store.get_game("steam", "Hollow").path == "/games/Hollow.exe"


def test_add_game_rejects_duplicate(fm):
    fm.add_game("steam", "/a/Hollow.exe")
    ok, _ = fm.add_game("steam", "/b/Hollow.exe")
    assert ok is False


def test_delete_game_hides_it_keeps_playtime_and_removes_icon(fm, store):
    fm.add_game("steam", "/g/a.exe")
    game = store.get_game("steam", "a")
    sid = store.start_session(game.id, "pc", pid=None)
    store.end_session(sid, 60)
    icon = ICONS_CACHE_DIR / f"{icon_cache_name('/g/a.exe')}.png"
    icon.write_bytes(b"x")

    fm.delete_game("steam", "a")

    assert store.list_games("steam") == []
    assert store.total_seconds("steam", "a") == 60
    assert not icon.exists()


def test_delete_folder_hides_only_its_games(fm, store):
    store.add_folder("steam", "/lib1")
    store.add_folder("steam", "/lib2")
    store.add_game("steam", "a", "/lib1/a.exe")
    store.add_game("steam", "b", "/lib2/b.exe")

    assert fm.delete_folder("steam", "/lib1") == ["a"]
    assert [g.name for g in store.list_games("steam")] == ["b"]
    assert store.list_folders("steam") == ["/lib2"]


def test_delete_folder_does_not_touch_sibling_with_same_prefix(fm, store):
    store.add_game("steam", "a", "/juegos/PC/a.exe")
    store.add_game("steam", "b", "/juegos/PC2/b.exe")
    assert fm.delete_folder("steam", "/juegos/PC") == ["a"]
    assert [g.name for g in store.list_games("steam")] == ["b"]


def test_delete_platform_hides_tab_and_games(fm, store):
    fm.add_platform("steam", "/no/existe")
    store.add_game("steam", "a", "/a")
    fm.delete_platform("steam")
    assert store.list_platforms() == []
    assert store.list_games("steam") == []


def test_rename_platform(fm, store):
    store.add_platform("old")
    store.add_game("old", "a", "/a")
    assert fm.rename_platform("old", "new") is True
    assert store.list_platforms() == ["new"]
    assert store.get_game("new", "a") is not None


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="detección por bit de ejecución"
)
def test_add_platform_scans_and_revives_hidden_games(fm, store, tmp_path):
    files = [
        ("game", True),
        ("Game.v2.x86_64", True),
        ("tool.v3", True),
        ("setup_x", True),
        ("notes.txt", False),
    ]
    for name, executable in files:
        f = tmp_path / "sub" / name
        f.parent.mkdir(exist_ok=True)
        f.write_text("")
        if executable:
            os.chmod(f, 0o755)
    store.add_game("lin", "game", "/vieja/ruta")
    store.hide_game("lin", "game")

    fm.add_platform("lin", str(tmp_path))

    assert store.list_platforms() == ["lin"]
    assert {g.name: g.path for g in store.list_games("lin")} == {
        "game": str(tmp_path / "sub" / "game"),
        "Game.v2": str(tmp_path / "sub" / "Game.v2.x86_64"),
        "tool.v3": str(tmp_path / "sub" / "tool.v3"),
    }


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="detección por bit de ejecución"
)
def test_reload_does_not_bring_back_deleted_games(fm, store, tmp_path):
    """Borrar un juego y apretar Recargar (o agregar otra carpeta) no lo revive."""
    for name in ("a", "b"):
        exe = tmp_path / "lib" / name
        exe.parent.mkdir(exist_ok=True)
        exe.write_text("")
        os.chmod(exe, 0o755)
    (tmp_path / "otra").mkdir()
    fm.add_platform("lin", str(tmp_path / "lib"))
    fm.delete_game("lin", "a")

    fm.scan_for_games("lin")
    fm.add_folder("lin", str(tmp_path / "otra"))

    assert [g.name for g in store.list_games("lin")] == ["b"]


# ---------------- find_games: buscar sin guardar ----------------
# Con `.exe` + bit de ejecución, los mismos archivos son juegos en Windows y en Linux.
def _exe(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    os.chmod(path, 0o755)
    return path


def test_find_games_returns_found_games_without_touching_db(store, tmp_path):
    exe = _exe(tmp_path / "Hollow" / "Hollow.exe")
    games = file_manager.find_games(str(tmp_path))
    assert games == [("Hollow", str(exe), None)]
    game = games[0]  # FoundGame: también por nombre de campo
    assert (game.name, game.path, game.steam_appid) == ("Hollow", str(exe), None)
    assert store.list_platforms() == []


def test_find_games_missing_folder(tmp_path):
    assert file_manager.find_games(str(tmp_path / "no_existe")) == []


def test_find_games_skips_ignored_names(tmp_path):
    _exe(tmp_path / "juego.exe")
    _exe(tmp_path / "unins000.exe")
    _exe(tmp_path / "setup.exe")
    names = [g.name for g in file_manager.find_games(str(tmp_path))]
    assert names == ["juego"]


@pytest.mark.parametrize(
    "skipped",
    [
        "_CommonRedist/vcredist",
        "compatdata/1145360/pfx/drive_c/windows",
        "Workshop/content",
        "shadercache",
        ".git",
    ],
)
def test_find_games_does_not_enter_skipped_dirs(tmp_path, skipped):
    """Las carpetas de SKIP_DIRS se podan (sin importar mayúsculas), con todo su contenido."""
    _exe(tmp_path / "juego" / "juego.exe")
    _exe(tmp_path / "juego" / skipped / "basura.exe")
    names = [g.name for g in file_manager.find_games(str(tmp_path))]
    assert names == ["juego"]


def test_find_games_does_not_open_skipped_dirs(tmp_path, monkeypatch):
    """Podar es no recorrerlas: os.walk no tiene que entrar a mirar adentro."""
    _exe(tmp_path / "juego.exe")
    _exe(tmp_path / "compatdata" / "x" / "y.exe")
    visited = []
    real_walk = os.walk

    def spy_walk(top, *args, **kwargs):
        for root, dirs, files in real_walk(top, *args, **kwargs):
            visited.append(root)
            yield root, dirs, files

    monkeypatch.setattr(file_manager.os, "walk", spy_walk)
    file_manager.find_games(str(tmp_path))
    assert not any("compatdata" in root for root in visited)


# ---------------- bibliotecas de Steam ----------------
def _steam_library(root):
    """steamapps con Valheim y Satisfactory, y basura que el recorrido normal traería."""
    steamapps = root / "steamapps"
    for appid, name, exe in [
        ("892970", "Valheim", "Valheim/valheim.exe"),
        ("526870", "Satisfactory", "Satisfactory/FactoryGameSteam.exe"),
    ]:
        steamapps.mkdir(parents=True, exist_ok=True)
        (steamapps / f"appmanifest_{appid}.acf").write_text(
            f'"AppState"\n{{\n\t"appid"\t\t"{appid}"\n\t"name"\t\t"{name}"\n'
            f'\t"installdir"\t\t"{exe.split("/")[0]}"\n}}\n'
        )
        _exe(steamapps / "common" / exe)
    _exe(steamapps / "common" / "Valheim" / "UnityCrashHandler64.exe")
    _exe(steamapps / "common" / "Proton 9.0" / "proton.exe")  # sin manifiesto
    return steamapps


def test_find_games_in_a_steam_library_uses_the_manifests(tmp_path):
    steamapps = _steam_library(tmp_path)
    games = file_manager.find_games(str(steamapps))
    assert sorted(games) == [
        ("Satisfactory", str(steamapps / "common/Satisfactory/FactoryGameSteam.exe"), "526870"),
        ("Valheim", str(steamapps / "common/Valheim/valheim.exe"), "892970"),
    ]  # fmt: skip


def test_find_games_in_a_steam_game_folder_keeps_its_appid(tmp_path):
    steamapps = _steam_library(tmp_path)
    games = file_manager.find_games(str(steamapps / "common" / "Valheim"))
    assert games == [
        ("Valheim", str(steamapps / "common/Valheim/valheim.exe"), "892970")
    ]


def test_find_games_in_a_non_steam_folder_inside_steamapps(tmp_path):
    """Ej. Zenless Zone Zero, que HoYoPlay instala en steamapps/common."""
    steamapps = _steam_library(tmp_path)
    exe = _exe(steamapps / "common" / "ZenlessZoneZero" / "ZenlessZoneZero.exe")
    games = file_manager.find_games(str(exe.parent))
    assert games == [("ZenlessZoneZero", str(exe), None)]


@pytest.mark.skipif(sys.platform != "linux", reason="~/.steam es de Linux")
def test_find_games_in_dot_steam_finds_the_library_games(tmp_path):
    """Elegir `~/.steam` trae lo mismo que elegir la instalación real.

    `~/.steam/root` apunta a la instalación, que siempre tiene `libraryfolders.vdf`.
    """
    steamapps = _steam_library(tmp_path / "share" / "Steam")
    (steamapps / "libraryfolders.vdf").write_text(
        f'"libraryfolders"\n{{\n\t"0"\n\t{{\n\t\t"path"\t\t"{steamapps.parent}"\n\t}}\n}}\n'
    )
    dot = tmp_path / ".steam"
    dot.mkdir()
    (dot / "root").symlink_to(steamapps.parent)
    assert sorted(file_manager.find_games(str(dot))) == sorted(
        file_manager.find_games(str(steamapps.parent))
    )
    assert len(file_manager.find_games(str(dot))) == 2


def test_add_steam_library_saves_names_and_appids(fm, store, tmp_path):
    steamapps = _steam_library(tmp_path)
    fm.add_platform("steam", str(steamapps))
    games = {g.name: g.steam_appid for g in store.list_games("steam")}
    assert games == {"Satisfactory": "526870", "Valheim": "892970"}


def test_rescan_steam_library_keeps_old_name_and_adds_appid(fm, store, tmp_path):
    """Un juego que ya estaba (misma ruta, nombre del exe) conserva su nombre y horas."""
    steamapps = _steam_library(tmp_path)
    exe = str(steamapps / "common/Satisfactory/FactoryGameSteam.exe")
    store.add_platform("steam")
    store.add_folder("steam", str(steamapps))
    store.add_game("steam", "FactoryGameSteam", exe)

    fm.scan_for_games("steam")

    game = store.get_game("steam", "FactoryGameSteam")
    assert (game.path, game.steam_appid) == (exe, "526870")
    assert store.get_game("steam", "Satisfactory") is None


# ---------------- progreso y cancelar ----------------
def test_find_games_reports_each_folder_it_walks(tmp_path):
    _exe(tmp_path / "A" / "a.exe")
    _exe(tmp_path / "B" / "sub" / "b.exe")
    seen = []
    file_manager.find_games(str(tmp_path), on_progress=seen.append)
    assert sorted(seen) == sorted(
        str(p)
        for p in (tmp_path, tmp_path / "A", tmp_path / "B", tmp_path / "B" / "sub")
    )


def test_find_games_cancelled_midway_stops_and_returns_nothing(tmp_path):
    for i in range(5):
        _exe(tmp_path / f"g{i}" / f"g{i}.exe")
    seen = []
    games = file_manager.find_games(
        str(tmp_path), on_progress=seen.append, cancelled=lambda: len(seen) >= 2
    )
    assert games == []
    assert len(seen) == 2  # cortó apenas se lo pidieron, no siguió recorriendo


def test_steam_library_reports_each_game_folder(tmp_path):
    steamapps = _steam_library(tmp_path)
    seen = []
    file_manager.find_games(str(steamapps), on_progress=seen.append)
    assert str(steamapps / "common" / "Valheim") in seen


def test_steam_library_cancelled_returns_nothing(tmp_path):
    steamapps = _steam_library(tmp_path)
    assert file_manager.find_games(str(steamapps), cancelled=lambda: True) == []


def test_add_platform_passes_progress_down(fm, store, tmp_path):
    _exe(tmp_path / "juegos" / "a.exe")
    seen = []
    fm.add_platform("nueva", str(tmp_path / "juegos"), on_progress=seen.append)
    assert str(tmp_path / "juegos") in seen


def test_cancelled_add_platform_saves_nothing(fm, store, tmp_path):
    """Ni la plataforma vacía: cancelar es como no haberla agregado."""
    _exe(tmp_path / "juegos" / "a.exe")
    fm.add_platform("nueva", str(tmp_path / "juegos"), cancelled=lambda: True)
    assert store.list_platforms() == []


def test_cancelled_add_folder_saves_nothing(fm, store, tmp_path):
    store.add_platform("lin")
    _exe(tmp_path / "otra" / "a.exe")
    fm.add_folder("lin", str(tmp_path / "otra"), cancelled=lambda: True)
    assert store.list_folders("lin") == []
    assert store.list_games("lin") == []


def test_cancelled_rescan_does_not_save_half(fm, store, tmp_path):
    """Con dos carpetas, cancelar en la segunda no guarda lo que ya encontró en la primera."""
    first, second = tmp_path / "a", tmp_path / "b"
    store.add_platform("lin")
    for folder in (first, second):
        folder.mkdir()
        store.add_folder("lin", str(folder))
    _exe(first / "x.exe")
    _exe(second / "y.exe")
    seen = []

    fm.scan_for_games(
        "lin",
        on_progress=seen.append,
        cancelled=lambda: any(r.startswith(str(second)) for r in seen),
    )

    assert store.list_games("lin") == []


def test_windows_delete_folder_hides_games_saved_with_backslashes(
    fm, store, monkeypatch
):
    # Simula Windows en cualquier SO: `os.path` pasa a ser `ntpath`, el de Windows.
    monkeypatch.setattr(os, "path", ntpath)
    store.add_folder("steam", "C:/Program Files (x86)/Steam")
    store.add_game(
        "steam", "a", r"C:\Program Files (x86)\Steam\steamapps\common\A\a.exe"
    )
    assert fm.delete_folder("steam", "C:/Program Files (x86)/Steam") == ["a"]
