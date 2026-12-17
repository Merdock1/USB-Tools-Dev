# usbmap — mapa USB "de la PC para afuera" (versión 2, etapa 2)

*English version: [README.md](README.md)*

Muestra lo que está enchufado en los USB de la PC, en árbol: conector → hub → dispositivo.
Lo interno de la notebook (cámara, Bluetooth, hubs internos) no aparece.

Solo Python 3 (biblioteca estándar), en Linux o Windows. **Solo mira:** nunca abre un puerto serie, así que no
reinicia ninguna placa. La página escucha únicamente en `127.0.0.1` (no se abre desde la red).

La página está en **castellano e inglés**: botones ES / EN arriba a la derecha (recuerda la elección; la
primera vez sigue el idioma del navegador). La consola está en castellano.

## Cómo usarlo

Todos los comandos se escriben en una terminal, desde la carpeta del repositorio:

```bash
cd ~/Documentos/deepseek-harness/Mi_GitHub/USB-Tools-Dev
```

### Página web

| Para… | Comando |
|---|---|
| Abrirla (se abre el navegador solo) | `python3 usbmap/web.py` |
| Dejarla corriendo aunque cierres la terminal | `nohup python3 usbmap/web.py --sin-navegador > /dev/null 2>&1 &` |
| Cerrarla | `Ctrl+C` en su terminal, o `pkill -f "web\.py"` |
| Reiniciarla (después de un cambio en el programa) | `pkill -f "web\.py" ; nohup python3 usbmap/web.py --sin-navegador > /dev/null 2>&1 &` |
| Usar otro puerto | `python3 usbmap/web.py --puerto 8800` |

La dirección es **http://127.0.0.1:8766**. Al dejarla corriendo, la terminal muestra algo como
`[1] 12345`: es normal (número de tarea y de proceso); Enter devuelve el cursor.

Si la página dice "sin conexión con web.py", el programa no está corriendo: abrilo de nuevo.

El punto de arriba a la izquierda dice cómo está la lectura:

| Punto | Qué significa |
|---|---|
| verde, "en vivo" | lee los USB normalmente |
| ámbar, "la lectura de los USB falla desde…" | la última lectura falló. El mapa muestra la última buena (con su hora) y se reintenta solo cada medio segundo. El error completo queda en la terminal de `web.py` |
| rojo, "sin conexión con web.py" | el programa no está corriendo |

La consola hace lo mismo: si la lectura falla, lo dice en la primera línea y sigue intentando.

Si un guardado no se puede hacer, la página lo dice abajo con el motivo, por ejemplo cuando
`banco.local.json` está dañado o cuando en ese puerto ya hay otra placa distinta de la que estabas
nombrando. Solo atiende pedidos dirigidos a `127.0.0.1` o `localhost`: otro sitio web no puede leerla
ni anotar nada.

### Consola

`python3 usbmap/consola.py` muestra el mismo árbol en la terminal. Solo reescribe las líneas que
cambian (no parpadea). Se puede usar a la vez que la página.

| Tecla / comando | Qué hace |
|---|---|
| `m` | abre el **menú de edición**: elegís un dispositivo o conector por número, ves todos sus datos y lo editás como en la página (nombre con sugerencias de los ya usados, alimentación de hubs, forma, nombre y orden de conectores). Enter vuelve al mapa |
| `q` o `Ctrl+C` | sale |
| `python3 usbmap/consola.py --nombre 1-4.2 "Nano V1"` | pone un nombre y sale (`""` = vuelve al nombre del sistema) |
| `python3 usbmap/consola.py --alimentacion 1-4 pc` | anota la alimentación de un hub (`pc`, `externa` o `""` para borrar) y sale |

La ruta USB (`1-4.2`) aparece al final de cada renglón del mapa. Lo que se edita va a
`banco.local.json`, el mismo archivo que usa la página: se ve en las dos al mismo tiempo.

### Qué hace cada clic en la página

| Dónde | Qué pasa |
|---|---|
| Nombre del dispositivo | copia la etiqueta nombre-lugar (por ejemplo `USB a RS485-1442`) |
| Resto de la tarjeta | abre o cierra el detalle |
| Un dato del detalle | copia ese dato |
| Botón "copiar" | copia el nombre y todos los datos, uno por renglón |
| Campo "nombre" + guardar (o Enter) | le pone nombre; mientras escribís sugiere los ya usados (flechas y Enter para elegir, Esc cierra) |
| Hub: "PC" / "externa" | anota de dónde toma energía (otro clic lo borra) |
| Conector: ▲ ▼, forma, nombre | ordena los conectores, anota si es USB-A o USB-C y le pone nombre |

## Qué muestra

- Hubs, placas y adaptadores serie (con su `/dev/tty…`), mouse, teclado, almacenamiento y otros.
- **Alimentación de cada hub:** se elige en la web (botones "PC" / "externa"; otro clic la borra) y
  se guarda en `banco.local.json` (fuera de git), por conector físico. Mientras no la anotes se ve
  **sin confirmar**: solo vos podés confirmarla. Lo que declara el hub sobre "fuente propia" se muestra
  en la ficha pero no se usa: muchos hubs lo declaran sin tenerla. Si un hub no anotado como "externa"
  tiene debajo dispositivos que declaran más de lo que da su puerto de la PC (500 mA en USB 2.0, 900 mA
  en USB 3), aparece un aviso. La PC no mide tensión ni corriente reales: no tiene sensores por puerto.
- Dos velocidades por dispositivo y por hub, siempre separadas: **máx** (lo que puede el aparato, con
  su generación: USB 1.1 12 Mb/s, USB 2.0 480 Mb/s, USB 3 Gen 1 5 Gb/s, Gen 2 10 Gb/s, Gen 2x2 20 Gb/s)
  y **ahora** (a la que trabaja en esta PC, en ese puerto, con ese cable y hub). Si "ahora" es menor se
  marca en ámbar: va más lento de lo que puede. Si la máxima no se puede saber dice "sin dato"; nunca se
  copia la actual. "10 Gb/s o más": el sistema dice SuperSpeedPlus pero no si es Gen 2 o Gen 2x2.
  - Windows: las dos las informa el hub (banderas de `IOCTL_USB_GET_NODE_CONNECTION_INFORMATION_EX_V2`).
  - Linux: ahora es `speed`; la máxima sale de `bos_descriptors` (kernels de 2024 en adelante: la copia del
    descriptor BOS que el kernel ya leyó; no se le manda nada al aparato).
  - Lo que no es USB 3: un aparato a 1,5 Mb/s siempre es low speed; bcdUSB menor a 2.00 es USB 1.1
    (12 Mb/s); un aparato USB 2.0 a 12 Mb/s en un puerto que da 480 es de 12 Mb/s (el saludo de alta
    velocidad es obligatorio).
- Qué programa tiene abierto cada puerto serie ("en uso").
- Lo que se desconecta queda 5 minutos en gris, con la hora. Historial de altas y bajas.
- Clic en un dispositivo: ruta USB (el conector físico, no cambia entre arranques), VID:PID,
  fabricante, producto, serie enmascarada (últimos 4), drivers, consumo declarado, by-id.

## Colores

- **Borde de la tarjeta = cableado.** Conector de la PC: gris oscuro vacío, blanco en uso. Hub: por nivel
  (1 = enchufado a la PC; 1 azul, 2 índigo, 3 violeta, 4 celeste, 5 gris azulado). Lo demás: por el número
  de puerto donde está enchufado (1 rojo, 2 naranja, 3 amarillo, 4 verde, 5 turquesa, 6 rosa, 7 beige;
  un hub de más puertos vuelve a empezar).
- **Ícono, `/dev/tty` y etiqueta = familia** (AVR, ESP, STM32, RP2040, adaptador, serie sin familia).
- La generación USB (1.1, 2.0, 3) va como texto. Arriba de la página hay una referencia de colores.

## Conectores de la PC

Debajo de "Esta PC" aparecen los conectores externos, también los vacíos. Linux da, en cualquier
máquina: cuántos hay (`connect_type` = `hotplug`), si cada uno tiene par USB 3 (`peer`) y la
velocidad máxima del controlador. La **forma** (USB-A o USB-C) solo la informa si la PC publica
`/sys/class/typec`; si no, se elige en la web, junto con un nombre ("izquierdo", "derecho atrás").
Eso se guarda en `banco.local.json` **por máquina** (el nombre del equipo, el mismo que sale en el
título "Mapa USB <PC>": `hostname` en Linux, `COMPUTERNAME` en Windows), así el mismo programa sirve en
otra PC sin mezclar datos. Versiones anteriores lo guardaban en Linux por fabricante y modelo: eso se
sigue viendo y pasa al nombre del equipo la próxima vez que guardás algo de un conector. La velocidad real del conector la da el fabricante: el
controlador puede llegar a más.

## En Windows

El mismo programa funciona en Windows 10/11: `python usbmap\web.py` o `python usbmap\consola.py`.
Le pregunta directo a Windows (`windows.py`, con `cfgmgr32.dll`). Diferencias con Linux:

- Los puertos serie aparecen como `COM3`, `COM7`… en vez de `/dev/ttyUSB0`.
- Las rutas tienen el mismo estilo (`1-4.2`): los controladores USB se numeran 1, 2, 3… y los números
  después del guion son los puertos que informa Windows.
- Las velocidades (máx y ahora) de cada dispositivo y los conectores de la PC (también los vacíos, y USB-C cuando
  Windows lo informa) se le preguntan a los hubs, como hace la herramienta "USB View" de Windows: solo
  se abre el hub, nunca el dispositivo.
- El consumo que declara cada dispositivo (bMaxPower) se lee igual, a través de su hub: el descriptor
  de configuración estándar, el mismo que lee Windows al enchufarlo. Es lo que el aparato declara, no
  una medición. El fabricante que informa el aparato (su texto `iManufacturer`, lo que Linux llama
  `manufacturer`) también se le pide al hub. Todavía no se muestran la velocidad máxima del controlador
  ni quién usa un puerto COM.
- Un hub USB 3 tiene dos controladores por dentro, uno USB 3 y otro USB 2, conectados a todas sus bocas:
  cada boca trabaja como 2.0 o 3.0 según lo que se enchufe. El sistema ve los dos controladores (dos
  rutas), pero se muestra como un solo hub, también en Linux.

## Cómo decide qué es externo

Linux marca cada conector como `removable`, `fixed` o `unknown` (`/sys/bus/usb/devices/*/removable`).
Se muestra lo `removable`, lo `unknown` (con la etiqueta "conector ?") y todo lo que cuelga de
un hub externo. Lo `fixed` se oculta. Si algo interno se cuela, se agrega a `ocultar` en
`alias.json`.

## Nombres

> **Series repetidas:** si dos aparatos conectados a la vez tienen la misma serie (pasa con chips clonados, por ejemplo FTDI), no se pueden distinguir por serie: los dos muestran la etiqueta **serie repetida** y se reconocen por el lugar, como los que no tienen serie. Un nombre guardado antes por serie no se borra: vuelve a aparecer cuando queda uno solo conectado.
>
> Si un aparato trae un dato que no se entiende, se saltea solo ese: el estado de arriba se pone ámbar con "1 aparato no se pudo leer (1-9)" y el resto del mapa se sigue viendo.

Cada dispositivo aparece con el **nombre que le da el sistema** (el "producto" que informa por USB;
si no tiene, el fabricante, el chip o el VID:PID). Para ponerle otro: clic en el dispositivo, campo
"nombre", guardar. Vacío vuelve al nombre del sistema. Se guarda en `banco.local.json` (fuera de git):

- si tiene **serie**, el nombre lo sigue a cualquier conector;
- si **no tiene serie única** (no tiene, o es de relleno como `0000` o `0001`), el nombre queda para ese
  modelo **en ese lugar** (conector o puerto del hub). Así dos placas iguales conectadas a la vez tienen
  cada una su nombre. Si se mueve de lugar, hay que volver a ponérselo.

Cada dispositivo se muestra como **nombre-lugar**, por ejemplo `ESP8266MOD-1444` para la ruta `1-4.4.4`.
El lugar no se guarda: sale de dónde está enchufado en ese momento y cambia solo si se mueve. Sirve
para trabajar en una sesión (scripts, otras herramientas) sin confundir dos dispositivos con el mismo nombre. Copiar
incluye esa etiqueta.

Al escribir un nombre, la página sugiere los que ya se usaron alguna vez (se guardan en
`banco.local.json`, en `nombres_usados`; no se borran aunque se quite el nombre de un dispositivo).

`alias.json`: la lista de `ocultar` (algo interno que se cuele como externo). Las notas de cada
dispositivo van en su perfil (etapa 3).

## Desconectados e historial

- Lo desconectado queda 5 minutos en gris aunque otro dispositivo ocupe el mismo conector.
- El alta se anota en el historial unos 2 segundos después de enchufar, cuando el sistema ya le
  asignó el puerto (`/dev/tty…`), así aparece con su nombre y su puerto.

## Lo que anotás (`banco.local.json`)

- Cada guardado escribe un archivo nuevo y recién después reemplaza el anterior, así que un corte de luz
  no deja el archivo por la mitad. Antes de reemplazarlo guarda la versión anterior en
  `banco.local.json.bak`.
- Si la página y la consola guardan al mismo tiempo, se turnan con `banco.local.json.lock` y no se pisan.
- **Si el archivo está dañado** (JSON cortado, o una parte con otra forma), el mapa sigue funcionando
  sin lo anotado, pero **no se guarda nada** para no perder lo que había. La consola dice
  `no se pudo guardar: banco.local.json está dañado (…)`. Para arreglarlo, corregí el archivo a mano o
  reemplazalo por `banco.local.json.bak`, que es la última versión buena.

## Pruebas

Desde la carpeta del repositorio, en Linux o Windows, sin instalar nada:

```bash
python3 -m unittest discover usbmap/pruebas
```

Usan un árbol USB simulado y un banco en una carpeta temporal: no tocan los USB reales ni tu
`banco.local.json`. `test_paridad.py` arma el mismo banco como lo ve Linux y como lo ve Windows y
exige el mismo mapa en los dos. En Linux corren las dos partes; en Windows la parte de Linux se saltea,
porque el `/sys` simulado tiene carpetas con `:` en el nombre y Windows no las admite.

## Archivos

| Archivo | Qué hace |
|---|---|
| `windows.py` | Lee el árbol USB en Windows (lo usa `nucleo.py`) |
| `nucleo.py` | Lee `/sys` (o Windows con `windows.py`), arma el árbol y calcula los cambios (lo usan los dos) |
| `web.py` | Servidor local y página |
| `consola.py` | Vista de terminal: solo reescribe las líneas que cambian |
| `alias.json` | Lista de ocultos |
| `pruebas/` | Pruebas automáticas (ver "Pruebas") |
| `banco.local.json` | Lo que anotás desde la web: nombres de los dispositivos, nombres usados (para sugerir), alimentación de los hubs, forma, nombre y orden de los conectores (por máquina). Tiene series completas: **no se sube a git** |
| `banco.local.json.bak` / `.lock` | Copia de la versión anterior y turno de guardado. Tampoco se suben a git |
