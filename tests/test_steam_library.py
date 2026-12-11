"""Bibliotecas de Steam: los juegos salen de los `appmanifest_*.acf`, no de recorrer todo.

Las bibliotecas se arman en `tmp_path` con el mismo formato que escribe Steam.
Los exes son `.exe` con bit de ejecución, así cuentan en Windows y en Linux.
"""

import logging
import os
import sys
from pathlib import Path

import pytest

from helpers import steam_library
from platform_adapters.platform_handler import PlatformHandler

# Igual que un manifiesto real: tabs, y bloques anidados con otras claves
MANIFEST = """"AppState"
{{
\t"appid"\t\t"{appid}"
\t"universe"\t\t"1"
\t"name"\t\t"{name}"
\t"StateFlags"\t\t"4"
\t"installdir"\t\t"{installdir}"
\t"LastUpdated"\t\t"1793879110"
\t"InstalledDepots"
\t{{
\t\t"{appid}1"
\t\t{{
\t\t\t"manifest"\t\t"5021316372436862144"
\t\t\t"size"\t\t"223012461"
\t\t}}
\t}}
\t"UserConfig"
\t{{
\t\t"language"\t\t"english"
\t}}
}}
"""


def _manifest(steamapps: Path, appid: str, name: str, installdir: str) -> None:
    steamapps.mkdir(parents=True, exist_ok=True)
    text = MANIFEST.format(appid=appid, name=name, installdir=installdir)
    (steamapps / f"appmanifest_{appid}.acf").write_text(text, encoding="utf-8")


def _exe(path: Path, size: int = 0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    os.chmod(path, 0o755)
    return path


def _game(steamapps: Path, appid: str, name: str, installdir: str, exe: str) -> Path:
    """Manifiesto + su carpeta en common/ con un exe."""
    _manifest(steamapps, appid, name, installdir)
    return _exe(steamapps / "common" / installdir / exe)


@pytest.fixture
def detector():
    return PlatformHandler().get("exedetect")


@pytest.fixture
def library(tmp_path):
    """Una biblioteca con dos juegos y las herramientas que Steam instala solo."""
    steamapps = tmp_path / "steam" / "steamapps"
    _game(steamapps, "892970", "Valheim", "Valheim", "valheim.exe")
    _game(steamapps, "526870", "Satisfactory", "Satisfactory", "FactoryGameSteam.exe")
    _game(steamapps, "228980", "Steamworks Common Redistributables",
          "Steamworks Shared", "vcredist.exe")  # fmt: skip
    _game(steamapps, "1070560", "Steam Linux Runtime 1.0 (scout)",
          "SteamLinuxRuntime", "run.exe")  # fmt: skip
    _game(steamapps, "2805730", "Proton 9.0", "Proton 9.0", "proton.exe")
    return steamapps


# ---------------- find_steamapps: ¿es una biblioteca de Steam? ----------------
@pytest.mark.parametrize(
    "chosen",
    [
        "steam",  # raíz de la biblioteca: steamapps está adentro
        "steam/steamapps",  # la misma carpeta
        "steam/steamapps/common",  # steamapps está arriba
        "steam/steamapps/common/Valheim",  # la carpeta de un juego
    ],
)
def test_find_steamapps_from_any_level(library, tmp_path, chosen):
    assert steam_library.find_steamapps(str(tmp_path / chosen)) == library


def test_find_steamapps_old_capitalization(tmp_path):
    """Instalaciones viejas de Windows usan `SteamApps`."""
    _manifest(tmp_path / "Steam" / "SteamApps", "1", "Juego", "Juego")
    found = steam_library.find_steamapps(str(tmp_path / "Steam"))
    assert found == tmp_path / "Steam" / "SteamApps"


def test_find_steamapps_not_a_library(tmp_path):
    _exe(tmp_path / "juegos" / "Hollow" / "Hollow.exe")
    assert steam_library.find_steamapps(str(tmp_path / "juegos")) is None
    assert steam_library.find_steamapps(str(tmp_path / "juegos" / "Hollow")) is None


linux = pytest.mark.skipif(sys.platform != "linux", reason="~/.steam es de Linux")


def _dot_steam(home: Path, steam_root: Path) -> Path:
    """Como `~/.steam`: no tiene steamapps propio, sino symlinks a la instalación."""
    dot = home / ".steam"
    other = home / "steamrt32"  # bin32 apunta a una carpeta sin steamapps
    other.mkdir()
    dot.mkdir()
    (dot / "bin32").symlink_to(other)
    (dot / "root").symlink_to(steam_root)
    (dot / "steam").symlink_to(steam_root)
    (dot / "registry.vdf").write_text("")
    return dot


@linux
def test_find_steamapps_follows_the_symlinks_in_dot_steam(library, tmp_path):
    dot = _dot_steam(tmp_path, library.parent)
    assert steam_library.find_steamapps(str(dot)) == library  # la ruta real


def test_find_steamapps_missing_folder(tmp_path):
    assert steam_library.find_steamapps(str(tmp_path / "no_existe")) is None


# ---------------- read_manifests ----------------
def test_read_manifests_parses_real_format(library):
    """SteamApp es (appid, name, installdir); los bloques anidados no confunden."""
    apps = steam_library.read_manifests(library)
    assert ("892970", "Valheim", "Valheim") in apps
    assert ("526870", "Satisfactory", "Satisfactory") in apps
    assert len(apps) == 5
    app = next(a for a in apps if a.appid == "892970")
    assert (app.appid, app.name, app.installdir) == ("892970", "Valheim", "Valheim")


def test_read_manifests_accents(tmp_path):
    _manifest(tmp_path, "1", "Café Ñandú", "Cafe")
    assert steam_library.read_manifests(tmp_path) == [("1", "Café Ñandú", "Cafe")]


def test_read_manifests_skips_broken_files(tmp_path, caplog):
    """Un manifiesto roto se saltea (y se loguea); los demás se leen igual."""
    _manifest(tmp_path, "1", "Bueno", "Bueno")
    (tmp_path / "appmanifest_2.acf").write_text('"AppState"\n{\n\t"appid"\t\t"2"\n')
    (tmp_path / "appmanifest_3.acf").write_bytes(b"\xff\xfe\x00basura")
    with caplog.at_level(logging.WARNING):
        apps = steam_library.read_manifests(tmp_path)
    assert apps == [("1", "Bueno", "Bueno")]
    assert caplog.records


def test_read_manifests_empty_library(tmp_path):
    assert steam_library.read_manifests(tmp_path) == []


# ---------------- main_executable: cuál es el exe del juego ----------------
def test_main_executable_prefers_the_one_named_like_the_game(tmp_path, detector):
    """Gana el que se llama como el juego, sin importar espacios, guiones ni mayúsculas."""
    game = tmp_path / "Hollow Knight"
    _exe(game / "UnityCrashHandler64.exe", size=500)
    exe = _exe(game / "sub" / "hollow_knight.exe", size=10)
    assert steam_library.main_executable(game, "Hollow Knight", detector) == str(exe)


def test_main_executable_unreal_takes_the_one_at_the_root(tmp_path, detector):
    """Satisfactory: el exe de la raíz es el que lanza Steam, no el -Shipping de adentro."""
    game = tmp_path / "Satisfactory"
    root = _exe(game / "FactoryGameSteam.exe", size=10)
    _exe(game / "FactoryGame/Binaries/Win64/FactoryGameSteam-Win64-Shipping.exe", 900)
    _exe(game / "Engine/Binaries/Win64/CrashReportClient.exe", size=900)
    _exe(game / "Mods" / "ModManager.exe", size=900)  # más grande, pero más adentro
    assert steam_library.main_executable(game, "Satisfactory", detector) == str(root)


def test_main_executable_tie_goes_to_the_biggest(tmp_path, detector):
    game = tmp_path / "Juego"
    _exe(game / "chico.exe", size=10)
    big = _exe(game / "grande.exe", size=900)
    assert steam_library.main_executable(game, "Otro nombre", detector) == str(big)


def test_main_executable_skips_ignored_names_and_dirs(tmp_path, detector):
    game = tmp_path / "Juego"
    _exe(game / "unins000.exe", size=900)
    _exe(game / "_CommonRedist" / "vcredist.exe", size=900)
    exe = _exe(game / "bin" / "x.exe", size=1)
    assert steam_library.main_executable(game, "Otro nombre", detector) == str(exe)


def test_main_executable_none_when_there_is_no_exe(tmp_path, detector):
    game = tmp_path / "Juego"
    (game / "data").mkdir(parents=True)
    (game / "data" / "x.pak").write_text("")
    assert steam_library.main_executable(game, "Juego", detector) is None


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="juegos nativos de Linux"
)
def test_main_executable_native_linux(tmp_path, detector):
    game = tmp_path / "Valheim"
    _exe(game / "UnityPlayer.so", size=900)  # bit de ejecución, pero no es el juego
    exe = _exe(game / "valheim.x86_64", size=10)
    assert steam_library.main_executable(game, "Valheim", detector) == str(exe)


# ---------------- find_games: la biblioteca entera ----------------
def test_find_games_uses_manifest_name_and_appid(library, detector):
    """(nombre, ruta, appid); sin herramientas (redist, runtime, Proton)."""
    games = steam_library.find_steam_games(library, str(library), detector)
    common = library / "common"
    assert sorted(games) == [
        ("Satisfactory", str(common / "Satisfactory" / "FactoryGameSteam.exe"), "526870"),
        ("Valheim", str(common / "Valheim" / "valheim.exe"), "892970"),
    ]  # fmt: skip


def test_find_games_from_one_game_folder_brings_only_that_game(library, detector):
    folder = library / "common" / "Valheim"
    games = steam_library.find_steam_games(library, str(folder), detector)
    assert [g[0] for g in games] == ["Valheim"]


def test_find_games_from_library_root(library, detector):
    games = steam_library.find_steam_games(library, str(library.parent), detector)
    assert sorted(g[0] for g in games) == ["Satisfactory", "Valheim"]


def test_find_games_skips_games_not_on_disk_or_without_exe(library, detector):
    _manifest(library, "1", "Desinstalado", "Desinstalado")  # sin carpeta en common/
    (library / "common" / "SoloDatos").mkdir()
    _manifest(library, "2", "Solo datos", "SoloDatos")  # carpeta sin exe
    games = steam_library.find_steam_games(library, str(library), detector)
    assert sorted(g[0] for g in games) == ["Satisfactory", "Valheim"]


def test_steam_tools_are_known():
    assert {"228980", "1070560"} <= set(steam_library.STEAM_TOOLS)


# ---------------- libraryfolders.vdf: varios discos ----------------
FOLDER = """\t"{i}"
\t{{
\t\t"path"\t\t"{path}"
\t\t"label"\t\t""
\t\t"contentid"\t\t"2185638898032424308"
\t\t"apps"
\t\t{{
\t\t\t"892970"\t\t"321863347"
\t\t}}
\t}}
"""


def _libraryfolders(steamapps: Path, *paths: str) -> None:
    """Como lo escribe Steam: una entrada por biblioteca, la principal incluida."""
    body = "".join(FOLDER.format(i=i, path=p) for i, p in enumerate(paths))
    text = f'"libraryfolders"\n{{\n{body}}}\n'
    (steamapps / "libraryfolders.vdf").write_text(text, encoding="utf-8")


@pytest.fixture
def two_disks(tmp_path):
    """Steam en `root` (solo herramientas) y los juegos en otro disco, `disk2`."""
    main = tmp_path / "root" / "steamapps"
    _game(main, "228980", "Steamworks Common Redistributables",
          "Steamworks Shared", "vcredist.exe")  # fmt: skip
    _game(main, "526870", "Satisfactory", "Satisfactory", "FactoryGameSteam.exe")
    other = tmp_path / "disk2" / "steamapps"
    _game(other, "892970", "Valheim", "Valheim", "valheim.exe")
    _libraryfolders(main, str(main.parent), str(other.parent))
    return main, other


def test_library_folders_lists_every_path(tmp_path):
    steamapps = tmp_path / "root" / "steamapps"
    steamapps.mkdir(parents=True)
    _libraryfolders(steamapps, "/home/x/.local/share/Steam", "/mnt/disk2/steam")
    assert steam_library.library_folders(steamapps) == [
        Path("/home/x/.local/share/Steam"),
        Path("/mnt/disk2/steam"),
    ]


def test_library_folders_unescapes_windows_paths(tmp_path):
    r"""En Windows Steam escribe `C:\\Program Files (x86)\\Steam` (barras escapadas)."""
    steamapps = tmp_path / "steamapps"
    steamapps.mkdir()
    _libraryfolders(steamapps, r"C:\\Program Files (x86)\\Steam", r"D:\\SteamLibrary")
    paths = [str(p) for p in steam_library.library_folders(steamapps)]
    assert paths == [r"C:\Program Files (x86)\Steam", r"D:\SteamLibrary"]


def test_library_folders_without_file_is_empty(tmp_path):
    """Una biblioteca secundaria no tiene `libraryfolders.vdf`."""
    (tmp_path / "steamapps").mkdir()
    assert steam_library.library_folders(tmp_path / "steamapps") == []


def test_library_folders_unreadable_file_is_empty(tmp_path, caplog):
    steamapps = tmp_path / "steamapps"
    steamapps.mkdir()
    (steamapps / "libraryfolders.vdf").write_bytes(b"\xff\xfe\x00roto")
    with caplog.at_level(logging.WARNING):
        assert steam_library.library_folders(steamapps) == []
    assert "libraryfolders.vdf" in caplog.text


def _names(games):
    return sorted(g[0] for g in games)


@pytest.mark.parametrize("chosen", ["root", "root/steamapps"])
def test_steam_root_brings_games_of_every_disk(two_disks, tmp_path, detector, chosen):
    main, other = two_disks
    games = steam_library.find_steam_games(main, str(tmp_path / chosen), detector)
    assert sorted(games) == [
        ("Satisfactory", str(main / "common" / "Satisfactory" / "FactoryGameSteam.exe"), "526870"),
        ("Valheim", str(other / "common" / "Valheim" / "valheim.exe"), "892970"),
    ]  # fmt: skip


def test_main_library_is_not_scanned_twice(two_disks, tmp_path, detector):
    """La principal también figura en el archivo: sus juegos no se repiten."""
    main, _ = two_disks
    games = steam_library.find_steam_games(main, str(main.parent), detector)
    assert _names(games) == ["Satisfactory", "Valheim"]


def test_one_game_folder_still_brings_only_that_game(two_disks, detector):
    main, _ = two_disks
    folder = main / "common" / "Satisfactory"
    games = steam_library.find_steam_games(main, str(folder), detector)
    assert _names(games) == ["Satisfactory"]


def test_secondary_library_alone_brings_only_its_games(two_disks, detector):
    _, other = two_disks
    games = steam_library.find_steam_games(other, str(other.parent), detector)
    assert _names(games) == ["Valheim"]


def test_missing_disk_is_skipped(two_disks, tmp_path, detector):
    """Un disco desconectado sigue en el archivo: se saltea sin romper."""
    main, other = two_disks
    _libraryfolders(main, str(main.parent), str(other.parent), "/no/montado")
    games = steam_library.find_steam_games(main, str(main.parent), detector)
    assert _names(games) == ["Satisfactory", "Valheim"]


def test_cancel_stops_before_the_next_disk(two_disks, detector):
    main, _ = two_disks
    seen = []
    games = steam_library.find_steam_games(
        main, str(main.parent), detector,
        on_progress=seen.append, cancelled=lambda: len(seen) >= 1,
    )  # fmt: skip
    assert games == []
    assert len(seen) == 1


# ---------------- ícono que guarda Steam para su biblioteca ----------------
ICON_HASH = "2f64c9a826e2c6cf3253fea4834c2e612db09143"


def _librarycache(root: Path, appid: str) -> Path:
    """Como la carpeta real: el ícono, imágenes grandes y subcarpetas con nombre de hash."""
    folder = root / "appcache" / "librarycache" / appid
    (folder / "1637482fa841381d2b9d7a88fe3dc4d9aee17485").mkdir(parents=True)
    (folder / "1637482fa841381d2b9d7a88fe3dc4d9aee17485" / "header.jpg").touch()
    (folder / "logo.png").touch()
    (folder / "library_600x900.jpg").touch()
    return folder


def test_steam_icon_is_the_jpg_named_with_a_hash(tmp_path):
    folder = _librarycache(tmp_path, "892970")
    (folder / f"{ICON_HASH}.jpg").touch()
    assert steam_library.steam_icon(tmp_path, "892970") == folder / f"{ICON_HASH}.jpg"


def test_steam_icon_none_when_steam_has_no_icon(tmp_path):
    _librarycache(tmp_path, "892970")
    assert steam_library.steam_icon(tmp_path, "892970") is None


def test_steam_icon_none_when_steam_never_saw_the_game(tmp_path):
    """Pasa con los accesos directos externos (ID de 64 bits) o un appid mal cargado."""
    _librarycache(tmp_path, "892970")
    assert steam_library.steam_icon(tmp_path, "367520") is None


@pytest.mark.skipif(sys.platform != "win32", reason="rutas de Windows")
def test_windows_root_chosen_with_forward_slashes(two_disks, tmp_path, detector):
    """QFileDialog da `C:/...` y Steam escribe `C:\\...` en libraryfolders.vdf."""
    main, other = two_disks
    escaped = [str(p).replace("\\", "\\\\") for p in (main.parent, other.parent)]
    _libraryfolders(main, *escaped)
    chosen = str(main.parent).replace("\\", "/")
    games = steam_library.find_steam_games(main, chosen, detector)
    assert _names(games) == ["Satisfactory", "Valheim"]
