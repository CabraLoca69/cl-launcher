import logging
import os
import shutil
import subprocess
import time
from collections.abc import Callable

import psutil

# --------- imports internos -------
from data_access.datafiles import store

logger = logging.getLogger(__name__)

type Compiling = Callable[[], None] | None

REAPER_MIN_AGE_S = 5
TIMEOUT_STEAM_SEARCH = 60

INVALID_NAMES = {
    "reaper",
    "wineserver",
    "steam",
    "steamwebhelper",
    "services.exe",
    "explorer.exe",
}


def _game_dir(game_path: str) -> str | None:
    """Carpeta del juego: muchos juegos buscan sus archivos relativos a ella."""
    return os.path.dirname(game_path) or None


# __________ excepciones lanzadas __________
class LaunchError(Exception):
    pass


class SteamGameNotLaunchedError(LaunchError):
    """Se levanta si steam no lanza un juego"""


class WineNotInstalledError(LaunchError):
    """Se lanza cuando se intenta lanzar algo por wine
    y no esta disponible en el sistema"""


class GameRunner:
    def run(
        self,
        game_path: str,
        steam_appid: str | None = None,
        on_compiling: Compiling = None,
    ):
        raise NotImplementedError


class WindowsRunner(GameRunner):
    def run(self, game_path, steam_appid=None, on_compiling=None):
        return subprocess.Popen(game_path, cwd=_game_dir(game_path))


class LinuxNativeRunner(GameRunner):
    def run(self, game_path, steam_appid=None, on_compiling=None):
        return subprocess.Popen([game_path], cwd=_game_dir(game_path))


class LinuxSteamRunner(GameRunner):
    def run(self, game_path, steam_appid, on_compiling=None):
        subprocess.Popen(["steam", f"steam://rungameid/{steam_appid}"])
        p = self.find_steam_launch(steam_appid, on_compiling=on_compiling)

        if p is None:
            raise SteamGameNotLaunchedError("Steam no lanzo el juego")

        return p

    def find_steam_launch(
        self,
        appid: str,
        timeout: float = TIMEOUT_STEAM_SEARCH,
        on_compiling: Compiling = None,
    ) -> psutil.Process | None:

        deadline = time.monotonic() + timeout

        flag_aviso = False
        short_appid = int(appid)
        if short_appid > 2**32:
            short_appid = short_appid >> 32

        while time.monotonic() < deadline:
            for p in psutil.process_iter(["name", "cmdline", "create_time"]):
                cmd = p.info["cmdline"] or []
                # esta compilando
                if any(f"/shadercache/{short_appid}/" in args for args in cmd):
                    # corro el plazo y sigo
                    deadline = time.monotonic() + timeout

                    if not flag_aviso and on_compiling is not None:
                        flag_aviso = True
                        on_compiling()

                    continue

                # termino de compilar y lanzo el juego real
                if (
                    p.info["name"] == "reaper"
                    and f"AppId={short_appid}" in cmd
                    and time.time() - p.info["create_time"] >= REAPER_MIN_AGE_S
                ):
                    return p

            time.sleep(0.5)

        return None


class LinuxWineRunner(GameRunner):
    def __init__(self, wineprefix=None):
        self.wineprefix = wineprefix or os.path.expanduser("~/.wine")

    def run(self, game_path, steam_appid=None, on_compiling=None):
        game_exe = os.path.basename(game_path)  # este devuelve con el .exe

        env = os.environ.copy()
        env["WINEPREFIX"] = self.wineprefix

        if shutil.which("wine") is None:
            raise WineNotInstalledError("Wine no esta disponible, ¿Esta instalado?")

        process = subprocess.Popen(
            ["wine", game_path], env=env, cwd=_game_dir(game_path)
        )

        real_proc = self.find_real_wine_process(process.pid, game_exe)

        return real_proc or process

    # al ejecutar desde wine primero se llama a un proceso que va a crear el proceso real del juego...
    def find_real_wine_process(self, parent_pid, expected_exe):
        expected_exe = expected_exe.lower()

        for _ in range(200):  # hasta 20 segundos
            # 1. Buscar como proceso hijo (solo funciona en Wine directo)
            if psutil.pid_exists(parent_pid):
                try:
                    parent = psutil.Process(parent_pid)
                    for proc in parent.children(recursive=True):
                        if self._cmdline_matches(proc, expected_exe):
                            return proc
                except psutil.Error:
                    pass

            # 2. Buscar globalmente en cmdline (necesario para Steam/Proton)
            for proc in psutil.process_iter(["cmdline"]):
                try:
                    if self._cmdline_matches(proc, expected_exe):
                        logger.info("Proceso del juego encontrado: %s", proc)
                        return proc

                except psutil.Error:
                    continue

            time.sleep(0.1)

        return None

    def _cmdline_matches(self, proc, expected_exe):
        try:
            name = proc.name().lower()
            if name in INVALID_NAMES:
                return False

            cmd = proc.cmdline()
            if not cmd:
                return False

            last_base = os.path.basename(cmd[0]).lower()

            if expected_exe not in last_base:
                return False

            exe_path = cmd[0].lower()
            return ".wine" in exe_path or "drive_c" in exe_path

        except psutil.Error:
            return False


class LinuxSelector(GameRunner):
    def run(self, game_path, steam_appid=None, on_compiling=None):
        ext = os.path.splitext(game_path)[1].lower()
        needs_wine = ext in [".exe", ".bat", ".cmd"]

        if steam_appid is not None:
            return LinuxSteamRunner().run(game_path, steam_appid, on_compiling)

        if needs_wine:
            wineprefix = store.get_setting("wineprefix", os.path.expanduser("~/.wine"))
            return LinuxWineRunner(wineprefix).run(game_path)

        return LinuxNativeRunner().run(game_path)
