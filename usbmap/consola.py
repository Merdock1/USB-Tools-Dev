#!/usr/bin/env python3
"""
consola.py -- the same USB map "from the PC outwards", in the terminal.

    python3 consola.py                               # live tree; "m" opens the edit menu, "q" quits
    python3 consola.py --nombre 1-4.2 "Nano V1"      # rename a device and exit ("" = system name)
    python3 consola.py --alimentacion 1-4 pc         # hub power: pc, externa or "" and exit

It does not clear the screen on every pass: it only rewrites the lines that changed.
It never opens serial ports. Edits are saved in banco.local.json, the same file the web page uses.
"""
import argparse
import os
import shutil
import signal
import sys
import time

try:                    # Linux / Mac: read single keys with termios
    import select
    import termios
    import tty
    POSIX = True
except ImportError:     # Windows: msvcrt reads single keys
    import msvcrt
    POSIX = False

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


def pto(t):
    """Serial port name: /dev/ttyUSB0 on Linux, COM3 on Windows."""
    return t if t.upper().startswith("COM") else "/dev/" + t


def vel(s, mas=False):
    """Speed as short text: "1,5M", "12M", "480M" or G for USB 3 ("10G+" when it may be more)."""
    try:
        v = float(s)
    except (TypeError, ValueError):
        return ""
    t = "1,5M" if v <= 1.5 else "12M" if v <= 12 else "480M" if v <= 480 else "%gG" % (v / 1000)
    return t + ("+" if mas else "")


def gen(s, mas=False):
    """Top speed with its generation: "USB 3 Gen 2 · 10 Gb/s"; "sin dato" when unknown."""
    try:
        v = float(s)
    except (TypeError, ValueError):
        return "sin dato"
    if not v:
        return "sin dato"
    g = ("USB 1.1 Low Speed" if v <= 1.5 else "USB 1.1" if v <= 12 else "USB 2.0" if v <= 480 else
         "USB 3 Gen 1" if v <= 5000 else "USB 3 Gen 2" if v <= 10000 else "USB 3 Gen 2x2")
    t = ("%g Mb/s" % v).replace(".", ",") if v < 1000 else "%g Gb/s" % (v / 1000)
    return "%s · %s%s" % (g, t, " o más" if mas else "")


def velocidades(d):
    """The two speeds of a device for the tree line: "máx 10G+ · ahora 5G" (amber when slower than it can)."""
    if not d.get("velocidad") and not d.get("velocidad_maxima"):
        return ""
    t = "máx %s · ahora %s" % (vel(d.get("velocidad_maxima"), d.get("velocidad_maxima_mas")) or "sin dato",
                               vel(d.get("velocidad"), d.get("velocidad_mas")) or "sin dato")
    return (FIN + AMAR + t + " (más lento de lo que puede)" + FIN + GRIS) if d.get("lento") else t


def lineas(foto, ancho):
    """Builds the tree lines (with ANSI colors) and the history from a snapshot of the watcher."""
    lista = foto["dispositivos"] + [dict(r, reciente=True) for r in foto["recientes"]]
    hijos = {}
    for d in lista:
        hijos.setdefault(d["padre"], []).append(d)
    for v in hijos.values():
        v.sort(key=lambda d: (d.get("orden", 0), [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in d.get("ruta_usb", d["ruta"]).replace("con:usb", "").replace("-port", ".").replace("-", ".").split(".")]))
    out = [NEG + "■ Esta PC" + FIN + GRIS + "   %d externos · m: menú para editar · q: salir" % len(foto["dispositivos"]) + FIN]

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
                partes.append(c + " ".join(pto(t) for t in d["ttys"]) + FIN)
            info = [TIPO.get(d["tipo"], d["tipo"])]
            if d.get("chip") and d["chip"] != nombre:
                info.append(d["chip"])
            if velocidades(d):
                info.append(velocidades(d))
            if d["tipo"] == "hub":
                a = d.get("alimentacion")
                info.append("alimentación: PC" if a == "pc" else "alimentación: externa" if a == "externa" else "alimentación: sin confirmar")
            partes.append(GRIS + " · ".join(info) + "  " + d["ruta"] + FIN)
            if d.get("serie_repetida"):
                partes.append(AMAR + "serie repetida" + FIN)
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


def lugar(ruta):
    """Short location of a USB path: "1-4.4.4" -> "1444" (with dots if a number has two digits)."""
    p = ruta.replace("-", ".").split(".")
    return ".".join(p) if any(len(x) > 1 for x in p) else "".join(p)


def etiqueta(d):
    """Name-location label, as on the web page (e.g. "ESP8266MOD-1444")."""
    if d["tipo"] == "conector":
        return d.get("nombre") or "Conector " + d["ruta"][4:].replace("usb", "").replace("-port", "-")
    return (d.get("nombre") or d.get("nombre_sistema") or d["vidpid"]) + "-" + lugar(d["ruta"])


def en_arbol(visibles):
    """Devices in tree order (parent before children), with their depth."""
    hijos = {}
    for d in visibles.values():
        hijos.setdefault(d["padre"], []).append(d)
    clave = lambda d: (d.get("orden", 0), [(0, int(x), "") if x.isdigit() else (1, 0, x)
                                           for x in d["ruta"].replace("con:usb", "").replace("-port", ".").replace("-", ".").split(".")])
    out = []

    def rec(p, nivel):
        """Adds the children of p and goes down."""
        for d in sorted(hijos.get(p, []), key=clave):
            out.append((d, nivel))
            rec(d["ruta"], nivel + 1)
    rec("pc", 0)
    return out


def preguntar(texto):
    """Reads a line; Ctrl+D or Ctrl+C count as "back"."""
    try:
        return input(texto).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return ""


def detalle(d):
    """Prints every detail of a device or connector, like the details panel of the web page."""
    if d["tipo"] == "conector":
        filas = [("puertos del sistema", " + ".join(d.get("puertos", []))), ("tipo de conexión", d.get("tipo_conexion", "")),
                 ("forma", ("USB-" + d["forma"]) if d.get("forma") else "sin anotar"), ("USB 3", "sí" if d.get("usb3") else "no")]
    else:
        filas = [("nombre del sistema", d.get("nombre_sistema", "")), ("puerto", " ".join(pto(t) for t in d.get("ttys", []))),
                 ("ruta USB", d["ruta"]), ("VID:PID", d.get("vidpid", "")), ("fabricante", d.get("fabricante", "")),
                 ("producto", d.get("producto", "")), ("chip", d.get("chip", "")), ("serie", d.get("serie", "")),
                 ("drivers", ", ".join(d.get("drivers", []))), ("velocidad máxima del aparato", gen(d.get("velocidad_maxima"), d.get("velocidad_maxima_mas")) if velocidades(d) else ""),
                 ("velocidad actual en esta PC", ((vel(d.get("velocidad"), d.get("velocidad_mas")) or "sin dato") +
                                                  (" (más lento de lo que puede)" if d.get("lento") else "")) if velocidades(d) else ""),
                 ("controlador USB 2 del hub", ("máx %s · ahora %s" % (vel(d.get("velocidad_usb2_maxima")) or "sin dato", vel(d.get("velocidad_usb2"))))
                  if d.get("velocidad_usb2") else ""),
                 ("consumo declarado", d.get("consumo", "")), ("by-id", "  ".join(d.get("byid", []))),
                 ("en uso", ", ".join("%s: %s (pid %s)" % (u["tty"], u["comando"], u["pid"]) for u in d.get("uso", [])))]
        if d["tipo"] == "hub":
            filas.append(("alimentación", {"pc": "PC", "externa": "externa"}.get(d.get("alimentacion"), "sin confirmar")))
            filas.append(("pide lo conectado debajo", "%s mA" % d.get("consumo_debajo", 0)))
        filas.append(("se reconoce por", "su serie (el nombre la sigue a cualquier conector)" if d.get("por_serie")
                      else "lugar: su serie está repetida en otro aparato conectado (chips clonados)" if d.get("serie_repetida")
                      else "modelo y lugar (si se mueve, hay que volver a nombrarla)"))
    print()
    print(NEG + etiqueta(d) + FIN)
    for k, v in filas:
        if v:
            print("  %s%-26s%s %s" % (GRIS, k, FIN, v))


def pedir_nombre(d):
    """Asks for a device name, showing the names already used as numbered suggestions."""
    usados = nucleo.nombres_usados()
    print()
    print("Nombre actual: %s   (del sistema: %s)" % (d.get("nombre") or "—", d.get("nombre_sistema", "")))
    if usados:
        print(GRIS + "Nombres ya usados:" + FIN)
        for i, n in enumerate(usados, 1):
            print("  %s%2d%s %s" % (GRIS, i, FIN, n))
    r = preguntar("Escribí el nombre o el número de uno usado (- = nombre del sistema, Enter = cancelar): ")
    if not r:
        return None
    if r == "-":
        return ""
    if r.isdigit() and 1 <= int(r) <= len(usados):
        return usados[int(r) - 1]
    return r


def guardar(accion, *args, **kw):
    """Runs a save function of the core and tells whether it worked."""
    try:
        accion(*args, **kw)
        print(VERDE + "guardado" + FIN)
    except (ValueError, OSError) as e:
        print(ROJO + "no se pudo guardar: %s" % e + FIN)
    time.sleep(0.8)


def menu():
    """Edit menu: the same edits as the web page (names, hub power, connector shape, name and order)."""
    while True:
        visibles = nucleo.externos(nucleo.escanear())
        lista = en_arbol(visibles)
        sys.stdout.write(E + "2J" + E + "H")
        print(NEG + "Menú de edición" + FIN + GRIS + "  (lo mismo que en la página; se guarda en banco.local.json)" + FIN)
        print()
        for i, (d, nivel) in enumerate(lista, 1):
            extra = d["tipo"] if d["tipo"] != "serie" else " ".join(pto(t) for t in d.get("ttys", [])) or "serie"
            print("  %3d  %s%s  %s%s  %s%s" % (i, "   " * nivel, etiqueta(d), GRIS, extra, d["ruta"] if d["tipo"] != "conector" else "", FIN))
        print()
        r = preguntar("Número para elegir · r = recargar · Enter = volver al mapa: ").lower()
        if not r:
            return
        if r == "r" or not r.isdigit() or not 1 <= int(r) <= len(lista):
            continue
        d = lista[int(r) - 1][0]
        while True:
            detalle(d)
            print()
            if d["tipo"] == "conector":
                ops = "n = nombre · f = forma (USB-A / USB-C) · s = subir · b = bajar"
            elif d["tipo"] == "hub":
                ops = "n = nombre · a = alimentación (PC / externa)"
            else:
                ops = "n = nombre"
            op = preguntar(ops + " · Enter = volver: ").lower()
            if not op:
                break
            if op == "n" and d["tipo"] == "conector":
                nuevo = preguntar("Nombre del conector (p. ej. izquierdo; - = sin nombre; Enter = cancelar): ")
                if nuevo:
                    guardar(nucleo.guardar_conector, d["ruta"][4:], nombre="" if nuevo == "-" else nuevo)
            elif op == "n":
                nuevo = pedir_nombre(d)
                if nuevo is not None:
                    guardar(nucleo.guardar_nombre, d["ruta"], nuevo, huella=d.get("huella"))
            elif op == "a" and d["tipo"] == "hub":
                v = preguntar("Alimentación: p = PC · e = externa · - = borrar · Enter = cancelar: ").lower()
                if v in ("p", "e", "-"):
                    guardar(nucleo.guardar_alimentacion, d["ruta"], {"p": "pc", "e": "externa", "-": ""}[v])
            elif op == "f" and d["tipo"] == "conector":
                v = preguntar("Forma: a = USB-A · c = USB-C · - = borrar · Enter = cancelar: ").lower()
                if v in ("a", "c", "-"):
                    guardar(nucleo.guardar_conector, d["ruta"][4:], forma={"a": "A", "c": "C", "-": ""}[v])
            elif op in ("s", "b") and d["tipo"] == "conector":
                cs = [x["ruta"][4:] for x in sorted((x for x in visibles.values() if x["tipo"] == "conector"), key=lambda x: x["orden"])]
                i = cs.index(d["ruta"][4:])
                j = i - 1 if op == "s" else i + 1
                if 0 <= j < len(cs):
                    cs[i], cs[j] = cs[j], cs[i]
                    guardar(nucleo.guardar_orden, cs)
            # re-read the device so the details show the change
            visibles = nucleo.externos(nucleo.escanear())
            d = visibles.get(d["ruta"], d)


def main():
    """Console loop: reads the USB tree and rewrites only the lines that changed. "m" opens the menu, "q" quits."""
    ap = argparse.ArgumentParser(description="Mapa USB en la terminal. Durante la vista: m = menú para editar, q = salir.")
    ap.add_argument("--periodo", type=float, default=0.5)
    ap.add_argument("--nombre", nargs=2, metavar=("RUTA", "NOMBRE"), help='pone un nombre y sale ("" = nombre del sistema)')
    ap.add_argument("--alimentacion", nargs=2, metavar=("RUTA", "VALOR"), help='alimentación de un hub: pc, externa o "" y sale')
    ap.add_argument("--raiz", default="/", help=argparse.SUPPRESS)
    a = ap.parse_args()
    nucleo.RAIZ = a.raiz
    if a.nombre or a.alimentacion:
        try:
            if a.nombre:
                nucleo.guardar_nombre(a.nombre[0], a.nombre[1])
            if a.alimentacion:
                nucleo.guardar_alimentacion(a.alimentacion[0], a.alimentacion[1])
            print("guardado")
        except (ValueError, OSError) as e:
            sys.exit("no se pudo guardar: %s" % e)
        return
    vig = nucleo.Vigia()
    salida = sys.stdout
    teclas = sys.stdin.isatty()
    if not POSIX:
        os.system("")                                    # Windows 10+: turns on the terminal color codes
    fd = sys.stdin.fileno()
    modo_normal = termios.tcgetattr(fd) if (teclas and POSIX) else None
    salida.write(E + "?1049h" + E + "?25l" + E + "2J")   # alternate screen, no cursor, cleared ONCE
    if teclas and POSIX:
        tty.setcbreak(fd)                                # read single keys without Enter
    previas, tam_prev = [], None
    falla = {"desde": "", "error": "", "ultimo_ok": ""}    # a failed USB read: shown on the first line, retried
    foto = {"dispositivos": [], "recientes": [], "historial": [], "nombres_usados": [], "aviso_sistema": ""}
    restaurada = []

    def restaurar():
        """Restores the terminal (normal keyboard mode, visible cursor, original screen), once."""
        if restaurada:
            return
        restaurada.append(True)
        if teclas and POSIX:
            termios.tcsetattr(fd, termios.TCSADRAIN, modo_normal)
        salida.write(E + "?25h" + E + "?1049l")
        salida.flush()

    def terminar(*_):
        """Restores the terminal and exits."""
        restaurar()
        sys.exit(0)
    signal.signal(signal.SIGTERM, terminar)

    def tecla(espera):
        """Waits up to "espera" seconds for a key; returns it in lower case, or "" if none was pressed."""
        if POSIX:
            listo, _, _ = select.select([sys.stdin], [], [], espera)
            return sys.stdin.read(1).lower() if listo else ""
        fin = time.time() + espera
        while time.time() < fin:
            if msvcrt.kbhit():
                return msvcrt.getwch().lower()
            time.sleep(0.05)
        return ""
    try:
        while True:
            hora = time.strftime("%H:%M:%S")
            try:
                vig.paso()
                foto = vig.foto()
                falla.update(desde="", error="", ultimo_ok=hora)
            except Exception as e:      # noqa: BLE001 -- the map keeps the last good read and tries again
                if not falla["desde"]:
                    falla["desde"] = hora
                falla["error"] = "%s: %s" % (type(e).__name__, e)
            tam = shutil.get_terminal_size((100, 30))
            nuevas = lineas(foto, tam.columns)
            if not falla["error"] and vig.omitidos:
                nuevas = [AMAR + ("no se pudieron leer: %s" % "; ".join("%s (%s)" % kv for kv in sorted(vig.omitidos.items())))[: tam.columns] + FIN] + nuevas
            if falla["error"]:
                nuevas = [AMAR + ("la lectura de los USB falla desde %s · última lectura buena %s · %s"
                                  % (falla["desde"], falla["ultimo_ok"] or "ninguna", falla["error"]))[: tam.columns] + FIN] + nuevas
            nuevas = nuevas[: tam.lines - 2]
            if teclas:   # fixed help bar on the last line, in reverse video so it is always visible
                barra = " m = menú para editar (nombres, alimentación, conectores)   ·   q = salir "
                nuevas += [""] * (tam.lines - 1 - len(nuevas))
                nuevas.append(E + "7m" + NEG + barra[: tam.columns] + FIN)
            if tam != tam_prev:            # size changed: redraw everything once
                salida.write(E + "2J")
                previas, tam_prev = [], tam
            for i in range(max(len(nuevas), len(previas))):
                nueva = nuevas[i] if i < len(nuevas) else ""
                if i >= len(previas) or previas[i] != nueva:
                    salida.write("%s%d;1H%s%sK" % (E, i + 1, nueva, E))   # only this line
            salida.flush()
            previas = nuevas
            if not teclas:
                time.sleep(a.periodo)
                continue
            k = tecla(a.periodo)                 # wait for a key or the next pass
            if k:
                if k == "q":
                    terminar()
                if k == "m":
                    if POSIX:
                        termios.tcsetattr(fd, termios.TCSADRAIN, modo_normal)   # normal typing for the menu
                    salida.write(E + "?25h")
                    salida.flush()
                    try:
                        menu()
                    except Exception as e:      # noqa: BLE001 -- back to the map, with the reason on top
                        falla.update(desde=falla["desde"] or time.strftime("%H:%M:%S"),
                                     error="menú: %s: %s" % (type(e).__name__, e))
                    if POSIX:
                        tty.setcbreak(fd)
                    salida.write(E + "?25l" + E + "2J")
                    previas, tam_prev = [], None   # redraw the whole map after the menu
    except KeyboardInterrupt:
        pass
    finally:
        restaurar()     # whatever happens, the terminal is left as it was


if __name__ == "__main__":
    main()
