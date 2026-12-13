## Resumen de lo que ya está marcado como "cuidado"

- `helpers/icon_utils.py` vs `helpers/qicon_utils.py`: separados a propósito. `icon_utils` es lo que no depende de Qt (`icon_cache_name`, `ico_to_png`) y lo usan `file_manager`, `icons_handler` y `shortcuts_handler`; `qicon_utils` es lo de Qt. No borrar `icon_utils`: sin él la app no arranca.

- `data_access/cloudsync.py`: la lógica de "mezclar sin pisar" vive en `store.import_sessions` (`data_access/store.py`), no en cloudsync. Cloudsync solo baja el backup, lo traduce a sesiones (`sessions_from_payload`, que también lee el formato viejo con `sessions_from_v1`) y sube `store.export_sessions()` (`sync_once`). Un cambio en cómo se mezclan las horas va en el store.

- Escaneo: `file_manager.find_games` (no toca la DB) decide entre `steam_library.find_games` (si la carpeta está dentro de un `steamapps`) y `_walk_games` (recorrido genérico). Lo que se saltea (carpetas y palabras) está en `helpers/to_skip.py`; las herramientas de Steam en `steam_library.STEAM_TOOLS`.


## Refactors pendientes / deuda técnica conocida
- Cloud se llama igual sin credentials incluso deja activarlo y queda activo... (probar)

# A implementar
- quitar acc directos y menu de inicio?
- **intentar hacer un CLI lindo.**

# Reparar
hacer bien lo de agregar steam_id (se ve horrible)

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

# Un id por juego: escaneo genérico sin choques y renombrar
**El síntoma:** `upsert_game` hace `ON CONFLICT(platform_id, name) DO UPDATE SET path = ...` (`data_access/store.py`): dos exes con el mismo nombre en distintas carpetas quedan como **un solo juego** con la ruta del último. Con la biblioteca de prueba: 5019 exes → 2698 juegos (20 `Game.exe` distintos → 1 "Game"). Pasa con juegos indie reales (`Game.exe`, `start.sh`, `launcher`).

**La causa de fondo:** el juego se identifica por `(plataforma, nombre)`. `games` ya tiene `id INTEGER PRIMARY KEY`, pero casi nadie lo usa:
- `UNIQUE (platform_id, name)` en el esquema.
- La API de `store` recibe `(platform, name)`: `get_game`, `hide_game`, `set_game_path`, `set_favorite`, `set_steam_appid`, `set_notes`, `total_seconds`, `open_session_for`, `find_game`, `_update_game`, `_upsert_by_name`.
- Cloud sync: `export_sessions` manda `platform` + `game` (nombres) porque el id numérico es local; `import_sessions` / `_ensure_hidden_game` buscan o crean por nombre.
- Resúmenes: `summary_id(kind, machine_id, platform, game, period)` arma el uuid5 con el **nombre**.
- Accesos directos: `--launch "<nombre>" --platform "<plataforma>"` (`shortcuts_handler.launch_args`, `cl_launcher.py`).
- UI: `qt_interface.py` pasa `game_name` a todo (~70 usos); `games_launcher.py`, `data_manager.py`, `db_qwatcher.py`, `file_manager.py` también.

**La idea:** cada juego tiene un id propio y estable, y el nombre pasa a ser solo lo que se muestra. Así:
- El escaneo genérico ya no choca: un exe nuevo (ruta que no está) es un juego nuevo aunque se llame igual.
- Renombrar es cambiar una columna: no rompe horas, resúmenes, sync ni accesos directos.
- Dos juegos pueden mostrarse con el mismo nombre; la UI desambigua (ej. `Game · Indie 03`, con la carpeta). Las opciones viejas (nombre de la carpeta en vez del exe cuando es genérico) quedan como **nombre por defecto**, ya no como identidad.

**Qué id:** un uuid (`TEXT`), no el entero. El entero es local de cada PC; el uuid puede viajar en el sync.

**Lo difícil, decidir antes de arrancar: el mismo juego en dos PCs.** Cada PC escanea por su cuenta y le daría un uuid distinto a "Hollow Knight" → al sincronizar quedarían dos juegos con las horas partidas. Opciones:
1. **uuid5 determinista** de algo que coincida entre PCs: `steam_appid` si hay; si no, el nombre normalizado. Sin appid vuelve a depender del nombre, pero solo al **crear**: después de renombrar el id no cambia.
2. **uuid al azar + emparejar al importar:** si llega un uuid desconocido y hay un juego local con la misma plataforma y nombre (o appid), se adopta el uuid remoto (o gana el menor, para que todas las PCs converjan). Más flexible, más reglas.
3. **Elegir a mano** en la UI cuando hay duda ("¿es el mismo juego?"). Combinable con 2.

**Migración** (`migrate_kv.py` es otra cosa; esto va en `store.py`):
- `ALTER TABLE ADD COLUMN` no puede poner un uuid distinto por fila: agregar la columna y llenarla en un paso aparte. Con la opción 1, los juegos existentes deben recibir el mismo uuid5 que generaría otra PC.
- Sacar `UNIQUE (platform_id, name)` en SQLite obliga a recrear la tabla (crear `games_new`, copiar, renombrar), con `sessions.game_id` apuntando bien.
- Los `month`/`legacy` ya creados tienen uuid5 con el nombre: decidir si se recalculan (y cómo se entera la otra PC) o si el id nuevo solo vale para los resúmenes futuros.
- Accesos directos viejos con `--launch "<nombre>"`: seguir aceptándolos (búsqueda por nombre como hoy) y crear los nuevos con `--launch-id <uuid>`.

**Plan, de a un paso** (tests de Claude, código del dueño; la UI la hace Claude):
1. Esquema: columna `uid`, llenarla al abrir la DB, índice único `(uid)`. Sacar el `UNIQUE` de nombre.
2. `upsert_game` por ruta: ruta nueva → fila nueva (cierra el bug de los 20 `Game.exe`).
3. API de `store` por id (`get_game(uid)`, `hide_game(uid)`, ...) + `rename_game(uid, nuevo)`. Mantener por nombre solo `find_game` (accesos viejos).
4. Sync: exportar el `uid` del juego; importar según la opción elegida arriba. `summary_id` con el `uid`.
5. `--launch-id` y accesos directos nuevos con el id.
6. UI: el árbol y los diálogos trabajan con el id; opción "Renombrar"; desambiguar nombres repetidos.

# Íconos de Steam — HECHO (2026-12-05)
`DataManager.game_icon(path, steam_appid)` (`helpers/data_manager.py`) usa primero el ícono que Steam guarda en `<raíz>/appcache/librarycache/<appid>/<40 hex>.jpg` (`steam_library.steam_icon`), y si no, el del exe. La raíz sale de `PlatformHandler().get("steam").root()` (`platform_adapters/steam_handler.py`: rutas usuales en Linux, registro `HKCU\Software\Valve\Steam\SteamPath` en Windows). La UI pasa el appid al cargar íconos y lo vuelve a pedir al cargar un Steam ID a mano (`_reload_icon`). Verificado con la biblioteca real: los 13 juegos muestran el de Steam (Sea of Thieves ya no muestra Easy Anti-Cheat).
- **Queda:**
  - `WindowsSteamLocator.root()` no se probó en Windows (en Linux su test se saltea).
  - El ícono es de 32x32: para el panel grande puede verse pixelado. En la misma carpeta están `logo.png`, `library_600x900.jpg` y `library_hero.jpg` (no en todos los juegos).
  - Sin Steam instalado (biblioteca copiada): se usa el del exe. Idea: el del **exe más grande** de la carpeta del juego (funciona con Sea of Thieves, pero es heurística).
  - Los accesos directos externos (ID de 64 bits) no tienen carpeta en `librarycache`: usan el ícono del exe.

# Steam ID: lo que falta
Al escanear una biblioteca de Steam el appid ya se guarda solo (`store.set_steam_appids`).
- **Carga manual cómoda** (exe en otra carpeta, accesos directos, mods):
  - **Pegar el link de la tienda** en vez del número: sacar el ID de `store.steampowered.com/app/367520/...` con el regex `/app/(\d+)`; aceptar también el número solo.
  - **Elegir de una lista:** con `read_manifests` ya se tiene la lista de instalados (nombre + ID). El diálogo puede ser un buscador ("Hollow Knight · 367520") en vez de un campo vacío.
  - **Juegos externos en la misma lista** (los agregados a Steam a mano): están en `<raíz de Steam>/userdata/<usuario>/config/shortcuts.vdf`, con nombre e ID. Puede haber varios usuarios, y el archivo no existe si nunca se agregó ninguno.
    - **Formato:** binario, el mismo árbol que `appinfo.vdf` (ver "Formato" más arriba), pero las claves son texto terminado en `\0` en vez de un índice. De cada juego interesan `appid` (`0x02`, 4 bytes) y `AppName` (`0x01`); comparar las claves sin distinguir mayúsculas.
    - **ID a guardar:** el de 64 bits, `(appid << 32) | 0x02000000`, con `appid` leído **sin signo** (`<I`). Es el que necesita `steam://rungameid/`; `find_steam_launch` (`platform_adapters/runners_handler.py:79`) ya saca el corto.
    - **Verificado 2026-12-13 en esta PC:** se leen los 5 externos (Genshin Impact: `3307371023` → `14205050379556618240`). Falta probar el lanzamiento con los IDs calculados.
  - **Último recurso:** la API pública de la tienda (`store.steampowered.com/api/storesearch/?term=...`). Necesita internet y desambiguar.
- **Mayúsculas:** en Linux comparar `installdir` tal cual; en Windows sin distinguir mayúsculas.

## Parte visual (la hace Claude)
- Si no se detectó, un botón "Vincular con Steam" que abra el buscador de arriba (cuando exista).

# Publicar la app de OAuth (Google Cloud)
- Las páginas para Google (inicio, privacidad y términos) están en `web/` y se publican con Cloudflare Pages en `launcher.cl-soluciones.dev`. Si cambia lo que la app sube a Drive o los permisos (`SCOPES` en `data_access/cloudsync.py`), actualizar `web/privacidad.html`.

# ico_to_png: el primer tamaño que se pide queda para siempre (backend)
Lo de "convierte en cada llamada" no pasa: `ico_to_png` (`helpers/icon_utils.py:30`) devuelve el png si ya existe, desde `f216c2d`. Los cuelgues al cambiar de pestaña los resolvió la caché de QIcon de la UI (`_icon_from_file` en `interface_files/qt_interface.py`).

**Lo que sí pasa:** el png se llama igual que el .ico (`no_icon.png`), sin el tamaño. El primero que lo pide decide su tamaño y los demás reciben ese:
- `_fallback_icon(size)` (`platform_adapters/icons_handler.py:30`) lo pide con el `size` de `get_icon`, que por defecto es `(16, 16)`.
- `load_qicon` lo pide con el de `ico_to_png`, `(256, 256)`.

`data/icons/*.png` está en `.gitignore`: en una instalación nueva, si el primero es `_fallback_icon`, `no_icon.png` queda de 16×16 y la UI lo estira a 128. Comprobado: `ico_to_png(ico, size=(16, 16))` y después `ico_to_png(ico)` → los dos devuelven el de 16×16. Hoy acá se ve bien porque el `no_icon.png` local es de 256.

**Ideas:** poner el tamaño en el nombre (`no_icon_16.png`), o que `_fallback_icon` no pase `size` (siempre el grande; la UI lo achica). Va junto con el bug 4 de `PENDIENTES_WINDOWS.md` (íconos de 16×16).

# Logs a un archivo (backend)
**Hoy** nadie configura `logging`: Python usa `logging.lastResort`, que manda a stderr solo de `WARNING` para arriba, sin fecha, nivel ni módulo. Los `logger.info` no se ven nunca. En Windows congelado (`--noconsole`, `build.py:55`) no hay stderr y **se pierde todo**: si falla el sync o un `--launch`, no queda rastro.

**Idea:** un `data/launcher.log` (`*.log` ya está en `.gitignore`), configurado una sola vez al principio de `main` (`cl_launcher.py:27`), antes de `run_pending_migration()`, para que queden también los errores de la migración.
- **Herramientas:** `logging.basicConfig` con `level`, `format` y `handlers`; `logging.handlers.RotatingFileHandler` para que no crezca sin límite. Mantener también un `StreamHandler` para la terminal.
- **Ojo:**
  - La ruta tiene que salir de la raíz del proyecto (o del ejecutable congelado), como en `data_access/datafiles.py`, no del directorio actual.
  - `RotatingFileHandler` no está pensado para varios procesos: la UI y un `--launch` pueden escribir a la vez, y en Windows rotar un archivo abierto por otro proceso falla.
  - Lo que se loguea al importar (antes de `main`) no llega al archivo.
- **Primer paso:** Claude escribe el test; el código, el dueño.
