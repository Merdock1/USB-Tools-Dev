"""
nucleo.py -- reads the Linux USB tree (/sys/bus/usb/devices) and builds the view
"from the PC outwards" shared by the web page (web.py) and the terminal view (consola.py).

It only reads /sys, /dev/serial/by-id and /proc. It never opens a serial port.
"""
import hashlib
import json
import os
import re
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = "/"            # tests point this to a fake /sys tree
RECIENTE_S = 300      # seconds a disconnected device stays greyed out
ESPERA_S = 2.0        # a new device goes to the history once the system finished setting it up (tty, by-id)


def ruta(*p):
    """Builds a path inside RAIZ (in tests, RAIZ points to a fake /sys tree)."""
    return os.path.join(RAIZ, *[x.lstrip("/") for x in p])


def leer(path):
    """Reads a text file and returns its stripped content; "" if it does not exist."""
    try:
        with open(path, errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def cargar_json(nombre, clave):
    """Returns the list under "clave" from a JSON file in this folder; empty list if missing or broken."""
    try:
        with open(os.path.join(AQUI, nombre)) as f:
            return json.load(f).get(clave, [])
    except (OSError, ValueError):
        return []


# Known USB-serial bridge chips (VID:PID). Source: IDs published by each vendor and the
# usb.ids database; used only to show a short name.
CHIPS = {
    "1a86:7523": "CH340", "1a86:55d3": "CH343", "1a86:55d4": "CH9102",
    "10c4:ea60": "CP2102", "0403:6001": "FTDI FT232R", "0403:6015": "FTDI FT231X",
    "2341:0042": "Mega 2560 (16U2)", "2341:0043": "Uno (16U2)",
    "0483:5740": "STM32 CDC", "0483:3748": "ST-Link V2", "2e8a:000a": "RP2040 CDC", "2e8a:0003": "RP2040",
    "303a:1001": "ESP32-S3 USB",
    # boards in bootloader mode: no serial port, but we still know which board it is
    "0483:572a": "STM32 en modo carga (HID de WeAct)", "0483:df11": "STM32 en modo carga (DFU)",
}

CLASES = {"09": "hub", "08": "almacenamiento", "0e": "cámara", "01": "audio", "e0": "inalámbrico"}


def enmascarar(texto, serie):
    """Replaces the full serial number with "…" + its last 4 characters inside a text."""
    if serie and len(serie) > 4 and serie in texto:
        return texto.replace(serie, "…" + serie[-4:])
    return texto


def mapa_byid():
    """{tty: by-id name}"""
    out = {}
    d = ruta("dev/serial/by-id")
    try:
        for n in os.listdir(d):
            out[os.path.basename(os.path.realpath(os.path.join(d, n)))] = n
    except OSError:
        pass
    return out


def quien_lo_usa():
    """{tty: [(pid, command)]}, only processes this user can see."""
    uso = {}
    proc = ruta("proc")
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return uso
    for pid in pids:
        fd_dir = os.path.join(proc, pid, "fd")
        try:
            fds = os.listdir(fd_dir)
        except OSError:
            continue
        for fd in fds:
            try:
                destino = os.readlink(os.path.join(fd_dir, fd))
            except OSError:
                continue
            m = re.match(r"^/dev/(tty(?:USB|ACM)\d+)$", destino)
            if m:
                par = (int(pid), leer(os.path.join(proc, pid, "comm")) or "?")
                if par not in uso.setdefault(m.group(1), []):
                    uso[m.group(1)].append(par)
    return uso


def interfaces(dev_dir, nombre):
    """Device interfaces: class, protocol, driver and the ttys attached to them."""
    out = []
    try:
        hijos = sorted(os.listdir(dev_dir))
    except OSError:
        return out
    for h in hijos:
        if not h.startswith(nombre + ":"):
            continue
        idir = os.path.join(dev_dir, h)
        drv = os.path.join(idir, "driver")
        ttys = []
        try:
            for x in os.listdir(idir):
                if re.match(r"^ttyUSB\d+$", x):
                    ttys.append(x)
                elif x == "tty":
                    ttys += [t for t in os.listdir(os.path.join(idir, "tty")) if re.match(r"^tty(ACM|USB)\d+$", t)]
        except OSError:
            pass
        out.append({
            "clase": leer(os.path.join(idir, "bInterfaceClass")),
            "protocolo": leer(os.path.join(idir, "bInterfaceProtocol")),
            "driver": os.path.basename(os.path.realpath(drv)) if os.path.exists(drv) else "",
            "ttys": ttys,
        })
    return out


REDES = ("r8152", "asix", "ax88179_178a", "cdc_ether", "cdc_ncm", "rndis_host", "smsc95xx", "dm9601", "r8188eu", "rtl8xxxu", "mt7601u")


def tipo_de(d):
    """Decides what the device is (hub, serial, mouse, keyboard, network, storage…) from its USB class and drivers."""
    if d["clase"] == "09":
        return "hub"
    if d["ttys"]:
        return "serie"
    if any(i["driver"] in REDES for i in d["interfaces"]):
        return "red"
    for i in d["interfaces"]:
        if i["clase"] == "03":
            return {"01": "teclado", "02": "mouse"}.get(i["protocolo"], "hid")
        if i["clase"] == "08":
            return "almacenamiento"
        if i["clase"] in ("0e", "10"):
            return "cámara"
        if i["clase"] == "01":
            return "audio"
        if i["clase"] == "e0":
            return "inalámbrico"
    return CLASES.get(d["clase"], "otro")


def familia(texto):
    """Board family (avr, esp, stm32, rp2040, adapter) from words in the name, chip or product."""
    t = texto.lower()
    for clave, fam in (("rs-485", "adaptador"), ("rs485", "adaptador"), ("adaptador", "adaptador"),
                       ("nano", "avr"), ("mega", "avr"), ("uno", "avr"), ("16u2", "avr"),
                       ("esp", "esp"), ("stm32", "stm32"), ("f411", "stm32"), ("rp2040", "rp2040")):
        if clave in t:
            return fam
    return "otro"


def coincide(regla, d):
    """True if an alias.json rule (serial, vidpid, path or part of the by-id) matches this device."""
    if regla.get("serie") and regla["serie"] == d["serie_completa"]:
        return True
    if regla.get("vidpid") and regla["vidpid"] != d["vidpid"]:
        return False
    if regla.get("ruta") and regla["ruta"] != d["ruta"]:
        return False
    if regla.get("byid") and not any(regla["byid"] in b for b in d["byid_crudo"]):
        return False
    return bool(regla.get("vidpid") or regla.get("ruta") or regla.get("byid"))


def escanear():
    """Returns {path: device} for every USB device (internal ones included)."""
    base = ruta("sys/bus/usb/devices")
    byid = mapa_byid()
    uso = quien_lo_usa()
    alias = cargar_json("alias.json", "dispositivos")
    ocultar = cargar_json("alias.json", "ocultar")
    propios = cargar_banco().get("nombres", {})
    todos = {}
    try:
        nombres = os.listdir(base)
    except OSError:
        return todos
    for n in nombres:
        if ":" in n or not re.match(r"^(usb\d+|\d+-[\d.]+)$", n):
            continue
        dd = os.path.realpath(os.path.join(base, n))
        vid, pid = leer(os.path.join(dd, "idVendor")), leer(os.path.join(dd, "idProduct"))
        if not vid and not n.startswith("usb"):
            continue    # still being set up by Linux: it will show on the next pass, complete
        serie = leer(os.path.join(dd, "serial"))
        d = {
            "ruta": n,
            "raiz": n.startswith("usb"),
            "vidpid": "%s:%s" % (vid, pid),
            "fabricante": leer(os.path.join(dd, "manufacturer")),
            "producto": leer(os.path.join(dd, "product")),
            "serie_completa": serie,
            "serie": ("…" + serie[-4:]) if len(serie) > 4 else serie,
            "clase": leer(os.path.join(dd, "bDeviceClass")),
            "velocidad": leer(os.path.join(dd, "speed")),
            "consumo": leer(os.path.join(dd, "bMaxPower")),
            "removable": leer(os.path.join(dd, "removable")) or "unknown",
            "autoalimentado": bool(int(leer(os.path.join(dd, "bmAttributes")) or "0", 16) & 0x40),
            "interfaces": interfaces(dd, n),
        }
        d["ttys"] = sorted({t for i in d["interfaces"] for t in i["ttys"]})
        d["drivers"] = sorted({i["driver"] for i in d["interfaces"] if i["driver"]})
        d["byid_crudo"] = [byid[t] for t in d["ttys"] if t in byid]
        d["byid"] = [enmascarar(b, serie) for b in d["byid_crudo"]]
        d["uso"] = [{"tty": t, "pid": p, "comando": c} for t in d["ttys"] for p, c in uso.get(t, [])]
        d["tipo"] = "raiz" if d["raiz"] else tipo_de(d)
        d["chip"] = CHIPS.get(d["vidpid"], "")
        if d["vidpid"] == "2e8a:0003" and not d["ttys"] and any(i["clase"] == "08" for i in d["interfaces"]):
            d["chip"] = "RP2040 en modo carga (BOOTSEL)"
        # How the device is recognized, to remember the name the owner gives it:
        # by serial number if it has one (works on any connector); otherwise by model (VID:PID + product).
        # Some chips report the same placeholder serial on every unit (Holtek: "0000", CP2102 on cheap
        # boards: "0001"): it cannot tell units apart, so it is treated as "no serial".
        # Real serials are longer (RP2040, Mega 16U2, FTDI: 8 characters or more).
        unica = serie if len(serie) >= 6 and not re.fullmatch(r"(.)\1*", serie) else ""
        d["clave"] = ("serie:" + unica) if unica else ("modelo:%s|%s" % (d["vidpid"], d["producto"]))
        # Without a useful serial, the location (connector or hub port) is the only way to tell two identical boards apart
        d["lugar"] = "" if unica else "lugar:%s|%s@%s" % (d["vidpid"], d["producto"], n)
        d["huella"] = hashlib.sha1((d["clave"] if unica else d["lugar"]).encode()).hexdigest()[:12]   # does not reveal the serial
        d["por_serie"] = bool(unica)
        d["nombre_sistema"] = d["producto"] or d["fabricante"] or d["chip"] or d["vidpid"]
        d["nombre"], d["unidad"], d["nota"] = "", "", ""
        for r in alias:
            if coincide(r, d):
                d["nombre"], d["unidad"], d["nota"] = r.get("nombre", ""), str(r.get("unidad", "")), r.get("nota", "")
                break
        if not isinstance(propios, dict):
            propios = {}
        # Without a useful serial, only the name given at this location counts. Names saved earlier "per model"
        # are ignored: they would give one board's name to an identical one (happened with the ESP8266 and the DevKit V1).
        d["nombre_usuario"] = propios.get(d["clave"] if unica else d["lugar"], "")
        if d["nombre_usuario"]:
            d["nombre"] = d["nombre_usuario"]
        d["oculto"] = any(coincide(r, d) for r in ocultar)
        fam = familia(" ".join([d["nombre"], d["chip"], d["producto"]]))
        if d["tipo"] == "serie":
            d["familia"] = fam if fam != "otro" else "serie"   # serial port of unknown family (e.g. a CP2102)
        else:
            d["familia"] = fam if (d["chip"] and fam != "otro") else d["tipo"]
        todos[n] = d
    return todos


BANCO = "banco.local.json"   # bench data noted by the owner (kept out of git)


def cargar_banco():
    """Reads banco.local.json (what the owner noted). Returns {} if missing or broken."""
    try:
        with open(os.path.join(AQUI, BANCO)) as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def guardar_alimentacion(ruta_usb, valor):
    """Notes where a hub takes its power from: "pc", "externa" (external) or "" (unknown)."""
    if not re.match(r"^\d+-[\d.]+$", ruta_usb) or valor not in ("pc", "externa", ""):
        raise ValueError("dato inválido")
    banco = cargar_banco()
    alim = banco.setdefault("alimentacion", {})
    if valor:
        alim[ruta_usb] = valor
    else:
        alim.pop(ruta_usb, None)
    tmp = os.path.join(AQUI, BANCO + ".tmp")
    with open(tmp, "w") as f:
        json.dump(banco, f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(AQUI, BANCO))


def mA(texto):
    """Extracts the number from a power text like "100mA" (0 if there is none)."""
    m = re.search(r"\d+", texto or "")
    return int(m.group(0)) if m else 0


def maquina():
    """Identifies the PC (connector names are stored per machine)."""
    m = "%s %s" % (leer(ruta("sys/class/dmi/id/sys_vendor")), leer(ruta("sys/class/dmi/id/product_version")) or leer(ruta("sys/class/dmi/id/product_name")))
    return m.strip() or "esta PC"


def conectores():
    """Physical connectors of the PC. Pairs each USB 2.0 port with its SuperSpeed peer.
    Returns {key: {...}} and {port: key} (e.g. "usb2-port2" -> "usb1-port2")."""
    base = ruta("sys/bus/usb/devices")
    puertos = {}
    try:
        raices = [r for r in os.listdir(base) if re.match(r"^usb\d+$", r)]
    except OSError:
        raices = []
    for r in raices:
        bus = r[3:]
        d = os.path.join(base, r, "%s-0:1.0" % bus)
        vel = leer(os.path.join(base, r, "speed"))
        try:
            nombres = [x for x in os.listdir(d) if re.match(r"^usb\d+-port\d+$", x)]
        except OSError:
            nombres = []
        for x in nombres:
            pd = os.path.join(d, x)
            peer = os.path.basename(os.path.realpath(os.path.join(pd, "peer"))) if os.path.exists(os.path.join(pd, "peer")) else ""
            puertos[x] = {"puerto": x, "bus": bus, "num": x.split("port")[1], "velocidad_raiz": vel,
                          "tipo_conexion": leer(os.path.join(pd, "connect_type")) or "unknown", "peer": peer}
    # USB-C: if the kernel publishes /sys/class/typec, the connector links its USB ports
    typec = {}
    tdir = ruta("sys/class/typec")
    try:
        for t in os.listdir(tdir):
            if not re.match(r"^port\d+$", t):
                continue
            info = {"modo": leer(os.path.join(tdir, t, "power_operation_mode"))}
            for x in os.listdir(os.path.join(tdir, t)):
                if re.match(r"^usb\d+-port\d+$", x):
                    typec[x] = info
    except OSError:
        pass
    grupos, de = {}, {}
    for x, p in sorted(puertos.items(), key=lambda kv: (int(kv[1]["bus"]), int(kv[1]["num"]))):
        if x in de:
            continue
        clave = x
        miembros = [x] + ([p["peer"]] if p["peer"] in puertos else [])
        tipos = {puertos[m]["tipo_conexion"] for m in miembros}
        if tipos <= {"hardwired", "not used"}:
            continue                       # internal or not wired: not shown
        vels = [float(puertos[m]["velocidad_raiz"] or 0) for m in miembros]
        tc = next((typec[m] for m in miembros if m in typec), None)
        grupos[clave] = {"clave": clave, "puertos": miembros, "usb3": max(vels) > 480,
                         "velocidad_max": max(vels), "tipo_conexion": "/".join(sorted(tipos)),
                         "typec": bool(tc), "typec_modo": (tc or {}).get("modo", "")}
        for m in miembros:
            de[m] = clave
    return grupos, de


def puerto_de(n):
    """Path of a device plugged straight into the PC (e.g. 1-2) -> port name (usb1-port2)."""
    m = re.match(r"^(\d+)-(\d+)$", n)
    return "usb%s-port%s" % (m.group(1), m.group(2)) if m else ""


def padre_de(n):
    """USB parent path: "1-4.2" -> "1-4"; "1-4" -> "usb1" (bus root); the root has no parent."""
    if n.startswith("usb"):
        return None
    bus, puerto = n.split("-", 1)
    return n.rsplit(".", 1)[0] if "." in puerto else "usb" + bus


def externos(todos):
    """Marks what is external and assigns each device its closest visible parent (or the PC)."""
    ext = {}

    def es_externo(n):
        """True if the device is outside the PC (removable connector or behind an external hub)."""
        if n in ext:
            return ext[n]
        d = todos.get(n)
        if d is None or d["raiz"]:
            ext[n] = False
            return False
        p = padre_de(n)
        if d["oculto"]:
            r = False
        elif p in todos and not todos[p]["raiz"] and es_externo(p):
            r = True                       # hangs from something external (a hub)
        else:
            r = d["removable"] != "fixed"  # PC connector: "removable" or "unknown"
        ext[n] = r
        return r

    grupos, de_conector = conectores()
    visibles = {}
    for n, d in todos.items():
        if es_externo(n):
            p = padre_de(n)
            while p is not None and not (p in todos and ext.get(p)):
                p = padre_de(p)
            v = {k: v for k, v in d.items() if k not in ("serie_completa", "byid_crudo", "clave", "lugar")}
            v["padre"] = p or "pc"
            v["conector"] = n if (p is None) else ""
            if p is None:
                c = de_conector.get(puerto_de(n))
                if c:
                    v["padre"] = "con:" + c
            visibles[n] = v
    # Hub power: what the owner notes wins; the hub's "self-powered" bit is only what the hub
    # declares, and many cheap hubs declare it without having a power supply.
    alim = cargar_banco().get("alimentacion", {})
    for n, v in visibles.items():
        v["alimentacion"] = alim.get(n, "") if v["tipo"] == "hub" else ""

    def debajo(n):
        """Visible devices plugged directly under n."""
        return [h for h in visibles.values() if h["padre"] == n]

    def consumo_total(n):
        """Total declared power of what hangs from a hub (goes through hubs without external power)."""
        return sum(mA(h["consumo"]) + (consumo_total(h["ruta"]) if h["tipo"] == "hub" and h["alimentacion"] != "externa" else 0)
                   for h in debajo(n))

    for n, v in visibles.items():
        v["aviso"] = ""
        v["consumo_debajo"] = 0
        if v["tipo"] == "hub":
            v["consumo_debajo"] = consumo_total(n)
            if v["alimentacion"] != "externa" and v["consumo_debajo"] > 500:
                v["aviso"] = "lo conectado pide %d mA y un puerto USB 2.0 da 500 mA" % v["consumo_debajo"]
    # the PC connectors, empty ones included
    datos = cargar_banco().get("conectores", {}).get(maquina(), {})
    orden = datos.get("_orden", []) if isinstance(datos.get("_orden"), list) else []
    for c, g in grupos.items():
        usuario = datos.get(c, {})
        forma = usuario.get("forma") or ("C" if g["typec"] else "")
        ocupado = any(v["padre"] == "con:" + c for v in visibles.values())
        if not ocupado and not g["tipo_conexion"].startswith("hotplug") and "unknown" not in g["tipo_conexion"]:
            continue
        visibles["con:" + c] = {
            "ruta": "con:" + c, "padre": "pc", "tipo": "conector", "familia": "conector",
            "nombre": usuario.get("nombre", ""), "forma": forma, "forma_auto": g["typec"],
            "usb3": g["usb3"], "velocidad_max": g["velocidad_max"], "typec_modo": g["typec_modo"],
            "puertos": g["puertos"], "tipo_conexion": g["tipo_conexion"], "ocupado": ocupado,
            "orden": orden.index(c) if c in orden else 100 + len(visibles),
            "ttys": [], "uso": [], "aviso": "", "unidad": "", "nota": "", "vidpid": "", "producto": "", "chip": "",
        }
    return visibles


def guardar_conector(clave, forma=None, nombre=None):
    """Notes the shape (A, C, …) and the name of a connector of this PC."""
    if not re.match(r"^usb\d+-port\d+$", clave):
        raise ValueError("conector inválido")
    if forma is not None and forma not in ("A", "C", "micro-B", ""):
        raise ValueError("forma inválida")
    if nombre is not None:
        nombre = nombre.strip()[:40]
    banco = cargar_banco()
    c = banco.setdefault("conectores", {}).setdefault(maquina(), {}).setdefault(clave, {})
    if forma is not None:
        c["forma"] = forma
    if nombre is not None:
        c["nombre"] = nombre
    tmp = os.path.join(AQUI, BANCO + ".tmp")
    with open(tmp, "w") as f:
        json.dump(banco, f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(AQUI, BANCO))


def guardar_nombre(ruta_usb, nombre):
    """Name the owner gives a device. Empty = back to the system name.
    Stored by serial number; devices without a useful serial store it per model and location."""
    if not re.match(r"^\d+-[\d.]+$", ruta_usb):
        raise ValueError("ruta inválida")
    d = escanear().get(ruta_usb)
    if d is None:
        raise ValueError("no está conectado")
    nombre = (nombre or "").strip()[:40]
    banco = cargar_banco()
    nombres = banco.setdefault("nombres", {})
    if d["por_serie"]:
        clave = d["clave"]
    else:
        # no useful serial: the name stays with this location; old keys valid for any location are
        # removed, so an identical board does not show up with this name
        clave = d["lugar"]
        nombres.pop(d["clave"], None)
        if d["serie_completa"]:
            nombres.pop("serie:" + d["serie_completa"], None)
    if nombre:
        nombres[clave] = nombre
        usados = banco.setdefault("nombres_usados", [])
        if nombre not in usados:
            usados.append(nombre)
            del usados[:-300]
    else:
        nombres.pop(clave, None)
    tmp = os.path.join(AQUI, BANCO + ".tmp")
    with open(tmp, "w") as f:
        json.dump(banco, f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(AQUI, BANCO))


def nombres_usados():
    """Every name the owner has already typed (to suggest while typing), without duplicates."""
    banco = cargar_banco()
    vistos = []
    for n in list(banco.get("nombres_usados", [])) + list(banco.get("nombres", {}).values()):
        if isinstance(n, str) and n and n not in vistos:
            vistos.append(n)
    return sorted(vistos, key=str.lower)


def guardar_orden(lista):
    """Order in which this PC's connectors are shown (top to bottom)."""
    if not isinstance(lista, list) or not all(isinstance(x, str) and re.match(r"^usb\d+-port\d+$", x) for x in lista):
        raise ValueError("orden inválido")
    banco = cargar_banco()
    banco.setdefault("conectores", {}).setdefault(maquina(), {})["_orden"] = lista[:32]
    tmp = os.path.join(AQUI, BANCO + ".tmp")
    with open(tmp, "w") as f:
        json.dump(banco, f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(AQUI, BANCO))


class Vigia:
    """Keeps the last state and computes the changes (plugged, unplugged, changed)."""

    def __init__(self):
        """Starts with no devices, no recently unplugged devices and an empty history."""
        self.actual = {}
        self.recientes = {}   # own id ("rec:path@ms") -> (device, unplug time)
        self.pendientes = {}  # path -> (plug time, seconds): new devices waiting for the system to finish
        self.historial = []   # (time, kind, text)

    def paso(self):
        """Reads the USB tree once, compares with the previous read and returns the events (alta=plugged, baja=unplugged, cambio=changed, olvido=forgotten, historial=history line)."""
        nuevo = externos(escanear())
        ahora = time.time()
        hora = time.strftime("%H:%M:%S")
        eventos = []
        # another device in the same place between two reads = old one unplugged + new one plugged
        cambiados = {n for n in nuevo.keys() & self.actual.keys() if nuevo[n].get("huella") != self.actual[n].get("huella")}
        for n in (self.actual.keys() - nuevo.keys()) | cambiados:
            if self.actual[n]["tipo"] == "conector":
                continue
            if n in self.pendientes:        # unplugged before the system finished setting it up
                hp, _ = self.pendientes.pop(n)
                self.historial.append((hp, "alta", texto_corto(self.actual[n])))
            self.recientes["rec:%s@%d" % (n, int(ahora * 1000))] = (self.actual[n], ahora)
            h = (hora, "baja", texto_corto(self.actual[n]))
            self.historial.append(h)
            eventos.append(("baja", self.actual[n], h))
        for n in (nuevo.keys() - self.actual.keys()) | cambiados:
            if nuevo[n]["tipo"] == "conector":
                continue
            # if the same device comes back (on any connector), it is no longer greyed out
            for rid, (d, _) in list(self.recientes.items()):
                if d.get("huella") == nuevo[n].get("huella"):
                    del self.recientes[rid]
            if self.actual or self.historial:
                self.pendientes[n] = (hora, ahora)
                eventos.append(("alta", nuevo[n], None))
        for n, (hp, t) in list(self.pendientes.items()):
            if n in nuevo and ahora - t >= ESPERA_S:
                del self.pendientes[n]
                h = (hp, "alta", texto_corto(nuevo[n]))
                self.historial.append(h)
                eventos.append(("historial", nuevo[n], h))   # so the page receives the new line
        for n in (nuevo.keys() & self.actual.keys()) - cambiados:
            if nuevo[n] != self.actual[n]:
                eventos.append(("cambio", nuevo[n], None))
        for n, (d, t) in list(self.recientes.items()):
            if ahora - t > RECIENTE_S:
                del self.recientes[n]
                eventos.append(("olvido", d, None))
        if not self.historial:
            self.historial.append((hora, "inicio", "%d dispositivos externos" % sum(1 for d in nuevo.values() if d["tipo"] != "conector")))
        del self.historial[:-200]
        self.actual = nuevo
        return eventos

    def foto(self):
        # Each unplugged device has its own id: if another device takes the same connector, both are
        # shown (the new one and the grey one). A child of an unplugged hub hangs from the grey hub.
        """State to display: connected devices, recently unplugged ones (grey), history and used names."""
        gris_de = {d["ruta"]: rid for rid, (d, t) in sorted(self.recientes.items(), key=lambda kv: kv[1][1])}
        rec = []
        for rid, (d, t) in self.recientes.items():
            x = dict(d)
            x["ruta_usb"], x["ruta"] = d["ruta"], rid
            if d["padre"] not in self.actual and d["padre"] in gris_de:
                x["padre"] = gris_de[d["padre"]]
            x["desde"] = time.strftime("%H:%M:%S", time.localtime(t))
            rec.append(x)
        return {"dispositivos": list(self.actual.values()), "recientes": rec, "historial": self.historial[-60:],
                "nombres_usados": nombres_usados()}


def texto_corto(d):
    """History line: name, serial port (if any) and USB path."""
    if d.get("tipo") == "conector":
        return "conector %s" % d["ruta"][4:]
    nombre = d["nombre"] or d.get("nombre_sistema") or d["producto"] or d["chip"] or d["vidpid"]
    extra = (" " + "/".join(d["ttys"])) if d["ttys"] else ""
    return "%s%s  (%s)" % (nombre, extra, d["ruta"])
