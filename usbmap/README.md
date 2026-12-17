# usbmap — USB map "from the PC outwards" (version 2, stage 2)

*Versión en español: [README.es.md](README.es.md)*

Shows what is plugged into the PC's USB ports as a tree: connector → hub → device.
Internal devices of the laptop (webcam, Bluetooth, internal hubs) are not shown.

Linux or Windows, and Python 3 (standard library only). **Read-only:** it never opens a serial port, so it never
resets a board. The web page listens only on `127.0.0.1` (not reachable from the network).

The web page is available in **English and Spanish**: ES / EN buttons at the top right (it remembers your choice; the first time it follows the browser language). The terminal view is in Spanish.

## How to use it

Run every command in a terminal, from the repository folder:

```bash
cd USB-Tools-Dev
```

### Web page

| To… | Command |
|---|---|
| Open it (the browser opens by itself) | `python3 usbmap/web.py` |
| Keep it running after closing the terminal | `nohup python3 usbmap/web.py --sin-navegador > /dev/null 2>&1 &` |
| Stop it | `Ctrl+C` in its terminal, or `pkill -f "web\.py"` |
| Restart it (after changing the program) | `pkill -f "web\.py" ; nohup python3 usbmap/web.py --sin-navegador > /dev/null 2>&1 &` |
| Use another port | `python3 usbmap/web.py --puerto 8800` |

The address is **http://127.0.0.1:8766**. When it runs in the background, the terminal prints
something like `[1] 12345`: that is normal (job and process number); press Enter to get the prompt back.

If the page says "sin conexión con web.py" (no connection), the program is not running: start it again.

The dot at the top left tells how the reading is going:

| Dot | Meaning |
|---|---|
| green, "live" | reading the USB ports normally |
| amber, "reading the USB ports fails since…" | the last read failed. The map shows the last good one (with its time) and tries again every half second. The full error is in `web.py`'s terminal |
| red, "no connection with web.py" | the program is not running |

The terminal view does the same: if the reading fails, it says so on the first line and keeps trying.

If something cannot be saved, the page says why at the bottom, for example when `banco.local.json` is
damaged or when the board on that port is no longer the one you were naming. It only answers requests
addressed to `127.0.0.1` or `localhost`: another website can neither read it nor note anything.

### Terminal view

`python3 usbmap/consola.py` shows the same tree in the terminal. It only rewrites the lines that change
(no flicker). It can run at the same time as the web page.

| Key / command | What it does |
|---|---|
| `m` | opens the **edit menu**: pick a device or connector by number, see all its details and edit it like on the web page (name with suggestions of names already used, hub power, connector shape, name and order). Enter goes back to the map |
| `q` or `Ctrl+C` | quits |
| `python3 usbmap/consola.py --nombre 1-4.2 "Nano V1"` | renames a device and exits (`""` = back to the system name) |
| `python3 usbmap/consola.py --alimentacion 1-4 pc` | notes hub power (`pc`, `externa` or `""` to clear) and exits |

The USB path (`1-4.2`) is shown at the end of each line of the map. Edits go to `banco.local.json`, the
same file the web page uses, so they show up on both at once.

### What each click does on the page

| Where | What happens |
|---|---|
| Device name | copies the name-location label (e.g. `USB a RS485-1442`) |
| Rest of the card | opens or closes the details |
| A value in the details | copies that value |
| "copiar" button | copies the name and every detail, one per line |
| "nombre" field + "guardar" (or Enter) | renames the device; while typing it suggests names already used (arrows and Enter to pick, Esc closes) |
| Hub: "PC" / "externa" | notes where the hub takes its power from (click again to clear) |
| Connector: ▲ ▼, shape, name | orders the connectors, notes USB-A or USB-C and names them |

## What it shows

- Hubs, boards and serial adapters (with their `/dev/tty…`), mouse, keyboard, storage and others.
- **Hub power:** chosen on the page ("PC" / "externa" buttons) and stored in `banco.local.json` (out
  of git), per physical connector. Until you note it, it shows **not confirmed**: only you can confirm
  it. What the hub declares about having its own power supply is shown in the details but not trusted:
  many hubs declare it without having one. If a hub not noted as "externa" has devices below it declaring
  more than its PC port gives (500 mA at USB 2.0, 900 mA at USB 3), a warning appears. The PC does not
  measure real voltage or current: it has no per-port sensors.
- Two speeds for each device and hub, always apart: **max** (what the device can do, with its
  generation: USB 1.1 12 Mb/s, USB 2.0 480 Mb/s, USB 3 Gen 1 5 Gb/s, Gen 2 10 Gb/s, Gen 2x2 20 Gb/s)
  and **now** (the speed it works at on this PC, on that port, with that cable and hub). When "now" is
  lower it is shown in amber: it works slower than it can. When the max cannot be known it says
  "sin dato" (unknown); it is never copied from the current speed. "10 Gb/s or more": the system says
  SuperSpeedPlus but not whether it is Gen 2 or Gen 2x2.
  - Windows: the hub reports both (flags of `IOCTL_USB_GET_NODE_CONNECTION_INFORMATION_EX_V2`).
  - Linux: now is `speed`; max comes from `bos_descriptors` (kernels from 2024 on: the copy of the BOS
    descriptor the kernel already read; nothing is sent to the device).
  - Not USB 3: a 1.5 Mb/s device is always low speed; bcdUSB below 2.00 is USB 1.1 (12 Mb/s); a USB 2.0
    device at 12 Mb/s on a port that does 480 is a 12 Mb/s device (the high-speed handshake is mandatory).
- Which program has each serial port open ("en uso").
- Unplugged devices stay greyed out for 5 minutes, with the time. History of plug and unplug events.
- Details of a device: USB path (the physical connector; it does not change between reboots), VID:PID,
  manufacturer, product, masked serial number (last 4 characters), drivers, declared power, by-id.

## Colors

- **Card border = wiring.** PC connector: dark grey when empty, white when in use. Hub: by level
  (1 = plugged into the PC; 1 blue, 2 indigo, 3 violet, 4 sky blue, 5 slate). Everything else: by the
  port number it is plugged into (1 red, 2 orange, 3 yellow, 4 green, 5 teal, 6 pink, 7 beige; hubs
  with more ports start over).
- **Icon, `/dev/tty` and tag = family** (AVR, ESP, STM32, RP2040, adapter, serial of unknown family).
- The USB generation (1.1, 2.0, 3) is shown as text. A color legend sits at the top of the page.

## PC connectors

Under "Esta PC" (this PC) the external connectors are listed, empty ones included. Linux tells, on any
machine: how many there are (`connect_type` = `hotplug`), whether each one has a USB 3 peer (`peer`)
and the controller's maximum speed. The **shape** (USB-A or USB-C) is only reported if the PC publishes
`/sys/class/typec`; otherwise it is chosen on the page, together with a name ("left", "right back").
This is stored in `banco.local.json` **per machine** (the computer's name, the same one shown in the
title "Mapa USB <PC>": `hostname` on Linux, `COMPUTERNAME` on Windows), so the same program works on
another PC without mixing data. Older versions stored it on Linux by vendor and model: that is still
shown, and moves to the computer's name the next time you save something about a connector. The connector's real speed comes from the PC maker: the controller may
support more.

## On Windows

The same program works on Windows 10/11: `python usbmap\web.py` or `python usbmap\consola.py`.
It asks Windows directly (`windows.py`, through `cfgmgr32.dll`). Differences with Linux:

- Serial ports show as `COM3`, `COM7`… instead of `/dev/ttyUSB0`.
- Paths follow the same style (`1-4.2`): USB controllers are numbered 1, 2, 3… and the numbers after
  the dash are the ports Windows reports.
- Speeds (max and now) of each device and the PC connectors (empty ones too, USB-C when Windows says so) are asked
  to the hubs, like the "USB View" tool of Windows: only the hub is opened, never the device.
- The power each device declares (bMaxPower) is read the same way, through its hub: the standard
  configuration descriptor that Windows also reads when it is plugged in. It is what the device
  declares, not a measure. The manufacturer the device reports (its `iManufacturer` string, what Linux
  calls `manufacturer`) is also asked to the hub. The controller's maximum speed and who is using a COM
  port are not shown yet.
- A USB 3 hub has two controllers inside, a USB 3 one and a USB 2 one, wired to all its ports: each
  port works as 2.0 or 3.0 depending on what is plugged in. The system sees both controllers (two
  paths), but it is shown as one hub, on Linux too.

## How it decides what is external

Linux marks each connector as `removable`, `fixed` or `unknown` (`/sys/bus/usb/devices/*/removable`).
It shows what is `removable`, what is `unknown` (tagged "conector ?") and everything behind an
external hub. `fixed` is hidden. If something internal shows up, add it to `ocultar` in `alias.json`.

## Names

> **Repeated serials:** if two devices plugged in at once have the same serial (it happens with cloned chips, for example FTDI), they cannot be told apart by serial: both show the **serie repetida** (repeated serial) tag and are recognized by their location, like devices without a serial. A name saved earlier by serial is not deleted: it shows again once only one of them is plugged in.
>
> If a device reports data that cannot be understood, only that device is skipped: the state at the top turns amber with "1 aparato no se pudo leer (1-9)" (1 device could not be read) and the rest of the map is still shown.

Each device shows the **name reported by the system** (the USB "product" string; if missing, the
manufacturer, the chip or the VID:PID). To rename it: click the device, "nombre" field, "guardar".
An empty name brings back the system name. Names are stored in `banco.local.json` (out of git):

- if the device has a **serial number**, the name follows it to any connector;
- if it has **no unique serial** (none, or a placeholder like `0000` or `0001`), the name stays with that
  model **at that location** (connector or hub port). Two identical boards plugged in at the same time
  get their own names. If the device moves, it has to be renamed.

Every device is shown as **name-location**, e.g. `ESP8266MOD-1444` for USB path `1-4.4.4`. The
location is not stored: it comes from where the device is plugged in right now and changes if it moves.
It is meant for working sessions (scripts, other tools) without mixing up two devices with the same name. Copying
includes that label.

While typing a name, the page suggests every name used before (stored in `banco.local.json` under
`nombres_usados`; they are kept even if a device's name is removed).

`alias.json`: the `ocultar` list (internal devices that show up as external). Per-device notes will
live in the board profile (stage 3).

## Unplugged devices and history

- An unplugged device stays grey for 5 minutes, even if another device takes the same connector.
- A new device is added to the history about 2 seconds after being plugged in, once the system has
  assigned its port (`/dev/tty…`), so it appears with its name and port.

## What you note (`banco.local.json`)

- Every save writes a new file and only then replaces the old one, so a power cut never leaves a
  half-written file. Before replacing it, the previous version is kept in `banco.local.json.bak`.
- If the page and the terminal view save at the same time, they take turns through
  `banco.local.json.lock` and do not overwrite each other.
- **If the file is damaged** (cut JSON, or a part with the wrong shape), the map keeps working without
  your notes, but **nothing is saved** so what was there is not lost. The terminal view says
  `no se pudo guardar: banco.local.json está dañado (…)`. To fix it, correct the file by hand or replace
  it with `banco.local.json.bak`, the last good version.

## Tests

From the repository folder, on Linux or Windows, with nothing to install:

```bash
python3 -m unittest discover usbmap/pruebas
```

They use a fake USB tree and a bank in a temporary folder: they never touch the real USB ports nor your
`banco.local.json`. `test_paridad.py` builds the same bench as Linux sees it and as Windows sees it and
requires the same map on both. On Linux both parts run; on Windows the Linux part is skipped, because the
fake `/sys` has folders with `:` in their names and Windows does not allow them.

## Files

| File | What it does |
|---|---|
| `windows.py` | Reads the USB tree on Windows (used by `nucleo.py`) |
| `nucleo.py` | Reads `/sys` (or Windows through `windows.py`), builds the tree and computes the changes (shared by both views) |
| `web.py` | Local server and web page |
| `consola.py` | Terminal view: only rewrites the lines that change |
| `alias.json` | List of hidden devices |
| `pruebas/` | Automated tests (see "Tests") |
| `banco.local.json` | What you note on the page: device names, used names (for suggestions), hub power, connector shape/name/order (per machine). It holds full serial numbers: **never committed to git** |
| `banco.local.json.bak` / `.lock` | Copy of the previous version and save turn. Not committed either |
