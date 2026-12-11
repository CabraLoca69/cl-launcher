import glob
import logging
import os
from typing import NamedTuple

from data_access.datafiles import ICONS_CACHE_DIR, store

# --------- imports internos -------
from helpers import to_skip
from helpers.icon_utils import icon_cache_name
from helpers.steam_library import Cancelled, Progress, find_steam_games, find_steamapps
from platform_adapters.platform_handler import PlatformHandler

logger = logging.getLogger(__name__)


class FoundGame(NamedTuple):
    name: str
    path: str
    steam_appid: str | None = None


class FileManager:
    def add_platform(
        self,
        platform_name: str,
        folder: str,
        on_progress: Progress = None,
        cancelled: Cancelled = lambda: False,
    ) -> None:
        """Crea la plataforma (o la vuelve a mostrar) y escanea su primera carpeta."""
        self.add_folder(platform_name, folder, on_progress, cancelled)

    def add_folder(
        self,
        platform_name: str,
        folder: str,
        on_progress: Progress = None,
        cancelled: Cancelled = lambda: False,
    ) -> None:
        """Agrega la carpeta y muestra sus juegos, también los que estaban ocultos."""
        games = find_games(folder, on_progress, cancelled)

        if cancelled():
            return

        # Guardando en db
        with store.transaction():
            store.add_platform(platform_name)
            store.add_folder(platform_name, folder)
            self._save_games(platform_name, games, revive=True)

    def add_game(self, platform_name: str, exe_path: str) -> tuple[bool, str]:
        name = PlatformHandler().get("exedetect").game_name(exe_path)
        if not store.add_game(platform_name, name, exe_path):
            return False, f"Ya existe un juego llamado '{name}' en esta plataforma."
        return True, name

    def delete_game(self, platform_name: str, game_name: str) -> None:
        """Oculta el juego (sus horas se conservan) y borra su ícono cacheado."""
        game = store.get_game(platform_name, game_name)
        if game:
            self.remove_game_icon(game.path)
        store.hide_game(platform_name, game_name)

    def delete_folder(self, platform_name: str, folder_path: str) -> list[str]:
        prefix = os.path.join(
            _norm_path(folder_path), ""
        )  # con separador: /PC no incluye /PC2
        removed = [
            g.name
            for g in store.list_games(platform_name)
            if _norm_path(g.path).startswith(prefix)
        ]
        for name in removed:
            self.delete_game(platform_name, name)
        store.remove_folder(platform_name, folder_path)
        return removed

    def delete_platform(self, platform_name: str) -> None:
        for game in store.list_games(platform_name):
            self.remove_game_icon(game.path)
        store.hide_platform(platform_name)

    def rename_platform(self, old_name: str, new_name: str) -> bool:
        return store.rename_platform(old_name, new_name)

    def scan_for_games(
        self,
        platform_name: str,
        on_progress: Progress = None,
        cancelled: Cancelled = lambda: False,
    ) -> None:
        """Busca juegos nuevos en todas las carpetas. Los que se borraron siguen ocultos."""
        games: list[FoundGame] = []
        folders = store.list_folders(platform_name)

        for f in folders:
            games.extend(find_games(f, on_progress, cancelled))

        if cancelled():
            return

        self._save_games(platform_name, games, revive=False)

    def _save_games(
        self, platform_name: str, games: list[FoundGame], revive: bool = False
    ) -> None:
        """Guarda los juegos"""
        with store.transaction():
            store.upsert_games(platform_name, [(g.name, g.path) for g in games], revive)
            store.set_steam_appids(
                platform_name,
                {g.path: g.steam_appid for g in games if g.steam_appid is not None},
            )

    def remove_game_icon(self, game_path: str) -> None:
        if not game_path:
            return
        pattern = os.path.join(ICONS_CACHE_DIR, icon_cache_name(game_path) + ".*")
        for icon_file in glob.glob(pattern):
            try:
                os.remove(icon_file)
            except OSError as e:
                logger.warning("No se pudo eliminar %s: %s", icon_file, e)


def _norm_path(path: str) -> str:
    norm = os.path.normpath(path)
    return os.path.normcase(norm)


def find_games(
    folder: str, on_progress: Progress = None, cancelled: Cancelled = lambda: False
) -> list[FoundGame]:

    steamapps = find_steamapps(folder)
    if steamapps:
        games = [
            FoundGame(*t)
            for t in find_steam_games(
                steamapps,
                folder,
                PlatformHandler().get("exedetect"),
                on_progress=on_progress,
                cancelled=cancelled,
            )
        ]

        if games:
            return games

    return _walk_games(folder, on_progress, cancelled)


def _walk_games(
    folder: str, on_progress: Progress = None, cancelled: Cancelled = lambda: False
) -> list[FoundGame]:
    """juegos encontrados en la carpeta (sin steam_appid)"""
    if not os.path.isdir(folder):
        return []
    detector = PlatformHandler().get("exedetect")
    found = []
    for root, dirs, files in os.walk(folder):
        if cancelled():
            return []

        if on_progress is not None:
            on_progress(root)

        dirs[:] = [d for d in dirs if d.lower() not in to_skip.IGNORE_DIRS]
        for file in files:
            if to_skip.keyword(file):
                continue
            full_path = os.path.join(root, file)
            if detector.is_executable(full_path):
                found.append(FoundGame(detector.game_name(file), full_path))

    return found
