# cl/ launcher

Launcher personal para trackear tiempo de juego (o de uso) de cualquier `.exe`/binario, sin depender de plataformas oficiales o de Steam.

![Panel de un juego: horas jugadas, última vez, botón Jugar e historial de sesiones](./documentacion/capturas/juego.jpg)

- **Tus horas, de verdad:** cada vez que lanzás algo desde el launcher (o desde un acceso directo que crea él), se registra la sesión hasta que el proceso se cierra.
- **Historial por juego:** horas totales, última vez y las últimas sesiones con su duración.
- **Bibliotecas:** agrupá tus juegos en plataformas (Steam, GOG, emuladores, lo que quieras) apuntando a sus carpetas.
- **Favoritos** a un click, **varios juegos a la vez** (opcional) y **sincronización con Google Drive** entre PCs.
- **Temas:** `cl/` (el de la marca) y Cyberpunk, Oscuro, Claro, Nord y Dracula.

## ¿Por qué un launcher?

Este programa nace de mi propia curiosidad: ¿cuánto llevo jugando esto? ¿Cuánto tiempo en total lo jugué?

La plataforma oficial no provee estos datos, y agregar el juego a Steam para que lo trackee tampoco funciona siempre, ya que Steam lanza el proceso y se "olvida" de él.

**Mi solución:** un launcher donde agregás tus `.exe`/binarios, creás un acceso directo, y cuando querés ver cuánto llevás jugado, accedés a la interfaz para revisar esos datos.

## Modo de uso

Se puede usar de 2 formas:

1. **Interfaz directa**: doble click al ejecutable y accedés a ella.
2. **Acceso directo**: creado por el mismo launcher, o manualmente con el argumento `--launch 'nombre_exe'`.

| Comando | Qué hace |
|---|---|
| *(sin argumentos)* | Abre la interfaz |
| `--launch "juego" --platform "plataforma"` | Lanza el juego sin abrir la interfaz y registra el tiempo (`--platform` es opcional) |

La interfaz vieja (Tk, `--tk`) se eliminó; la última versión que la incluye es el tag `ultima-version-tk`.

## ¿Cómo funciona?

### 1. Agregar una plataforma
Botón **"+ Plataforma"** → te pide un nombre y un directorio.

Deberías seleccionar la carpeta **raíz** donde están tus programas. El launcher busca los ejecutables en segundo plano (la ventana sigue respondiendo; arriba a la derecha se ve qué está escaneando y cuántos juegos encontró). Saltea instaladores, desinstaladores y redistribuibles, pero en carpetas genéricas puede traer algún ejecutable que no es un juego: se quita de la lista y no vuelve a aparecer a menos que agregues de nuevo la carpeta.

**Bibliotecas de Steam:** si la carpeta es (o está dentro de) una biblioteca de Steam, no se recorren los archivos: se leen los `appmanifest_*.acf` que escribe Steam. Cada juego aparece con su nombre de la tienda, su ejecutable principal y su **Steam ID**, sin herramientas (Proton, Steam Linux Runtime, redistribuibles). Sirve elegir cualquiera de estos niveles:

```
<biblioteca>/                       todos los juegos de la biblioteca
<biblioteca>/steamapps/
<biblioteca>/steamapps/common/
<biblioteca>/steamapps/common/Juego/  solo ese juego
```

Por ahora cada biblioteca (cada disco) se agrega por separado: elegir la carpeta de instalación de Steam (`~/.local/share/Steam`) solo trae lo que haya en esa biblioteca.

A partir de ahí, cada vez que entrés vas a tener la plataforma (con el nombre que hayas puesto) y los programas que hayas decidido dejar.

### 2. Gestionar programas y plataformas
Botón **"+ Agregar juego"** debajo de la lista (o click derecho en un espacio vacío → **"Agregar juego"**).

Desde el menú de un juego podés jugarlo, quitarlo, marcarlo como favorito, crear accesos directos, cambiar su ejecutable o cargarle el Steam ID (los de una biblioteca de Steam ya lo traen; se ve como `STEAM · 892970` en la tarjeta del juego). Con el juego seleccionado, **Enter** lo lanza y **Supr** lo quita (pide confirmación).

Con click derecho sobre la pestaña de la plataforma:
- **Propiedades**: lista de directorios (agregar, quitar, abrir en el explorador) y renombrar la plataforma
- **Recargar**: reescanea sus directorios
- **Eliminar plataforma**

En **Ajustes** están la sincronización en la nube, la opción de permitir varios juegos abiertos a la vez y el **tema** de la interfaz (`cl/`, Cyberpunk, Oscuro, Claro, Nord, Dracula). Para crear un tema, copiá un `.json` de `data/themes/` y cambiá los colores (`#RRGGBB`); todos comparten la misma plantilla (`data/themes/base.qss`).

Quitar un programa o una plataforma **no borra las horas jugadas**: dejan de mostrarse, y si volvés a agregarlos (o reescaneás) reaparecen con su historial.

### 3. Cloud sync
El launcher sincroniza los datos en la nube para no perderlos:

- Todo se guarda en un **JSON dentro de una carpeta en Google Drive**, con la lista de sesiones de juego.
- Cada sesión tiene un ID único y el **ID de la máquina** donde se jugó, así nunca se pisa información entre dispositivos y sincronizar dos veces no duplica horas.
- Las sesiones de meses ya cerrados se resumen en una sola fila por juego y por mes.
- Qué datos se suben y cómo borrarlos: [política de privacidad](https://launcher.cl-soluciones.dev/privacidad.html).

## Capturas

| Inicio de una plataforma | Sin plataformas todavía |
|---|---|
| ![Favoritos de la plataforma sobre una nube de puntos](./documentacion/capturas/inicio.jpg) | ![Estado vacío con el logo cl/ hecho de puntos](./documentacion/capturas/vacio.jpg) |

Los mismos paneles con otros temas:

| Cyberpunk | Nord | Claro |
|---|---|---|
| ![Tema Cyberpunk](./documentacion/capturas/tema_cyberpunk.jpg) | ![Tema Nord](./documentacion/capturas/tema_nord.jpg) | ![Tema Claro](./documentacion/capturas/tema_claro.jpg) |

<p align="center"><img src="./documentacion/capturas/ajustes.png" alt="Ajustes: nube, juegos y apariencia" width="440"></p>

> Las capturas usan juegos inventados.

## Instalación / Ejecución

Por el momento la forma de instalar y ejecutar es clonar el repo y ejecutar cl_launcher.py directamente, la interfaz puede tener errores.
De todas formas deberias tomarte el trabajo de instalar las ['dependencias'](./requirements.txt) necesarias para que esto funcione.

**Fuentes de la marca:** el tema `cl/` usa Cabinet Grotesk, General Sans y JetBrains Mono, que se cargan desde `data/themes/fonts/`. JetBrains Mono viene en el repo; Cabinet Grotesk y General Sans (licencia FFL de [Fontshare](https://www.fontshare.com)) se pueden empaquetar en la app pero no publicar en un repo, así que hay que bajarlas aparte y dejar los `.ttf` (`CabinetGrotesk-Medium/Bold/Extrabold`, `GeneralSans-Regular/Medium/Semibold`) en esa carpeta. Sin ellas la app usa las fuentes del sistema.

Se puede empaquetar ejecutando `build.py` (antes: `pip install -r requirements-dev.txt`, que trae PyInstaller) (decide solo si genera `.exe` o binario según el SO). El resultado queda en `dist/cl-launcher/`, ya con la estructura que necesita:

```
cl-launcher(.exe)
_internal/
data/
    icons/      íconos del launcher
    themes/     base.qss + un .json por tema
```

En Linux, `build.py` usa `data/icons/icon.png`, que la app genera la primera vez que corre desde el código.

### Actualizar una instalación existente
1. Cerrá el launcher.
2. Reemplazá `cl-launcher(.exe)`, `_internal/`, `data/icons/` y `data/themes/` por los de `dist/cl-launcher/`.
3. **No borres** `data/databases/` ni `data/cloud_files/`: ahí están tus horas, tu cuenta y el id de la PC.

Al abrirla, la DB vieja (`config.db` + `notas.db`) se migra sola a `launcher.db`. Los archivos viejos quedan como respaldo. Los temas viejos (`theme_*.qss`) se pueden borrar.

---

📄 Para el detalle interno de funciones y arquitectura, ver ['ARQUITECTURA'](./documentacion/ARQUITECTURA.md) y ['FUNCIONES'](./documentacion/FUNCIONES.md).