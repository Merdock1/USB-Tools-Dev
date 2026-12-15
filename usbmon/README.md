# usbmon — USB serial ports of the test bench (version 1)

*Versión en español: [README.es.md](README.es.md)*

> Superseded by [`usbmap/`](../usbmap/README.md) (tree view, names, colors). Kept for reference.

Local web page that shows what is plugged into each USB serial port. When you plug something in,
its card appears; when you unplug it, it disappears. The rest of the screen does not move.

```
python3 usbmon.py                  # opens http://127.0.0.1:8765
python3 usbmon.py --sin-navegador  # if you prefer to open it yourself
```

Ctrl+C to close it. Python 3 standard library only.

- **Read-only:** it never opens a serial port (opening one can reset an Arduino or add noise to a
  running test). It reads `/dev/serial/by-id`, `/sys` and `/proc` every half second.
- **This PC only:** listens on 127.0.0.1.
- Shows the current `ttyUSB`/`ttyACM`, the stable `by-id` name, the chip, the masked serial number
  (last 4 characters), the FTDI latency and **which program has the port open** ("En uso").
- `placas.json` (optional, kept local, not in the repository): which board each port is, matched by
  part of the `by-id` name. Without it, devices show their system name.
