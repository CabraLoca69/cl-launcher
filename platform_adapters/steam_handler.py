import sys
from pathlib import Path


class SteamLocator:
    def root(self) -> Path | None:
        raise NotImplementedError


class LinuxSteamLocator(SteamLocator):
    def root(self) -> Path | None:
        paths = [
            ".local/share/Steam",
            ".steam/steam",
            ".var/app/com.valvesoftware.Steam/.local/share/Steam",
        ]
        for path in paths:
            location = Path.home() / path
            if (location / "steamapps").is_dir():
                return location

        return None


class WindowsSteamLocator(SteamLocator):
    def root(self) -> Path | None:
        if sys.platform != "win32":
            return None
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"
            ) as key:
                return Path(winreg.QueryValueEx(key, "SteamPath")[0])
        except OSError:
            return None
