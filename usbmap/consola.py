#!/usr/bin/env python3
"""
consola.py -- the same USB map "from the PC outwards", in the terminal.

    python3 consola.py

It does not clear the screen on every pass: it only rewrites the lines that changed. Ctrl+C quits.
Read-only: it never opens serial ports.
"""
import argparse
import shutil
import signal
import sys
import time

import nucleo

E = "\x1b["
# Wiring colors (same as the web page): connector empty / in use, hub by level, port 1 to 7
CABLE = {"libre": "38;5;241", "ocupado": "38;5;255", "h1": "38;5;33", "h2": "38;5;63", "h3": "38;5;135",
         "h4": "38;5;39", "h5": "38;5;109", "p1": "38;5;196", "p2": "38;5;208", "p3": "38;5;220",
         "p4": "38;5;41", "p5": "38;5;37", "p6": "38;5;205", "p7": "38;5;180"}
COL = {"avr": "38;5;37", "esp": "38;5;214", "stm32": "38;5;78", "rp2040": "38;5;204",
       "adaptador": "38;5;141", "serie": "38;5;179", "hub": "38;5;246", "otro": "38;5;137"}
GRIS, NEG, ROJO, VERDE, AMAR, FIN = E + "38;5;240m", E + "1m", E + "38;5;203m", E + "38;5;78m", E + "38;5;214m", E + "0m"
TIPO = {"hub": "hub", "serie": "serie", "mouse": "mouse", "teclado": "teclado", "hid": "entrada",
        "almacenamiento": "almacenamiento", "red": "red", "cámara": "cámara", "audio": "audio", "inalámbrico": "inalámbrico", "otro": "otro"}


def vel(s):
    """Link speed as short text: "1,5M", "12M", "480M" or G for USB 3."""
    try:
        v = float(s)
    except ValueError:
        return ""
    return "1,5M" if v <= 1.5 else "12M" if v <= 12 else "480M" if v <= 480 else "%gG" % (v / 1000)


def lineas(foto, ancho):
    """Builds the tree lines (with ANSI colors) and the history from a snapshot of the watcher."""
    lista = foto["dispositivos"] + [dict(r, reciente=True) for r in foto["recientes"]]
    hijos = {}
    for d in lista:
        hijos.setdefault(d["padre"], []).append(d)
    for v in hijos.values():
        v.sort(key=lambda d: (d.get("orden", 0), [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in d.get("ruta_usb", d["ruta"]).replace("con:usb", "").replace("-port", ".").replace("-", ".").split(".")]))
    out = [NEG + "■ Esta PC" + FIN + GRIS + "   %d externos · solo lectura" % len(foto["dispositivos"]) + FIN]

    def rec(padre, prefijo):
        """Walks the tree: adds the line of each child of "padre" and continues with its children."""
        h = hijos.get(padre, [])
        for i, d in enumerate(h):
            ult = i == len(h) - 1
            rama = "└─ " if ult else "├─ "
            r = d.get("ruta_usb", d["ruta"])
            if d["tipo"] == "conector":
                cable = "ocupado" if d.get("ocupado") else "libre"
            elif d["tipo"] == "hub":
                cable = "h%d" % min(len(r.split(".")), 5)
            else:
                ult_num = r.replace("-", ".").split(".")[-1]
                cable = "p%d" % (((int(ult_num) if ult_num.isdigit() else 1) - 1) % 7 + 1)
            cc = E + CABLE[cable] + "m"                       # name: wiring color
            fam = d["familia"] if d.get("familia") in COL and d["tipo"] not in ("hub", "conector") else "otro"
            c = E + COL.get(fam, COL["otro"]) + "m"          # serial port: family color
            if d["tipo"] == "conector":
                clave = d["ruta"][4:]
                forma = ("USB-" + d["forma"]) if d.get("forma") else "forma sin anotar"
                txt = "%s%s%s  %s" % (cc + NEG, d.get("nombre") or "Conector " + clave.replace("usb", "").replace("-port", "-"), FIN,
                                       GRIS + " · ".join([forma, "USB 2.0 + USB 3" if d["usb3"] else "USB 2.0"] + ([] if d["ocupado"] else ["vacío"])) + FIN)
                out.append(prefijo + ("└─ " if ult else "├─ ") + txt)
                rec(d["ruta"], prefijo + ("   " if ult else "│  "))
                continue
            nombre = d.get("nombre") or d.get("nombre_sistema") or d.get("producto") or d.get("chip") or d["vidpid"]
            partes_ruta = d.get("ruta_usb", d["ruta"]).replace("-", ".").split(".")
            nombre += "-" + (".".join(partes_ruta) if any(len(x) > 1 for x in partes_ruta) else "".join(partes_ruta))
            partes = [cc + NEG + nombre + FIN]
            if d.get("unidad"):
                partes.append(c + "u%s" % d["unidad"] + FIN)
            if d["ttys"]:
                partes.append(c + " ".join("/dev/" + t for t in d["ttys"]) + FIN)
            info = [TIPO.get(d["tipo"], d["tipo"])]
            if d.get("chip") and d["chip"] != nombre:
                info.append(d["chip"])
            if vel(d.get("velocidad", "")):
                info.append(vel(d["velocidad"]))
            if d["tipo"] == "hub":
                a = d.get("alimentacion")
                info.append("alimentación: PC" if a == "pc" else "alimentación: externa" if a == "externa" else "alimentación: sin anotar")
            partes.append(GRIS + " · ".join(info) + "  " + d["ruta"] + FIN)
            if d.get("uso"):
                partes.append(ROJO + "en uso: " + ", ".join(u["comando"] for u in d["uso"]) + FIN)
            if d.get("aviso"):
                partes.append(AMAR + "⚠ " + d["aviso"] + FIN)
            linea = prefijo + rama + "  ".join(partes)
            if d.get("reciente"):
                linea = GRIS + prefijo + rama + "(desconectado %s) %s  %s" % (d.get("desde", ""), nombre, d.get("ruta_usb", d["ruta"])) + FIN
            out.append(linea)
            rec(d["ruta"], prefijo + ("   " if ult else "│  "))
    rec("pc", "")
    if not any(d["tipo"] != "conector" for d in foto["dispositivos"]):
        out.append(GRIS + "   (no hay nada conectado en los USB de la PC)" + FIN)
    out.append("")
    out.append(GRIS + "── Historial " + "─" * max(0, ancho - 14) + FIN)
    for hora, tipo, texto in reversed(foto["historial"][-12:]):
        marca = VERDE + "+" if tipo == "alta" else ROJO + "−" if tipo == "baja" else GRIS + "·"
        out.append(GRIS + hora + FIN + " " + marca + FIN + " " + texto)
    return out


def main():
    """Console loop: reads the USB tree and rewrites only the lines that changed. Ctrl+C quits."""
    ap = argparse.ArgumentParser(description="Mapa USB en la terminal (solo lectura)")
    ap.add_argument("--periodo", type=float, default=0.5)
    ap.add_argument("--raiz", default="/", help=argparse.SUPPRESS)
    a = ap.parse_args()
    nucleo.RAIZ = a.raiz
    vig = nucleo.Vigia()
    salida = sys.stdout
    salida.write(E + "?1049h" + E + "?25l" + E + "2J")   # alternate screen, no cursor, cleared ONCE
    previas, tam_prev = [], None

    def terminar(*_):
        """Restores the terminal (visible cursor, original screen) and exits."""
        salida.write(E + "?25h" + E + "?1049l")
        salida.flush()
        sys.exit(0)
    signal.signal(signal.SIGTERM, terminar)
    try:
        while True:
            vig.paso()
            tam = shutil.get_terminal_size((100, 30))
            nuevas = lineas(vig.foto(), tam.columns)[: tam.lines - 1]
            if tam != tam_prev:            # size changed: redraw everything once
                salida.write(E + "2J")
                previas, tam_prev = [], tam
            for i in range(max(len(nuevas), len(previas))):
                nueva = nuevas[i] if i < len(nuevas) else ""
                if i >= len(previas) or previas[i] != nueva:
                    salida.write("%s%d;1H%s%sK" % (E, i + 1, nueva, E))   # only this line
            salida.flush()
            previas = nuevas
            time.sleep(a.periodo)
    except KeyboardInterrupt:
        terminar()


if __name__ == "__main__":
    main()
