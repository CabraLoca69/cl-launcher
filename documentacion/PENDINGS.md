## Resumen de lo que ya está marcado como "cuidado"

- `helpers/icon_utils.py` vs `helpers/qicon_utils.py`: separados a propósito. `icon_utils` es lo que no depende de Qt (`icon_cache_name`, `ico_to_png`) y lo usan `file_manager`, `icons_handler` y `shortcuts_handler`; `qicon_utils` es lo de Qt. No borrar `icon_utils`: sin él la app no arranca.

- `data_access/cloudsync.py`: la lógica de "mezclar sin pisar" vive en `store.import_sessions` (`data_access/store.py`), no en cloudsync. Cloudsync solo baja el backup, lo traduce a sesiones (`sessions_from_payload`, que también lee el formato viejo con `sessions_from_v1`) y sube `store.export_sessions()` (`sync_once`). Un cambio en cómo se mezclan las horas va en el store.

- Escaneo: `file_manager.find_games` (no toca la DB) decide entre `steam_library.find_games` (si la carpeta está dentro de un `steamapps`) y `_walk_games` (recorrido genérico). Lo que se saltea (carpetas y palabras) está en `helpers/to_skip.py`; las herramientas de Steam en `steam_library.STEAM_TOOLS`.


## Refactors pendientes / deuda técnica conocida
- Cloud se llama igual sin credentials incluso deja activarlo y queda activo... (probar)

# A implementar
- quitar acc directos y menu de inicio?
- **intentar hacer un CLI lindo.**

Idea para la interfaz (Le toca a Claude):
Que el total de horas del "mes" se calcule en base a la cantidad de horas posibles para llenar la barrita 
por ej:
  jugar 330hrs en 30 dias llenaria casi media barra (320/30*24)

# Reparar
hacer bien lo de agregar steam_id (se ve horrible)

# Bibliotecas de Steam: lo que falta
- **Hecho (2026-12-03): varios discos.** Elegir la raíz de Steam (o su `steamapps`) lee `libraryfolders.vdf` (`steam_library.library_folders`) y escanea cada biblioteca; en esta PC `~/.local/share/Steam` y `~/.steam/steam` traen 13 juegos de 3 discos. Elegir la carpeta de un juego o una biblioteca secundaria sigue igual.
  - **Queda:** elegir `~/.steam` (la carpeta de arriba) no encuentra `steamapps` (adentro solo hay symlinks: `steam`, `root`), así que cae en el recorrido genérico y trae 1 "juego" suelto. `find_steamapps` podría probar también `<carpeta>/steam/steamapps` o `<carpeta>/root/steamapps`.
  - Además el diálogo de carpetas no muestra las ocultas (`.steam`, `.local`): se puede escribir la ruta a mano. Mejor: que "Agregar plataforma" detecte Steam instalado y lo ofrezca (parte de UI).

## Qué es "herramienta" (no hardcodear appids) — PRÓXIMO, plan armado 2026-12-05
`STEAM_TOOLS` se va a quedar siempre corta. Steam guarda el **tipo** de cada app en `<raíz de Steam>/appcache/appinfo.vdf` (`appinfo` → `common` → `type`). La raíz ya se obtiene con `PlatformHandler().get("steam").root()`.
- **Verificado 2026-12-05 en esta PC** (archivo de 2,8 MB, 1086 apps, leerlo entero tarda 20 ms): 1070560, 228980, 1161040 (Proton BattlEye Runtime), 1391110, 4183110 y 1628350 son `Tool`; Valheim, Sea of Thieves y PAYDAY 2 son `Game`; Wallpaper Engine es `Application`.
- **`toolmanifest.vdf` solo no alcanza:** lo tienen los Steam Linux Runtime, pero no Steamworks Common Redistributables (228980) ni Proton BattlEye Runtime (1161040). Sirve de respaldo.
- **Ojo:** el tipo no es perfecto (algunos `Tool` viejos de Valve son episodios de Half-Life 2). Saltear solo `tool` y `config`; dejar `game`, `application`, `demo`, `beta`. Comparar en minúscula.

### Formato (versión `0x07564429`, todo little-endian)
1. **Encabezado (16 bytes):** versión `uint32` (tiene que ser `0x07564429`; otra → no leer), universe `uint32` (no importa), offset de la tabla de strings `int64`.
2. **Tabla de strings** (en ese offset, al final del archivo): cantidad `uint32`, después cada string terminado en `\0`. Las claves del árbol son el **índice** en esta tabla.
3. **Entradas, desde el byte 16:** `appid uint32`, `tamaño uint32`, y `tamaño` bytes de contenido. `appid == 0` marca el final. La siguiente entrada está en `pos + 8 + tamaño`: las apps que no interesan **se saltean sin leerlas**.
4. **Árbol de la app:** empieza 60 bytes dentro del contenido (`pos + 8 + 60`; antes hay estado, fecha, token, dos sha1 y change number). Cada elemento empieza con un byte de tipo: `0x00` abre un bloque (clave, y después hijos hasta `0x08`), `0x01` texto (clave + string terminado en `\0`), `0x02` `int32`, `0x07` `uint64`, `0x08` cierra el bloque. La clave es un `uint32` (índice en la tabla). Un tipo desconocido → archivo no soportado.

### Plan, de a un paso, cada uno con sus tests (los escribe Claude; el código, el dueño)
Módulo nuevo `helpers/steam_appinfo.py`, tests en `tests/test_steam_appinfo.py` con un `appinfo.vdf` falso armado en `tmp_path` con el mismo formato.
1. `_read_strings(data: bytes) -> list[str]`: encabezado + tabla. Herramientas: `struct.unpack_from("<IIq", data, 0)`, `bytes.index(b"\0", desde)`.
2. `_read_kv(data: bytes, pos: int, strings: list[str]) -> tuple[dict, int]`: el árbol y dónde terminó; recursiva para `0x00`.
3. `app_types(appinfo: Path, appids: set[str]) -> dict[str, str]`: recorre las entradas saltando las no pedidas, devuelve los tipos en minúscula. Archivo inexistente, otra versión o roto (`struct.error`, `IndexError`, `ValueError`) → warning y `{}`.
4. Usarlo en `_scan_library` (`helpers/steam_library.py`): saltear `tool`/`config`; sin tipo, el respaldo de hoy (`STEAM_TOOLS`, `installdir` que empieza con `Proton`) + carpeta con `toolmanifest.vdf`.

## Lanzar por Steam (ya se hace) y la búsqueda del proceso
`LinuxWineRunner.run` (`platform_adapters/runners_handler.py:50`) lanza con `steam://rungameid/<appid>` si el juego tiene appid. **Ahora el escaneo le pone appid a todos los juegos de Steam**, así que todos pasan por ahí. Después `find_real_wine_process` busca el proceso del juego hasta 20 s:
- **Puede no encontrarlo nunca con Proton.** Pide que la ruta tenga `.wine` o `drive_c`, pero un juego de Steam/Proton corre desde `steamapps/common`, que Proton ve como `Z:\home\...\Valheim\valheim.exe`. Si no lo encuentra, a los 20 s devuelve el proceso `steam` del comando, que termina enseguida → la sesión se cierra sola con 0 minutos. **A verificar:** abrir un juego desde Steam y mirar `pgrep -af valheim` y `pgrep -af "AppId="`.
- **Verificado (2026-12-01):** de los 3 procesos con `AppId=` (launch-client, supervisor, reaper), solo el reaper tiene `AppId=<id>` como argumento suelto de su cmdline; elegir por `name == "reaper"` + `f"AppId={id}" in cmdline` (lista, no substring). Muere al cerrar el juego y al Detener desde Steam. Probado con Valheim (`892970`) y un acceso directo externo. **Accesos directos externos:** el ID guardado es de 64 bits, `(AppId << 32) | 0x02000000`; el reaper muestra `int(steam_appid) >> 32`.
- **Sombreadores (verificado 2026-12-01):** si hay que compilar, primero aparece un reaper con el AppId que muere a los 1-2 s, después `fossilize_replay` (cmdline con `shadercache/<appid>/`) y recién al terminar el reaper del juego. No tomar el primer reaper que aparezca.
- **Mejor señal para Steam:** Steam lanza todo con `…/ubuntu12_32/reaper SteamLaunch AppId=<appid> -- <comando>`. El `reaper` vive mientras viva el juego (y sus hijos). Buscar el proceso cuya cmdline tenga `AppId=<appid>` y esperar ese: no depende del nombre del exe ni de la ruta. Hoy `reaper` está en `INVALID_NAMES` justamente al revés.
- **Costo de la búsqueda:** 10 veces por segundo recorre **todos** los procesos (~500) y a cada uno le pide `name()` y `cmdline()` aparte. `psutil.process_iter(["name", "cmdline"])` + `proc.info` lee una sola vez por proceso; y alcanza con cada 0,5 s.
- **El lock (hecho 2026-12-02):** `runner.run(...)` ya corre fuera del lock en `_run_session` (`helpers/games_launcher.py`), así que los 20 s de `find_real_wine_process` (Wine) y la espera del reaper (Steam) no bloquean otros lanzamientos. **Queda:** mientras busca, la UI no muestra nada "en curso" (la sesión se abre recién cuando el runner devuelve el proceso). Idea: un evento `game_launching` en el bus al reservar, que la UI muestre hasta `game_started`/`game_failed` (parte visual: Claude).
- **20 s puede ser poco:** si Steam actualiza el juego o compila shaders antes de abrirlo, tarda minutos. Con el `reaper` no hace falta adivinar: aparece apenas Steam arranca el lanzamiento.

# Escaneo genérico: exes con el mismo nombre se pisan
`upsert_game` hace `ON CONFLICT(platform_id, name) DO UPDATE SET path = ...` (`data_access/store.py`): dos exes con el mismo nombre en distintas carpetas quedan como **un solo juego** con la ruta del último. Con la biblioteca de prueba: 5019 exes → 2698 juegos (20 `Game.exe` distintos → 1 "Game"). Pasa con juegos indie reales (`Game.exe`, `start.sh`, `launcher`). Opciones: nombre con la carpeta (`Game (Indie 03)`) cuando el exe tiene un nombre genérico, o usar el nombre de la carpeta del juego en vez del exe.

# Íconos de Steam — HECHO (2026-12-05)
`DataManager.game_icon(path, steam_appid)` (`helpers/data_manager.py`) usa primero el ícono que Steam guarda en `<raíz>/appcache/librarycache/<appid>/<40 hex>.jpg` (`steam_library.steam_icon`), y si no, el del exe. La raíz sale de `PlatformHandler().get("steam").root()` (`platform_adapters/steam_handler.py`: rutas usuales en Linux, registro `HKCU\Software\Valve\Steam\SteamPath` en Windows). La UI pasa el appid al cargar íconos y lo vuelve a pedir al cargar un Steam ID a mano (`_reload_icon`). Verificado con la biblioteca real: los 13 juegos muestran el de Steam (Sea of Thieves ya no muestra Easy Anti-Cheat).
- **Queda:**
  - `WindowsSteamLocator.root()` no se probó en Windows (en Linux su test se saltea).
  - El ícono es de 32x32: para el panel grande puede verse pixelado. En la misma carpeta están `logo.png`, `library_600x900.jpg` y `library_hero.jpg` (no en todos los juegos).
  - Sin Steam instalado (biblioteca copiada): se usa el del exe. Idea: el del **exe más grande** de la carpeta del juego (funciona con Sea of Thieves, pero es heurística).
  - Los accesos directos externos (ID de 64 bits) no tienen carpeta en `librarycache`: usan el ícono del exe.

# Steam ID: lo que falta
Al escanear una biblioteca de Steam el appid ya se guarda solo (`store.set_steam_appids`). Falta cubrir los juegos que no vienen de un escaneo de Steam:
- **Juegos agregados antes del cambio:** re-escanear la plataforma ya les pone el appid (por ruta, sin pisar uno cargado a mano).
- **De respaldo al lanzar:** el ID solo se usa en `LinuxWineRunner.run` (`platform_adapters/runners_handler.py:47`). Si `game.steam_appid` está vacío, deducirlo ahí: subir desde `game.path` hasta `common/` dentro de un `steamapps`, la carpeta que cuelga de `common` es el `installdir`, y buscar el manifiesto con ese `installdir` (`steam_library.read_manifests`).
- **Carga manual cómoda** (exe en otra carpeta, accesos directos, mods):
  - **Pegar el link de la tienda** en vez del número: sacar el ID de `store.steampowered.com/app/367520/...` con el regex `/app/(\d+)`; aceptar también el número solo.
  - **Elegir de una lista:** con `read_manifests` ya se tiene la lista de instalados (nombre + ID). El diálogo puede ser un buscador ("Hollow Knight · 367520") en vez de un campo vacío.
  - **Último recurso:** la API pública de la tienda (`store.steampowered.com/api/storesearch/?term=...`). Necesita internet y desambiguar.
- **Mayúsculas:** en Linux comparar `installdir` tal cual; en Windows sin distinguir mayúsculas.
- **Validar el ID cargado a mano** (`_set_steam_id` en `qt_interface.py`): hoy se guarda cualquier texto. Un ID no numérico rompe `int(appid)` al lanzar (`LinuxSteamRunner.find_steam_launch`). `strip()` + `isdigit()` antes de guardar.

## Parte visual (la hace Claude)
- Si no se detectó, un botón "Vincular con Steam" que abra el buscador de arriba (cuando exista).

# Publicar la app de OAuth (Google Cloud)
- Las páginas para Google (inicio, privacidad y términos) están en `web/` y se publican con Cloudflare Pages en `launcher.cl-soluciones.dev`. Si cambia lo que la app sube a Drive o los permisos (`SCOPES` en `data_access/cloudsync.py`), actualizar `web/privacidad.html`.

# load_qicon convierte el .ico a png en cada llamada (backend)
`load_qicon` (`helpers/qicon_utils.py:15`) en Linux llama a `ico_to_png` **cada vez**, aunque el png ya exista: con miles de juegos sin ícono reescribe `no_icon.png` miles de veces (era ~1,5 s de los cuelgues al cambiar de pestaña). La UI ya lo esquiva con una caché de QIcon por archivo (`_icon_from_file` en `interface_files/qt_interface.py`), pero conviene que `ico_to_png` no convierta si el png ya está y es más nuevo que el .ico.

# Steam en Linux: después de `LinuxSteamRunner` (2026-12-01)
`LinuxSteamRunner.find_steam_launch` (`platform_adapters/runners_handler.py`) ya espera el reaper y estira el plazo mientras corre `fossilize_replay` del appid. Queda:
- **Hecho (2026-12-02):** la búsqueda corre fuera del lock (reserva en `GameLauncherController.launching`), y el aviso "⚙ compilando sombreadores…" sale una vez por lanzamiento (`on_compiling` → evento `game_compiling` → barra de consola).
- **Problema conocido: el plazo de `TIMEOUT_STEAM_SEARCH`.** Mide desde el `steam://rungameid` hasta que aparece el reaper; solo la compilación lo estira. Si Steam tarda más (cliente cerrado que arranca o se actualiza, términos y condiciones, elegir idioma, opciones de lanzamiento, actualización pendiente), el launcher avisa "Steam no lanzó el juego" pero el juego abre igual: **no se ve ni se cuentan las horas**. No se averiguó qué proceso figura durante esos diálogos; si tuvieran una señal (como `fossilize_replay` para los sombreadores), podrían estirar el plazo igual. Cancelar en Steam entre sombreadores y reaper también se come el plazo entero (ya no bloquea otros lanzamientos).
- **Detalle de tests:** `test_run_raises_when_steam_never_launches` hace `monkeypatch` de `TIMEOUT_STEAM_SEARCH`, pero no tiene efecto (el default de `timeout` se fija al definir la función). No rompe nada: el reloj del fixture es falso.
- **Probar con Steam de verdad** desde `python cl_launcher.py` (el instalado en `~/Documentos/launcher69` tiene el código viejo y otra DB).

# Cerrar un juego desde la UI — HECHO (2026-12-05)
`GameLauncherController.force_close_game` (`helpers/games_launcher.py`) pide los hijos del proceso de la sesión (`children(recursive=True)`) **antes** de cerrar nada, los termina y al final termina al principal. En Steam el principal es el `reaper` (no captura señales) y el juego es su hijo: Valheim se cierra entero en ~2 s, sin `sudo` y sin tocar Steam. Antes de cerrar, `is_session_alive` comprueba que el pid siga siendo el juego (si no, warning y no toca nada).
- **No subir al padre del reaper:** hoy es `steam-runtime-supervisor`, pero si Steam lanza sin él, el padre puede ser Steam mismo.
- **Menor:** un `psutil.AccessDenied` en un hijo cae en el `except Exception` de afuera y deja vivo al principal. Con procesos propios no debería pasar.
