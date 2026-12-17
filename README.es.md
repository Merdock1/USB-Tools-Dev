# USB-Tools-Dev — mapa USB del banco de pruebas

*English version: [README.md](README.md)*

Herramienta local para **identificar y etiquetar todo lo que se conecta por USB** a la PC, con la
mayor cantidad de información posible: modelo, chip, protocolo, clase USB, familia del dispositivo,
de dónde toma la energía cada hub (lo anota el dueño: el dispositivo puede declarar algo falso), y
señales de chips copiados o identidades repetidas (series de relleno, compatibles que copian el
VID:PID de otro fabricante).

Es un proyecto independiente: no depende de ningún otro proyecto.

## Qué hace

- **Árbol "de la PC para afuera":** conector de la PC → hubs → dispositivos. Lo interno (cámara,
  Bluetooth, hubs internos) no aparece.
- **Solo mira:** nunca abre un puerto serie, así que no reinicia ninguna placa. La página escucha
  únicamente en `127.0.0.1`.
- **Nombres:** cada dispositivo muestra el nombre que da el sistema; se cambia desde la página, con
  sugerencias de los nombres ya usados. Los que tienen serie real conservan el nombre en cualquier
  conector; los que no (o tienen una de relleno como `0000`/`0001`) lo conservan por modelo **y
  lugar**, así dos placas iguales conectadas a la vez tienen cada una su nombre.
- **Etiqueta nombre-lugar:** cada dispositivo se ve como `nombre-lugar` (por ejemplo
  `ESP8266MOD-1444` para la ruta `1-4.4.4`). El lugar no se guarda: es dónde está enchufado ahora.
- **Colores según el cableado:** conector de la PC (vacío / en uso), nivel de hub (1–5) y número de
  puerto del hub (1–7); la familia (AVR, ESP, STM32, RP2040, adaptador) va en el ícono y una etiqueta.
- **Aviso de energía:** si un hub alimentado por la PC tiene debajo dispositivos que declaran más de lo
  que da su puerto (500 mA en USB 2.0, 900 mA en USB 3), se marca. La alimentación del hub queda "sin
  confirmar" hasta que la anotes.
- **Historial** de conexiones y desconexiones; lo desconectado queda 5 minutos en gris.
- Página web (castellano e inglés) y vista en la terminal, con los mismos datos.

## Requisitos

Linux o Windows 10/11, y Python 3 (solo biblioteca estándar). Sin paquetes externos, sin Electron.
En Windows, en los comandos se escribe `python` en lugar de `python3` y `\` en lugar de `/`.

## Uso rápido

```bash
git clone https://github.com/Merdock1/USB-Tools-Dev.git
cd USB-Tools-Dev
python3 usbmap/web.py        # abre http://127.0.0.1:8766 en el navegador
python3 usbmap/consola.py    # el mismo árbol en la terminal (Ctrl+C sale)
```

Manual completo: [`usbmap/README.es.md`](usbmap/README.es.md) ([English](usbmap/README.md)).

## Carpetas

| Carpeta | Contenido |
|---|---|
| `usbmap/` | Versión 2: el mapa USB (web y terminal) |

Los datos personales quedan en la PC: nombres, series completas y notas de energía se guardan en
`usbmap/banco.local.json`, que no se sube a git.

## Estado

- Mapa USB (árbol, web y terminal): terminado y probado con placas reales (diciembre de 2026).
- Próximo: perfiles de placa (chip, flash, MAC, módulos conectados y sus pines, historial de
  grabaciones) y una herramienta de terminal para el banco, con el mismo núcleo.

La documentación y los comentarios del código están en inglés; cada README tiene su versión en
castellano (`README.es.md`). La página está en inglés y castellano (botones ES / EN); la consola,
en castellano.

## Créditos

- **Fernando Montes de Oca**: autor y dueño; ideas, decisiones, pruebas con placas reales.
- **Claude** (Anthropic): diseño, código de `usbmap/` y documentación.
- **DSH** (DeepSeek, harness local): trabajo en la PC del banco, comandos y git.

## Licencia

MIT. Ver [`LICENSE`](LICENSE).
