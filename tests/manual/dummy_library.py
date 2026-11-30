"""Arma una biblioteca de juegos falsa y grande para probar el escaneo bajo carga.

No es un test de pytest (no se corre solo): genera carpetas para escanear a mano
desde la UI y ver cómo se comporta con miles de juegos.

Uso (con el venv activo, desde la raíz del proyecto):
    python tests/manual/dummy_library.py /mnt/ssd/cl_dummy
    python tests/manual/dummy_library.py /mnt/ssd/cl_dummy --scale 3 --force

Genera dos bibliotecas, para probar los dos caminos del escaneo:
    <destino>/generico/          recorrido de carpetas (`_walk_games`)
    <destino>/steam/steamapps/   biblioteca de Steam por manifiestos

Los ejecutables con ícono son hardlinks a los `.exe` de Wine que trae Proton
(buscaminas, notepad, regedit...): miles de "juegos" con ícono propio sin ocupar
espacio, y el launcher los extrae uno por uno con wrestool como con un juego real.
Si no encuentra Wine, los exes quedan sin ícono (el genérico del launcher).

Para borrarla: `rm -rf <destino>` (o `--force` la regenera).
"""

import argparse
import os
import random
import shutil
import sys
from pathlib import Path

MARKER = ".cl_dummy"  # solo se borra con --force una carpeta que tenga esta marca

ICON_EXES = (
    "winemine",
    "notepad",
    "winecfg",
    "regedit",
    "wordpad",
    "iexplore",
    "taskmgr",
    "winefile",
    "cmd",
    "hh",
)
WINE_DIRS = (
    "/usr/share/steam/compatibilitytools.d",
    "~/.steam/steam/steamapps/common",
    "~/.local/share/Steam/steamapps/common",
    "~/.steam/steam/compatibilitytools.d",
)

ADJ = ["Neon", "Hollow", "Quiet", "Ashen", "Iron", "Crimson", "Lost", "Silent",
       "Broken", "Eternal", "Pixel", "Feral", "Sunken", "Wild", "Última", "Café",
       "Ñandú", "Fröhlich", "Échos", "Über", "Dark", "Tiny", "Mega", "Cursed"]  # fmt: skip
NOUN = ["Circuit", "Harbor", "Kingdom", "Drift", "Orchard", "Forge", "Saga",
        "Dungeon", "Frontier", "Signal", "Crown", "Abyss", "Garden", "Protocol",
        "Odyssey", "Tactics", "Legends", "Run", "Simulator", "Chronicles"]  # fmt: skip
WEIRD = [  # nombres de carpeta y de exe raros
    "Tom Clancy's: Rainbow-Six (Edición GOTY) [v1.0.3]",
    "ゲーム・オブ・ザ・イヤー",
    "Juego con un nombre absurdamente largo que no entra en ningún lado y sigue y sigue",
    "   espacios   ",
    "punto.final.",
    "🎮 Emoji Quest",
]

# Lo que trae cada motor además del exe principal (archivos vacíos)
UNITY_DATA = ["level0", "level1", "sharedassets0.assets", "resources.assets",
              "resources.resS", "globalgamemanagers", "Managed/Assembly-CSharp.dll",
              "Managed/UnityEngine.dll", "Plugins/x86_64/steam_api64.dll",
              "StreamingAssets/aa/catalog.json"]  # fmt: skip
ASSET_EXT = ("bank", "dds", "ogg", "bin", "pak", "assets", "wem", "bnk", "uasset")
UNREAL_DATA = ["Content/Paks/pakchunk0-WindowsNoEditor.pak",
               "Content/Movies/intro.bk2", "Binaries/Win64/tbb.dll",
               "Config/DefaultEngine.ini"]  # fmt: skip


class Builder:
    def __init__(self, root: Path, seed: int):
        self.root = root
        self.rng = random.Random(seed)
        self.icons = self._copy_icon_exes()
        self.files = 0
        self.used_names: set[str] = set()

    # ---------------- piezas ----------------
    def _copy_icon_exes(self) -> list[Path]:
        """Copia una vez los exes de Wine con ícono; después se enlazan."""
        found: dict[str, Path] = {}
        for base in WINE_DIRS:
            base_path = Path(base).expanduser()
            if not base_path.is_dir():
                continue
            for wine_dir in base_path.glob("*/files/lib/wine/x86_64-windows"):
                for name in ICON_EXES:
                    exe = wine_dir / f"{name}.exe"
                    if name not in found and exe.is_file():
                        found[name] = exe
        target = self.root / "_iconos"
        target.mkdir(parents=True)
        copies = []
        for name, exe in sorted(found.items()):
            copy = target / f"{name}.exe"
            shutil.copyfile(exe, copy)
            copies.append(copy)
        return copies

    def touch(self, path: Path, executable: bool = False) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        if executable:
            os.chmod(path, 0o755)
        self.files += 1

    def exe(self, path: Path, with_icon: bool = True) -> None:
        """Un exe: hardlink a uno de Wine (con ícono) o vacío (sin ícono)."""
        path.parent.mkdir(parents=True, exist_ok=True)
        if with_icon and self.icons:
            source = self.rng.choice(self.icons)
            try:
                os.link(source, path)
            except OSError:  # el disco no soporta hardlinks
                shutil.copyfile(source, path)
            os.chmod(path, 0o755)
            self.files += 1
        else:
            self.touch(path, executable=True)

    def name(self) -> str:
        """Nombre único. Las combinaciones son pocas: al repetirse, una secuela más."""
        base = f"{self.rng.choice(ADJ)} {self.rng.choice(NOUN)}"
        n, sequel = base, 2
        while n in self.used_names:
            n = f"{base} {sequel}"
            sequel += 1
        self.used_names.add(n)
        return n

    # ---------------- un juego, según el motor ----------------
    def game(self, folder: Path, exe_name: str) -> None:
        kind = self.rng.choice(["unity", "unity", "unreal", "unreal", "godot",
                                "linux", "dos", "eac"])  # fmt: skip
        getattr(self, f"_{kind}")(folder, exe_name)
        for i in range(self.rng.randint(20, 250)):  # assets: lo que pesa recorrer
            sub = self.rng.choice(("assets", "assets/audio", "assets/tex", "locale"))
            self.touch(folder / sub / f"{i:04d}.{self.rng.choice(ASSET_EXT)}")
        if self.rng.random() < 0.5:  # redistribuibles: se podan
            self.exe(folder / "_CommonRedist/vcredist/2019/VC_redist.x64.exe", False)
            self.exe(folder / "_CommonRedist/DirectX/Jun2010/DXSETUP.exe", False)
        if self.rng.random() < 0.3:
            self.exe(folder / "unins000.exe", False)

    def _unity(self, folder: Path, exe_name: str) -> None:
        self.exe(folder / f"{exe_name}.exe")
        if self.rng.random() < 0.2:  # se escapa al filtro: un "juego" basura
            self.exe(folder / "UnityCrashHandler64.exe", False)
        for f in UNITY_DATA:
            self.touch(folder / f"{exe_name}_Data" / f)

    def _unreal(self, folder: Path, exe_name: str) -> None:
        short = exe_name.replace(" ", "")
        self.exe(folder / f"{short}.exe")  # el chico de la raíz, el que lanza Steam
        self.exe(folder / f"{short}/Binaries/Win64/{short}-Win64-Shipping.exe", False)
        self.exe(folder / "Engine/Binaries/Win64/CrashReportClient.exe", False)
        for f in UNREAL_DATA:
            self.touch(folder / short / f)
        for i in range(self.rng.randint(5, 25)):
            self.touch(folder / short / f"Content/Paks/pakchunk{i}.pak")

    def _godot(self, folder: Path, exe_name: str) -> None:
        self.exe(folder / f"{exe_name}.exe")
        self.touch(folder / f"{exe_name}.pck")

    def _linux(self, folder: Path, exe_name: str) -> None:
        """Nativo de Linux: binario sin extensión y .so con bit de ejecución."""
        slug = exe_name.lower().replace(" ", "_")
        self.touch(folder / f"{slug}.x86_64", executable=True)
        self.touch(folder / "start.sh", executable=True)
        for lib in ("libsteam_api.so", "UnityPlayer.so", "libfmod.so.13"):
            self.touch(folder / "lib" / lib, executable=True)

    def _dos(self, folder: Path, exe_name: str) -> None:
        """Juego viejo: un montón de exes chicos (setup, config, herramientas)."""
        self.exe(folder / f"{exe_name.split()[0].upper()[:8]}.EXE")
        for tool in (
            "SETUP.EXE",
            "INSTALL.EXE",
            "CONFIG.EXE",
            "SOUND.EXE",
            "EDITOR.EXE",
        ):
            self.exe(folder / tool, False)
        for i in range(30):
            self.touch(folder / f"DATA{i:03d}.DAT")

    def _eac(self, folder: Path, exe_name: str) -> None:
        """Con anti-cheat: el de la raíz es el lanzador; el juego real está adentro."""
        self.exe(folder / f"{exe_name.replace(' ', '')}.exe")
        self.exe(folder / "Game/Binaries/Win64/RealGame.exe", False)
        self.exe(folder / "EasyAntiCheat/EasyAntiCheat_EOS_Setup.exe", False)
        self.touch(folder / "EasyAntiCheat/Settings.json")

    # ---------------- biblioteca genérica ----------------
    def generic(self, games: int) -> None:
        base = self.root / "generico"
        for _ in range(games):
            n = self.name()
            self.game(base / n, n)
        for i in range(20):  # 20 juegos cuyo exe se llama "Game.exe"
            self.exe(base / f"Indie {i:02d}" / "Game.exe")
        for n in WEIRD:
            self.game(base / n, n)
        deep = base / "Muy" / "/".join(f"nivel{i}" for i in range(20))
        self.game(deep / "Enterrado", "Enterrado")  # 22 carpetas de profundidad
        (base / "Carpeta vacía").mkdir()
        ntfs = base / "Copiado de NTFS"  # todo con bit de ejecución, como en NTFS
        for f in UNITY_DATA + ["Copiado.exe", "readme.md", "music.ogg", "save.sav"]:
            self.touch(ntfs / f, executable=True)
        (base / "link roto.exe").symlink_to(base / "no existe.exe")
        for i in range(200):  # mods, capturas y basura suelta
            self.touch(base / "Mods y cosas" / f"captura_{i:04d}.png")

    # ---------------- biblioteca de Steam ----------------
    def steam(self, games: int) -> dict[str, int]:
        steamapps = self.root / "steam" / "steamapps"
        stats = {"instalados": 0, "sin_carpeta": 0, "sin_exe": 0, "rotos": 0}
        appid = 100000
        for _ in range(games):
            appid += self.rng.randint(1, 500)
            n = self.name()
            installdir = n if self.rng.random() < 0.8 else f"{n.split()[0]}_{appid}"
            self.manifest(steamapps, str(appid), n, installdir)
            self.game(steamapps / "common" / installdir, n)
            stats["instalados"] += 1
        tools = [("228980", "Steamworks Common Redistributables", "Steamworks Shared"),
                 ("1070560", "Steam Linux Runtime 1.0 (scout)", "SteamLinuxRuntime"),
                 ("1628350", "Steam Linux Runtime 3.0 (sniper)", "SteamLinuxRuntime_sniper"),
                 ("2805730", "Proton 9.0", "Proton 9.0"),
                 ("1493710", "Proton Experimental", "Proton - Experimental")]  # fmt: skip
        for tool_id, tool_name, tool_dir in tools:
            self.manifest(steamapps, tool_id, tool_name, tool_dir)
            for i in range(40):
                self.exe(steamapps / "common" / tool_dir / f"bin/tool{i}.exe", False)
        for i in range(25):  # desinstalados: manifiesto sin carpeta
            self.manifest(steamapps, str(900000 + i), f"Desinstalado {i}", f"Nada{i}")
            stats["sin_carpeta"] += 1
        for i in range(10):  # carpeta sin exe (solo datos)
            self.manifest(steamapps, str(910000 + i), f"Solo datos {i}", f"Datos{i}")
            for j in range(20):
                self.touch(steamapps / "common" / f"Datos{i}" / f"chunk{j}.pak")
            stats["sin_exe"] += 1
        (steamapps / "appmanifest_920000.acf").write_text('"AppState"\n{\n\t"appid"')
        (steamapps / "appmanifest_920001.acf").write_bytes(b"\xff\xfe\x00basura")
        stats["rotos"] = 2
        for prefix in range(150):  # prefijos de Proton: llenos de exes de Windows
            system32 = (
                steamapps / f"compatdata/{200000 + prefix}/pfx/drive_c/windows/system32"
            )
            for i in range(40):
                self.exe(system32 / f"sys{i:02d}.exe", False)
        for i in range(100):
            self.touch(steamapps / f"shadercache/{300000 + i}/fozpipelinesv6/cache.foz")
        return stats

    def manifest(self, steamapps: Path, appid: str, name: str, installdir: str) -> None:
        steamapps.mkdir(parents=True, exist_ok=True)
        text = (
            f'"AppState"\n{{\n\t"appid"\t\t"{appid}"\n\t"universe"\t\t"1"\n'
            f'\t"name"\t\t"{name}"\n\t"StateFlags"\t\t"4"\n'
            f'\t"installdir"\t\t"{installdir}"\n\t"InstalledDepots"\n\t{{\n'
            f'\t\t"{appid}1"\n\t\t{{\n\t\t\t"manifest"\t\t"123"\n\t\t}}\n\t}}\n}}\n'
        )
        (steamapps / f"appmanifest_{appid}.acf").write_text(text, encoding="utf-8")
        self.files += 1


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("destino", type=Path)
    parser.add_argument("--scale", type=float, default=1.0, help="1 ≈ 600 mil archivos")
    parser.add_argument("--seed", type=int, default=69)
    parser.add_argument("--force", action="store_true", help="borra y regenera")
    args = parser.parse_args()

    root: Path = args.destino.expanduser().resolve()
    if root.exists():
        if not args.force:
            sys.exit(f"{root} ya existe (usá --force para regenerarla)")
        if not (root / MARKER).exists():
            sys.exit(f"{root} no es una biblioteca de prueba: no la borro")
        shutil.rmtree(root)
    root.mkdir(parents=True)
    (root / MARKER).touch()

    builder = Builder(root, args.seed)
    print(f"íconos de Wine: {len(builder.icons) or 'ninguno (exes sin ícono)'}")
    builder.generic(int(3000 * args.scale))
    stats = builder.steam(int(1500 * args.scale))

    print(f"\n{builder.files:,} archivos en {root}".replace(",", "."))
    print(f"\n  {root / 'generico'}")
    print("    → recorrido de carpetas: miles de juegos, algo de basura que se escapa")
    print("      (UnityCrashHandler64, los SETUP de DOS) y un solo 'Game' para 20.")
    print(f"\n  {root / 'steam'}")
    print(f"    → por manifiestos: tienen que salir exactamente {stats['instalados']}")
    print(
        f"      (sin {stats['sin_carpeta']} desinstalados, {stats['sin_exe']} sin exe,"
    )
    print(f"      5 herramientas, {stats['rotos']} manifiestos rotos ni compatdata).")


if __name__ == "__main__":
    main()
