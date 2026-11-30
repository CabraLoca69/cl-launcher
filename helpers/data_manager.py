import os

# --------- imports internos -------
from data_access.datafiles import ICONS, store
from platform_adapters.platform_handler import PlatformHandler

FAVORITES_LIMIT = 6


class DataManager:
    def collect_platform_data(
        self, platform_name: str, with_icons: bool = True
    ) -> dict:
        """Juegos visibles de la plataforma, en el orden de la lista."""
        games = [
            {
                "name": g.name,
                "path": g.path,
                "icon": self.game_icon(g.path) if with_icons else None,
            }
            for g in store.list_games(platform_name)
        ]
        return {"platform": platform_name, "grouped": games}

    def game_icon(self, path: str) -> str:
        """Icono de un juego, lo saca del exe (o de nuestro cache) o devuelve el generico (si no tenia)."""
        icon = PlatformHandler().get("icons").get_icon(path)
        return icon or os.path.join(ICONS, "no_icon.ico")

    def toggle_favorite(
        self, platform_name: str, game_name: str, limit: int = FAVORITES_LIMIT
    ) -> tuple[bool, str]:
        game = store.get_game(platform_name, game_name)
        if game is None:
            return False, f"Juego '{game_name}' no encontrado."
        if game.favorite:
            store.set_favorite(platform_name, game_name, False)
            return True, f"Juego '{game_name}' eliminado de favoritos."
        if len(store.list_favorites(platform_name)) >= limit:
            return False, f"Solo se permiten {limit} favoritos por plataforma."
        store.set_favorite(platform_name, game_name, True)
        return True, f"Juego '{game_name}' agregado a favoritos."
