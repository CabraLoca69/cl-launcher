## Orden de inicialización: event_bus antes que GameLauncherController (GLC)

**Contexto:** GLC es singleton y guarda el event_bus en __init__. Si se crea 
antes de que exista la UI, queda con NullEventBus para siempre (no hay forma 
de reasignarlo después).
**Decisión:** el main() siempre inicializa el event_bus primero, GLC después. 
Ese orden en main() no es arbitrario, no reordenar.

---

## Watcher de sesiones abiertas para el caso --launch

**Contexto:** con --launch se lanza un juego en un proceso separado del que 
después abre la UI. Son procesos de Python distintos → el event_bus in-memory 
de uno no le puede avisar nada al otro.
**Decisión:** un juego corriendo es una fila de `sessions` con `ended_at` NULL 
y `pid` cargado. La UI, al levantar, consulta `store.open_sessions()` y vigila 
cada una con `RunningGameWatcher` hasta que se cierre.
**Por qué no otra cosa:** no hay memoria compartida entre procesos separados; 
la db ya es el único canal que ambos procesos tocan igual, así que se reusa 
en vez de meter IPC de verdad (sockets, pipes) para un caso puntual.

---

## Tablas reales en vez de claves con puntos

**Contexto:** la DB era un clave-valor con claves `plataforma.seccion.nombre`, 
herencia de la migración desde un `.json`. Nombres con `.`, `_` o `%` rompían 
búsquedas, y renombrar una plataforma implicaba reescribir todas sus claves.
**Decisión:** tablas `platforms`, `platform_folders`, `games`, `sessions` y 
`settings` (`data_access/store.py`). Los nombres son valores, no partes de una 
clave. Todo el SQL vive en `store.py`.
**Migración:** `migrate_kv.py` corre una vez al arrancar y no toca los archivos 
viejos. La última versión con la DB vieja (y la UI Tk) es el tag 
`ultima-version-tk`.

---

## Sesiones como unidad de sync, con resumen mensual

**Contexto:** antes se sincronizaban totales por PC y se mezclaban con `max()`; 
solo se guardaban las últimas 5 partidas.
**Decisión:** se guarda cada partida (`kind='session'`) con un uuid y el id de 
la PC. Sincronizar es unir por uuid: repetirlo no duplica horas. Las partidas de 
meses cerrados se resumen en una fila por juego, PC y mes (`kind='month'`, id 
uuid5 determinista). Cada PC resume solo las suyas. El resumen guarda en 
`covers` los ids exactos que reemplaza: al importarlo se borran esos y ningún 
otro (una partida que cerró después de compactar no se pierde) y esos ids no 
vuelven a entrar.
**Migración:** cada PC vieja tenía un total por PC. Ese total se guarda entero 
como fila `legacy` (mismo id en todas las PCs, el merge las unifica). Las 
últimas 5 partidas se importan como `history`: se ven pero no suman, porque ya 
están dentro del total.
**Por qué no otra cosa:** con totales, borrar o corregir una partida es 
imposible y el merge depende de que los totales solo crezcan.

---

## Borrar = ocultar

**Contexto:** borrar un juego no lo borra de la nube; si se borraba local, al 
volver a sincronizar o agregarlo se perdía su historial.
**Decisión:** quitar un juego pone `games.hidden = 1`; cerrar una plataforma 
pone `position = NULL` y oculta sus juegos. Las sesiones se conservan. Volver a 
agregarlos (o reescanear) los muestra con su historial.


---

## "Steam ID" a mano solo en Linux

**Contexto:** en Linux es común agregar a Steam juegos que no son de Steam 
(ej. Genshin Impact) para correrlos con Proton. Steam no cuenta bien las horas 
de esos juegos: a veces pierde el proceso apenas arranca.
**Decisión:** la opción "Steam ID" del menú de un juego existe solo en 
`LinuxMenuOptions` (`platform_adapters/menus_handler.py`). Sirve para cargar a 
mano el id que Steam le dio a ese acceso y lanzarlo por Steam desde el 
launcher, que es el que cuenta las horas. `WindowsMenuOptions` no la tiene a 
propósito: no agregarla.

# Steam en Linux:
- **Problema conocido: el plazo de `TIMEOUT_STEAM_SEARCH` (60s).** Mide desde el `steam://rungameid` hasta que aparece el reaper; solo la compilación lo estira. Si Steam tarda más (cliente cerrado que arranca o se actualiza, términos y condiciones, elegir idioma, opciones de lanzamiento, actualización pendiente), el launcher avisa "Steam no lanzó el juego" pero el juego abre igual: **no se ve ni se cuentan las horas**. No se averiguó qué proceso figura durante esos diálogos; si tuvieran una señal (como `fossilize_replay` para los sombreadores), podrían estirar el plazo igual. Cancelar en Steam entre sombreadores y reaper también se come el plazo entero (ya no bloquea otros lanzamientos).
- **Reaper en `INVALID_NAMES`** Se mantiene al reaper en la lista de nombres invalidos porque al lanzar por steam se busca directamente, esa lista solo se usa
para que al lanzar por wine no se enganche al proceso equivocado, como se dice en el punto anterior, cabe la posibilidad de que reaper nazca y muera inmediatamente por compilacion de shaders u otra razon. Con esta lista wine busca el proceso real y no se engancha a reaper.