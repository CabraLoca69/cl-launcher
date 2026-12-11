# Pendientes de Windows

Probado el 2026-12-05 en Windows 11, con la rama `on_tests` (`5e1a13d`) y Steam instalado (GTA V Enhanced y Wallpaper Engine).

**Anda:** el scan de la biblioteca de Steam (raíz, `steamapps` y `common`), la UI, los accesos `.lnk` (escritorio y menú Inicio), los íconos que se sacan del exe, el runner (`.exe` y `.bat` con espacios, con cwd en la carpeta del juego), `WindowsSteamLocator` (registro), `steam_icon` y cerrar desde la UI (mata el árbol de procesos).

Los bugs 1 a 4 tienen un test `xfail(strict=True)`. Al arreglar uno, su test pasa a XPASS y falla: ahí hay que sacarle el `xfail`.

## Bugs

### 1. "📁 Archivos locales" lanza el juego ✅
**Arreglado** (2026-12-11): `PathWalker._folder` abre la carpeta si la ruta es una carpeta y, si no, su `dirname`, en Windows y en Linux. Los tests corren en cualquier SO.
- **Dónde:** [paths_handler.py:13](../platform_adapters/paths_handler.py#L13). `WindowsGoToFolder` hace `os.startfile(path)` y la UI le pasa la ruta del exe ([qt_interface.py:1338](../interface_files/qt_interface.py#L1338)). Windows abre el exe, es decir, lanza el juego, y esa partida no queda registrada.
- **Ojo:** el diálogo de Propiedades le pasa una **carpeta** ([qt_interface.py:1999](../interface_files/qt_interface.py#L1999)). En Linux, `dirname` abre la carpeta de arriba ([paths_handler.py:19](../platform_adapters/paths_handler.py#L19)). Un arreglo que sirve para los dos casos: si la ruta es una carpeta se abre esa, y si no, `dirname`.
- **Test:** `tests/test_paths_handler.py::test_game_files_open_its_folder_not_the_exe` (xfail) y `test_platform_folder_opens_itself` (pasa hoy, tiene que seguir pasando).

### 2. Quitar una carpeta no oculta sus juegos de Steam ✅
**Arreglado** (2026-12-11): `delete_folder` compara las rutas normalizadas con `_norm_path` (`normcase(normpath(...))`). Falta confirmar en Windows los tres tests con `/juegos/PC` que fallaban ahí.
- **Dónde:** [file_manager.py:67](../helpers/file_manager.py#L67). `QFileDialog` devuelve `C:/Program Files (x86)/Steam`, pero los juegos de Steam se guardan con `\` (vienen de `Path`). El prefijo `"C:/.../Steam\\"` nunca coincide con `"C:\\...\\Steam\\..."`, así que no se oculta ninguno.
- **Idea:** comparar con rutas normalizadas (`os.path.normcase(os.path.normpath(...))`, o `Path(...)` y `in .parents`, que en Windows tampoco distingue mayúsculas).
- **Tests:** `tests/test_file_manager.py::test_windows_delete_folder_hides_games_saved_with_backslashes` (xfail; simula Windows con `ntpath`, así que corre también en Linux). También hoy **fallan en Windows** tres tests que ya existían y usan rutas `/juegos/PC`, porque `os.path.join` agrega `\`: `test_delete_folder_hides_only_its_games`, `test_delete_folder_does_not_touch_sibling_with_same_prefix` y `test_qt_interface.py::test_properties_dialog_renames_and_manages_folders`. Con la normalización deberían pasar.

### 3. Acceso directo de un juego con `:` en el nombre ✅
**Arreglado** (2026-12-11): `safe_filename` saca `<>:"/\|?*` del nombre del `.lnk` (escritorio y menú Inicio); el `--launch` sigue con el nombre real. Falta confirmar en Windows el test del `.lnk`.
- **Dónde:** [shortcuts_handler.py:56](../platform_adapters/shortcuts_handler.py#L56) (escritorio) y [:84](../platform_adapters/shortcuts_handler.py#L84) (menú Inicio). El nombre del juego va directo al nombre del archivo, y muchos nombres de la tienda tienen `:` ("Batman: Arkham Knight").
- **Qué pasa:** no tira error. Crea en el escritorio un archivo vacío `Batman` y el `.lnk` queda escondido en un *alternate data stream* de NTFS (`Batman: Arkham Knight Launcher.lnk:$DATA`, se ve con `dir /r`).
- **Idea:** limpiar del nombre del archivo `<>:"/\|?*` (solo del archivo: el `--launch "..."` tiene que seguir llevando el nombre real).
- **Test:** `tests/test_shortcuts_handler.py::test_windows_shortcut_for_steam_name_with_colon` (xfail, solo Windows) y `test_safe_filename_drops_chars_windows_rejects` (xfail, corre en cualquier SO).

### 4. Íconos chicos (16×16 estirados a 128)
- **Dónde:** `get_icon(path, size=(16, 16))` en [icons_handler.py:46](../platform_adapters/icons_handler.py#L46), y [data_manager.py:32](../helpers/data_manager.py#L32) y [qt_interface.py:1280](../interface_files/qt_interface.py#L1280) lo llaman sin tamaño. Después `load_qicon` lo estira a 128. Encima, `ExtractIconEx` ([icons_handler.py:54](../platform_adapters/icons_handler.py#L54)) no da más de 32×32.
- **Alternativas probadas** (las dos dan 256×256 nítido y con transparencia, sin dependencias nuevas):
  - `ctypes.windll.user32.PrivateExtractIconsW(path, 0, 256, 256, hicons, ids, 1, 0)`: reemplaza solo `ExtractIconEx`; el resto de `WindowsIconProvider` (DrawIconEx → PIL → cache) queda igual.
  - Qt: `QFileIconProvider().icon(QFileInfo(path))` da 16/32/48/256.
- **Test:** `tests/test_icons_handler.py::test_icon_the_ui_gets_is_big_enough` (xfail).

## Faltantes

### 5. El ícono de Steam es un JPG de 32×32
- **Dónde:** `steam_icon` en [steam_library.py:229](../helpers/steam_library.py#L229) devuelve `appcache/librarycache/<appid>/<sha1>.jpg`, que es de 32×32 y sin transparencia: los íconos redondos (Wallpaper Engine) quedan con las esquinas pintadas. Mejora el 16×16 pero sigue chico.
- **Lo grande existe:** `Steam/steam/games/<clienticon>.ico` trae 16 a 256. Se llama con el hash `clienticon`, no con el appid. Ese hash está como texto plano en `appcache/appinfo.vdf` (binario, versión 29, empieza con `29 44 56 07`).
- **En Windows es más simple:** usar el ícono del exe con `PrivateExtractIconsW` (bug 4), que sirve para cualquier juego.

### 6. En Windows no se puede cargar el Steam ID a mano — no es un bug
Es a propósito: ver la sección "Steam ID a mano solo en Linux" de [DECISIONES.md](DECISIONES.md).

### 7. Los juegos de Steam se lanzan por el exe, no por Steam
- **Dónde:** `WindowsRunner` ([runners_handler.py:59](../platform_adapters/runners_handler.py#L59)) ignora `steam_appid`. Muchos juegos de Steam se cierran y se relanzan a través de Steam (`SteamAPI_RestartAppIfNecessary`) o de su propio launcher: el proceso que se trackea muere enseguida y la sesión dura segundos. Falta un runner de Steam para Windows como `LinuxSteamRunner`. No lo probé con un juego real.

### 8. Un juego que no es de Steam dentro de `steamapps/common` no aparece ✅
**Arreglado** (2026-12-11): si el camino de Steam no encuentra nada, `find_games` recorre la carpeta como cualquier otra.
- **Dónde:** `find_steamapps` busca hacia arriba: cualquier carpeta dentro de `steamapps` se trata como biblioteca de Steam, y solo cuenta lo que tiene `appmanifest`. Acá pasa con Zenless Zone Zero (instalado por HoYoPlay en `steamapps/common`): elegir su carpeta no trae nada. Es un caso raro, para tener en cuenta.
- **Test:** `tests/test_file_manager.py::test_find_games_in_a_non_steam_folder_inside_steamapps` (xfail) y `test_find_games_in_a_steam_game_folder_keeps_its_appid` (pasa hoy, tiene que seguir pasando).

## Menores
- Desde el código, el `.lnk` apunta a `python.exe`, así que al lanzar se abre una consola. Congelado (`build.py`) no pasa.
- El venv que tiene las dependencias en esta PC es `.venv`. `venv` está vacío, aunque `CLAUDE.md` dice `venv`.
