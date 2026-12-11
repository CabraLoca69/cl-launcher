import logging
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

# --------- imports internos ---------
from helpers import to_skip
from platform_adapters.executables_handler import ExecutableDetector

# --------- Firmas largas ---------
type Progress = Callable[[str], None] | None
type Cancelled = Callable[[], bool]

STEAM_TOOLS = {
    "228980",
    "4183110",
    "1070560",
    "1391110",
    "1628350",
}


logger = logging.getLogger(__name__)


class SteamApp(NamedTuple):
    appid: str
    name: str
    installdir: str


def _normalize(name: str) -> str:
    return re.sub(r"[\s_-]", "", name).lower()


def find_steamapps(folder: str) -> Path | None:
    """busca donde esta steamapps, None si no encuentra"""
    path = Path(folder)

    # es un directorio?
    if not path.is_dir():
        return None

    # estoy en la carpeta
    if path.name.lower() == "steamapps":
        return path

    # busco para arriba
    for d in path.parents:
        if d.name.lower() == "steamapps":
            return d

    syms = []

    # si sigue, no lo encontro, busco para abajo
    for f in path.iterdir():
        if f.is_dir() and f.name.lower() == "steamapps":
            return f

        # guardo los symlinks, para no recorrer 2 veces todo
        if f.is_symlink():
            # ya resueltos
            syms.append(f.resolve())

    for p in syms:
        if (s := (p / "steamapps")).is_dir():
            return s

    return None


def read_manifests(steamapps: Path) -> list[SteamApp]:
    """busca los manifest y se los pasa a la interna _, junta los que salen bien"""
    apps = []
    for file in steamapps.glob("appmanifest_*.acf"):
        manifest = _read_manifest(file)
        if manifest is not None:
            apps.append(manifest)

    return apps


def _manifest_value(text: str, key: str) -> str | None:
    """Valor de `"key"  "valor"`: el primero que aparece, que es el del bloque de arriba."""
    match = re.search(rf'"{key}"\s+"([^"]*)"', text)
    return match.group(1) if match else None


def _read_manifest(path: Path) -> SteamApp | None:
    """Lee un `appmanifest_*.acf`; None (y un warning) si está roto o incompleto."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        logger.warning("No se pudo leer %s: %s", path, e)
        return None

    appid = _manifest_value(text, "appid")
    name = _manifest_value(text, "name")
    installdir = _manifest_value(text, "installdir")
    if not appid or not name or not installdir:
        logger.warning("Manifiesto incompleto, se saltea: %s", path)
        return None
    return SteamApp(appid, name, installdir)


def library_folders(steamapps: Path) -> list[Path]:
    vdf = steamapps / "libraryfolders.vdf"
    if not vdf.is_file():
        return []

    try:
        text = (vdf).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        logger.warning("No se pudo leer %s: %s", vdf, e)
        return []

    return _steam_paths(text)


def _steam_paths(text: str) -> list[Path]:
    """Busca todos los paths en el libraryfolders.vdf de steam root"""
    paths = []
    for path in re.findall(r'"path"\s+"([^"]*)"', text):
        paths.append(Path(str(path).replace("\\\\", "\\")))
    return paths


def main_executable(
    game_dir: Path, app_name: str, detector: ExecutableDetector
) -> str | None:
    """Ejecutable principal en la carpeta (juego)"""
    mejor = None
    # os.walk no rompe en rutas inexistentes, no da ninguna vuelta.
    for root, dirs, files in os.walk(game_dir):
        dirs[:] = [d for d in dirs if d.lower() not in to_skip.IGNORE_DIRS]
        for file in files:
            if to_skip.keyword(file):
                continue
            full_path = os.path.join(root, file)
            if detector.is_executable(full_path):
                # si encuentro el nombre normalizado corto antes
                if _normalize(app_name) == _normalize(detector.game_name(file)):
                    return full_path

                profundidad = len(Path(full_path).relative_to(game_dir).parts)
                # negado para que gane el mas grande con min.
                tamaño = -os.path.getsize(full_path)

                # guardo distancia relativa, tamaño, path absoluto del candidato encontrado
                g = (profundidad, tamaño, full_path)

                mejor = g if mejor is None else min(g, mejor)

    # La ruta si encontre algo, si no None
    return mejor[-1] if mejor else None


def find_steam_games(
    steamapps: Path,
    folder: str,
    detector: ExecutableDetector,
    on_progress: Progress = None,
    cancelled: Cancelled = lambda: False,
) -> list[tuple[str, str, str]]:

    if steamapps not in Path(folder).parents:
        steam_paths = library_folders(steamapps)
        if steam_paths:
            games = []
            for path in steam_paths:
                if not path.is_dir():
                    continue

                games.extend(
                    _scan_library(
                        path / "steamapps", str(path), detector, on_progress, cancelled
                    )
                )

                if cancelled():
                    return []

            return games

    return _scan_library(steamapps, folder, detector, on_progress, cancelled)


def _scan_library(
    steamapps: Path,
    folder: str,
    detector: ExecutableDetector,
    on_progress: Progress = None,
    cancelled: Cancelled = lambda: False,
) -> list[tuple[str, str, str]]:

    selected_path = Path(folder)
    found_games = []

    for app in read_manifests(steamapps):
        # reviso si me cancelaron, devuelve lista vacia
        if cancelled():
            return []

        # si no es una herramienta
        if app.appid in STEAM_TOOLS or app.installdir.startswith("Proton"):
            continue

        game_path = steamapps / "common" / app.installdir

        # si estoy donde eligio el user, o uno de sus padres
        if not (game_path == selected_path or selected_path in game_path.parents):
            continue

        # ya tenemos el path armado
        if on_progress is not None:
            on_progress(str(game_path))

        # si existe
        if not game_path.is_dir():
            continue

        # busco el ejecutable principal
        main_exe = main_executable(game_path, app.name, detector)
        if main_exe is None:
            logger.info(
                "No se encontro el ejecutable de %s en %r, ¿Existe el ejecutable?",
                app.name,
                game_path,
            )
            continue

        # lo guardo
        found_games.append((app.name, main_exe, app.appid))

    return found_games


def steam_icon(steam_root: Path, appid: str) -> Path | None:
    steamicons_path = steam_root / "appcache" / "librarycache" / appid
    hexa = "0123456789abcdef"

    if not steamicons_path.is_dir():
        return None

    f = steamicons_path.iterdir()
    for t in f:
        if not t.is_file():
            continue
        if t.suffix != ".jpg":
            continue

        name = t.stem.lower()
        if len(name) == 40 and all(c in hexa for c in name):
            return t

    return None
