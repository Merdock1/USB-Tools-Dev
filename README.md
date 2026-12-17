# USB-Tools-Dev — USB device map for the test bench

*Versión en español: [README.es.md](README.es.md)*

A local tool to **identify and label everything plugged into a PC's USB ports**, with as much
information as possible: model, chip, protocol, USB class, device family, where each hub takes its
power from (noted by the owner, because devices can declare false data), and signs of cloned chips or
duplicated identities (placeholder serial numbers, compatible chips that copy another vendor's VID:PID).

It is a standalone project: it does not depend on any other project.

## Highlights

- **Tree view "from the PC outwards":** PC connector → hubs → devices. Internal devices (webcam,
  Bluetooth, internal hubs) are hidden.
- **Read-only:** it never opens a serial port, so it never resets a board. The web page listens only on
  `127.0.0.1`.
- **Names:** each device shows the name reported by the system; you can rename it from the page, with
  suggestions from names you already used. Devices with a real serial number keep their name on any
  connector; devices without one (or with a placeholder like `0000`/`0001`) keep it per model **and
  location**, so two identical boards plugged in at the same time get different names.
- **Name-location label:** every device is shown as `name-location` (e.g. `ESP8266MOD-1444` for USB path
  `1-4.4.4`). The location is not stored: it reflects where the device is plugged in right now.
- **Colors follow the wiring:** PC connector (empty / in use), hub level (1–5) and hub port number (1–7);
  the device family (AVR, ESP, STM32, RP2040, adapter) is shown on the icon and a tag.
- **Power warning:** if a hub powered by the PC has devices declaring more than its port gives (500 mA
  at USB 2.0, 900 mA at USB 3), it is flagged. Hub power stays "not confirmed" until you note it.
- **History** of connections and disconnections; disconnected devices stay greyed out for 5 minutes.
- Web page and terminal view, same data.

## Requirements

Linux or Windows 10/11, and Python 3 (standard library only). No external packages, no Electron.
On Windows, write `python` instead of `python3` and `\` instead of `/` in the commands.

## Quick start

```bash
git clone https://github.com/Merdock1/USB-Tools-Dev.git
cd USB-Tools-Dev
python3 usbmap/web.py        # opens http://127.0.0.1:8766 in the browser
python3 usbmap/consola.py    # same tree in the terminal (Ctrl+C to quit)
```

Full usage guide: [`usbmap/README.md`](usbmap/README.md) ([español](usbmap/README.es.md)).

## Repository layout

| Path | Contents |
|---|---|
| `usbmap/` | Version 2: the USB map (web + terminal) |

Personal data stays local: names, full serial numbers and power notes are stored in
`usbmap/banco.local.json`, which is excluded from git.

## Status

- USB map (tree, web and terminal): done and tested with real boards (December 2026).
- Next: board profiles (chip, flash, MAC, attached modules and pins, flashing history) and a
  command-line tool for the test bench, sharing the same core.

Documentation and code comments are in English; every README has a Spanish version (`README.es.md`).
The web page is available in English and Spanish (ES / EN switch); the terminal view is in Spanish.

## Credits

- **Fernando Montes de Oca**: author and owner; ideas, decisions, testing with real boards.
- **Claude** (Anthropic): design, `usbmap/` code and documentation.
- **DSH** (DeepSeek, local harness): work on the test-bench PC, commands and git.

## License

MIT. See [`LICENSE`](LICENSE).
