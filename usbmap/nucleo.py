"""
nucleo.py -- reads the USB tree and builds the view "from the PC outwards" shared by the web page
(web.py) and the terminal view (consola.py).

Linux: reads /sys/bus/usb/devices, /dev/serial/by-id and /proc.
Windows: asks Windows directly through windows.py (cfgmgr32, standard library only).
It never opens a serial port.
"""
import hashlib
import json
import locale
import os
import re
import shutil
import socket
import sys
import threading
import time

ES_WINDOWS = os.name == "nt"
ES_LINUX = sys.platform.startswith("linux")   # tests set it to read a fake /sys tree on any system
if ES_WINDOWS:
    import windows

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
    if d.get("es_red") or any(i["driver"] in REDES for i in d["interfaces"]):
        return "red"
    for i in d["interfaces"]:
        if i["clase"] == "03":
            # mouse receivers often report a keyboard interface first: the product name decides
            if "mouse" in (d.get("producto") or "").lower():
                return "mouse"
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


def sistema():
    """"" if this system is supported; otherwise a message explaining why nothing can be shown."""
    if ES_WINDOWS:
        return ""
    if ES_LINUX:
        return "" if os.path.isdir(ruta("sys/bus/usb/devices")) else \
            "Este Linux no publica /sys/bus/usb/devices (¿WSL o un contenedor?): no se pueden leer los USB."
    return "Este sistema (%s) todavía no está soportado: funciona en Linux y en Windows." % sys.platform


def escanear():
    """Returns {path: device} for every USB device (internal ones included)."""
    alias = cargar_json("alias.json", "dispositivos")
    ocultar = cargar_json("alias.json", "ocultar")
    propios = seccion(cargar_banco(), "nombres")
    global omitidos
    crudos, fallas = {}, {}
    if ES_WINDOWS:
        for n, d in windows.leer().items():
            if not d.pop("listo") and not d["raiz"]:
                continue    # still being set up by Windows: it will show on the next pass, complete
            d["byid"] = []
            crudos[n] = d
    elif ES_LINUX:
        crudos, fallas = leer_linux()
    # The same serial on two devices plugged in at once (cloned chips, e.g. FTDI clones share serial and
    # VID:PID): it cannot tell them apart, so those devices are recognized by location, like devices without one.
    vistas = {}
    for d in crudos.values():
        if not d["raiz"] and serie_util(d["serie_completa"]):
            vistas[d["serie_completa"]] = vistas.get(d["serie_completa"], 0) + 1
    repetidas = {x for x, k in vistas.items() if k > 1}
    todos = {}
    for n, d in crudos.items():
        try:
            todos[n] = completar(d, alias, ocultar, propios, repetidas)
        except Exception as e:      # noqa: BLE001 -- one odd device must not hide the whole tree
            fallas[n] = "%s: %s" % (type(e).__name__, e)
    maximas(todos)
    omitidos = fallas
    return todos


def leer_linux():
    """Raw data of every USB device on Linux, from /sys: ({path: device}, {path: error}).
    A device whose files cannot be understood is left out and reported, the rest is read."""
    todos, fallas = {}, {}
    base = ruta("sys/bus/usb/devices")
    byid = mapa_byid()
    uso = quien_lo_usa()
    try:
        nombres = os.listdir(base)
    except OSError:
        return todos, fallas
    for n in nombres:
        if ":" in n or not re.match(r"^(usb\d+|\d+-[\d.]+)$", n):
            continue
        try:
            d = leer_dispositivo_linux(base, n, byid, uso)
        except Exception as e:      # noqa: BLE001 -- reported on the page; the rest of the tree is read
            fallas[n] = "%s: %s" % (type(e).__name__, e)
            continue
        if d is not None:
            todos[n] = d
    return todos, fallas


def leer_dispositivo_linux(base, n, byid, uso):
    """One device from /sys/bus/usb/devices/n, or None if Linux is still setting it up."""
    dd = os.path.realpath(os.path.join(base, n))
    vid, pid = leer(os.path.join(dd, "idVendor")), leer(os.path.join(dd, "idProduct"))
    if not vid and not n.startswith("usb"):
        return None    # still being set up by Linux: it will show on the next pass, complete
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
        "velocidad_mas": False,
        "bcd": bcd_de(leer(os.path.join(dd, "version"))),
        "consumo": leer(os.path.join(dd, "bMaxPower")),
        "removable": leer(os.path.join(dd, "removable")) or "unknown",
        "autoalimentado": bool(int(leer(os.path.join(dd, "bmAttributes")) or "0", 16) & 0x40),
        "interfaces": interfaces(dd, n),
    }
    d["capaz"], d["capaz_mas"] = capaz_linux(dd, d["bcd"], d["velocidad"])
    d["puerto_hs"] = None    # Linux: comes from the speed of the parent (see maximas)
    d["ttys"] = sorted({t for i in d["interfaces"] for t in i["ttys"]})
    d["drivers"] = sorted({i["driver"] for i in d["interfaces"] if i["driver"]})
    d["byid_crudo"] = [byid[t] for t in d["ttys"] if t in byid]
    d["byid"] = [enmascarar(b, serie) for b in d["byid_crudo"]]
    d["uso"] = [{"tty": t, "pid": p, "comando": c} for t in d["ttys"] for p, c in uso.get(t, [])]
    return d


def bcd_de(texto):
    """bcdUSB from Linux's "version" file (" 2.00", " 3.20") as a number: 0x0200, 0x0320; None if missing."""
    m = re.match(r"^\s*(\d+)\.(\d)(\d)", texto or "")
    return (int(m.group(1)) << 8) | (int(m.group(2)) << 4) | int(m.group(3)) if m else None


def capaz_bos(bos):
    """USB 3 capability from a BOS descriptor (bytes), as (capaz, capaz_mas) like windows.Hub.velocidad gives:
    "no" when the BOS has no SuperSpeed capability, "5000" (SuperSpeed USB Device Capability, type 3,
    wSpeedsSupported bit 3), or the top lane speed of the SuperSpeedPlus capability (type 0x0A).
    The BOS tells the lane speed but not how many lanes the device can use (Linux takes that from
    the port status), so 10 Gb/s per lane is "10 Gb/s or more" (Gen 2x2 is 20 Gb/s)."""
    if len(bos) < 5 or bos[1] != 0x0F:
        return "", False
    total = min(int.from_bytes(bos[2:4], "little"), len(bos))
    i, ss, ssp = bos[0], False, 0
    while i + 3 <= total:
        largo, tipo, cap = bos[i], bos[i + 1], bos[i + 2]
        if largo < 3:
            break
        c = bos[i:i + largo]
        if tipo == 0x10 and cap == 0x03 and len(c) >= 6:
            ss = ss or bool(int.from_bytes(c[4:6], "little") & 0x8)
        elif tipo == 0x10 and cap == 0x0A and len(c) >= 12:
            ssac = int.from_bytes(c[4:8], "little") & 0x1F
            for k in range(ssac + 1):
                a = c[12 + 4 * k:16 + 4 * k]
                if len(a) < 4:
                    break
                attr = int.from_bytes(a, "little")
                lse, lp, lsm = (attr >> 4) & 0x3, (attr >> 14) & 0x3, attr >> 16
                mbps = lsm * (10 ** (3 * lse)) / 1e6       # LSE: 0 b/s, 1 Kb/s, 2 Mb/s, 3 Gb/s
                if lp == 1:                                # link protocol 1 = SuperSpeedPlus
                    ssp = max(ssp, mbps)
        i += largo
    if ssp >= 10000:
        return "10000", True
    if ssp or ss:
        return "5000", False
    return "no", False


def capaz_linux(dd, bcd, velocidad):
    """USB 3 capability of a Linux device. Kernels from 2024 on publish "bos_descriptors": the copy of the BOS
    descriptor the kernel already read when the device was plugged in (reading it sends nothing to the
    device). The kernel does not ask for the BOS when bcdUSB is below 2.01, and a USB 3 device reports
    bcdUSB 2.10 or more, so below 2.10 it is not USB 3."""
    if bcd is not None and bcd < 0x0210:
        return "no", False
    try:
        with open(os.path.join(dd, "bos_descriptors"), "rb") as f:
            capaz, mas = capaz_bos(f.read())
    except OSError:
        capaz, mas = "", False
    if not capaz:
        # older kernel: working at USB 3 speed proves at least that speed
        v = _num(velocidad)
        return (velocidad, True) if v >= 5000 else ("", False)
    return capaz, mas


def _num(s):
    """Speed text ("480", "5000", "1.5") as a number; 0 if empty."""
    try:
        return float(s)
    except (TypeError, ValueError):
        return 0.0


def maximas(todos):
    """Top speed of each device (its generation), kept apart from the speed it works at now:
    velocidad_maxima ("" = unknown), velocidad_maxima_mas (it may reach more), lento (works slower than it can).
    USB 3 devices: what Windows (V2 flags) or Linux (BOS) tells. Other devices: a low-speed device (1,5 Mb/s)
    is always low speed; bcdUSB below 2.00 is USB 1.x (12 Mb/s at most); a USB 2.0 device that runs at
    12 Mb/s on a port that does 480 is a full-speed device, because the high-speed handshake is
    mandatory (USB 2.0 spec, 7.1.7.5). Anything else is unknown: never the speed it works at now."""
    for n, d in todos.items():
        d["velocidad_maxima"], d["velocidad_maxima_mas"], d["lento"] = "", False, False
        if d["raiz"]:
            continue
        act, capaz, bcd = _num(d.get("velocidad")), d.get("capaz", ""), d.get("bcd")
        if capaz and capaz != "no":
            d["velocidad_maxima"], d["velocidad_maxima_mas"] = capaz, d.get("capaz_mas", False)
            if act > _num(capaz):
                d["velocidad_maxima"], d["velocidad_maxima_mas"] = d["velocidad"], d.get("velocidad_mas", False)
        elif capaz == "no" or (bcd is not None and bcd < 0x0210):
            hs = d.get("puerto_hs")
            if hs is None:
                p = todos.get(padre_de(n) or "")
                hs = (_num(p.get("velocidad")) >= 480) if p and p.get("velocidad") else None
            if act == 1.5 or act == 480:
                d["velocidad_maxima"] = d["velocidad"]
            elif act == 12 and ((bcd is not None and bcd < 0x0200) or hs):
                d["velocidad_maxima"] = "12"
        elif act >= 5000:
            d["velocidad_maxima"], d["velocidad_maxima_mas"] = d["velocidad"], True
        m = _num(d["velocidad_maxima"])
        d["lento"] = bool(m and act and act < m)


def serie_util(serie):
    """The serial if it can tell units apart, "" otherwise. Some chips report the same placeholder serial on
    every unit (Holtek: "0000", CP2102 on cheap boards: "0001"); real serials are longer (RP2040, Mega 16U2,
    FTDI: 8 characters or more)."""
    return serie if len(serie) >= 6 and not re.fullmatch(r"(.)\1*", serie) else ""


def completar(d, alias, ocultar, propios, repetidas=frozenset()):
    """Fields computed the same way on every system: type, chip, identity, names, family.
    "repetidas": serials seen on more than one device right now (those are recognized by location)."""
    n, serie = d["ruta"], d["serie_completa"]
    d["serie"] = ("…" + serie[-4:]) if len(serie) > 4 else serie
    d["tipo"] = "raiz" if d["raiz"] else tipo_de(d)
    d["chip"] = CHIPS.get(d["vidpid"], "")
    if d["vidpid"] == "2e8a:0003" and not d["ttys"] and any(i["clase"] == "08" for i in d["interfaces"]):
        d["chip"] = "RP2040 en modo carga (BOOTSEL)"
    # How the device is recognized, to remember the name the owner gives it:
    # by serial number if it has a useful one (works on any connector); otherwise by model and location.
    # A placeholder serial (see serie_util) or one shared right now by two devices counts as "no serial".
    d["serie_repetida"] = bool(serie_util(serie)) and serie in repetidas
    unica = "" if d["serie_repetida"] else serie_util(serie)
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
    return d


omitidos = {}   # last read: {path: error} of devices that could not be read (shown on the page)

BANCO = "banco.local.json"   # bench data noted by the owner (kept out of git)
# Expected shape of each section; a section with another shape makes the file "damaged"
SECCIONES = {"nombres": dict, "alimentacion": dict, "conectores": dict, "nombres_usados": list}
_hilos = threading.Lock()    # one save at a time inside this program (the web page serves requests in parallel)


class NoGuardado(ValueError):
    """A save that was refused for a reason the owner should see; "codigo" lets the page translate it."""
    codigo = "invalido"


class NoConectado(NoGuardado):
    """The device to name is no longer plugged in."""
    codigo = "no_conectado"


class OtroDispositivo(NoGuardado):
    """While the owner was typing the name, the device on that port was replaced by another one."""
    codigo = "otro_dispositivo"


class BancoDanado(NoGuardado):
    """banco.local.json exists but cannot be read safely: saving is refused so nothing is lost."""
    codigo = "banco_danado"

    def __str__(self):
        """Message for the console and the page: what is wrong and what to do."""
        return ("%s está dañado (%s): no se guarda para no perder datos. Arreglalo a mano o reemplazalo "
                "por la copia anterior, %s.bak (ver README)" % (BANCO, self.args[0] if self.args else "?", BANCO))


def _banco_ruta(extra=""):
    """Path of banco.local.json (or of its .bak / .lock / .tmp companions)."""
    return os.path.join(AQUI, BANCO + extra)


def _leer_json_banco():
    """Content of banco.local.json as read from disk: {} if it does not exist; raises BancoDanado if it is
    not a JSON object. Written in UTF-8; files written by older versions on Windows used the system code
    page, so that is accepted too (saved as UTF-8 next time)."""
    try:
        with open(_banco_ruta(), "rb") as f:
            crudo = f.read()
    except FileNotFoundError:
        return {}
    try:
        texto = crudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            texto = crudo.decode(locale.getpreferredencoding(False))
        except (UnicodeDecodeError, LookupError):
            raise BancoDanado("no es texto legible")
    try:
        d = json.loads(texto)
    except ValueError:
        raise BancoDanado("no es JSON válido, ¿quedó cortado?")
    if not isinstance(d, dict):
        raise BancoDanado("no es un objeto JSON")
    return d


def leer_banco():
    """Reads banco.local.json strictly, to save: {} if it does not exist; raises BancoDanado if it is
    broken (cut JSON, not an object, or a known section with the wrong shape)."""
    d = _leer_json_banco()
    for clave, tipo in SECCIONES.items():
        if clave in d and not isinstance(d[clave], tipo):
            raise BancoDanado('"%s" no tiene la forma esperada' % clave)
    con = d.get("conectores", {})
    if not all(isinstance(m, dict) and all(isinstance(c, (dict, list)) for c in m.values()) for m in con.values()):
        raise BancoDanado('"conectores" no tiene la forma esperada')
    return d


def cargar_banco():
    """banco.local.json for showing: never fails, so the map keeps working. A section with the wrong shape
    is skipped by seccion() and the rest is still shown; a file that is not JSON counts as empty.
    Saving a damaged file is refused (see leer_banco)."""
    try:
        return _leer_json_banco()
    except (OSError, ValueError):
        return {}


def seccion(banco, clave):
    """A section of the bank with the right shape ({} or [] if missing)."""
    v = banco.get(clave)
    return v if isinstance(v, SECCIONES.get(clave, dict)) else SECCIONES.get(clave, dict)()


class _Candado:
    """Lock shared with other programs using the same bank (web.py and consola.py open at once):
    a .lock file locked with the standard library (msvcrt on Windows, fcntl on Linux). It goes by the real
    system (os.name), not by ES_WINDOWS, which the tests change to read a fake Linux tree."""

    def __enter__(self):
        """Waits until no other program is saving (Windows gives up after about 10 s with OSError)."""
        self.f = open(_banco_ruta(".lock"), "a+b")
        try:
            if os.name == "nt":
                import msvcrt
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(self.f.fileno(), fcntl.LOCK_EX)
        except BaseException:
            self.f.close()
            raise
        return self

    def __exit__(self, *a):
        """Releases the lock."""
        try:
            if os.name == "nt":
                import msvcrt
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.f.fileno(), fcntl.LOCK_UN)
        finally:
            self.f.close()


def modificar_banco(cambio):
    """The only way to save the bank: under the lock, reads it (refusing a damaged one), applies "cambio"
    (a function that edits the dict), keeps a copy of the previous version in .bak and replaces the file
    through a temporary file of its own, so a cut save never leaves half a file."""
    with _hilos, _Candado():
        banco = leer_banco()
        cambio(banco)
        destino = _banco_ruta()
        tmp = _banco_ruta(".%d.%d.tmp" % (os.getpid(), threading.get_ident()))
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(banco, f, ensure_ascii=False, indent=1)
                f.flush()
                os.fsync(f.fileno())
            if os.path.exists(destino):
                shutil.copyfile(destino, _banco_ruta(".bak"))
            for intento in range(20):
                try:
                    os.replace(tmp, destino)
                    break
                except PermissionError:
                    # Windows: another program may be reading the file right now; it is released in a moment
                    if intento == 19:
                        raise
                    time.sleep(0.05)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)


def guardar_alimentacion(ruta_usb, valor):
    """Notes where a hub takes its power from: "pc", "externa" (external) or "" (unknown)."""
    if not re.match(r"^\d+-[\d.]+$", ruta_usb) or valor not in ("pc", "externa", ""):
        raise ValueError("dato inválido")

    def cambio(banco):
        """Notes or clears the hub's power."""
        alim = banco.setdefault("alimentacion", {})
        if valor:
            alim[ruta_usb] = valor
        else:
            alim.pop(ruta_usb, None)
    modificar_banco(cambio)


def mA(texto):
    """Extracts the number from a power text like "100mA" (0 if there is none)."""
    m = re.search(r"\d+", texto or "")
    return int(m.group(0)) if m else 0


def maquina():
    """Name of this computer, the same idea on both systems: shown in the title ("Mapa USB <PC>") and used to
    store connector names per machine. Windows: COMPUTERNAME. Linux: the host name the kernel holds
    (/proc/sys/kernel/hostname, the same "hostname" prints)."""
    if ES_WINDOWS:
        return os.environ.get("COMPUTERNAME", "") or "esta PC"
    return leer(ruta("proc/sys/kernel/hostname")) or socket.gethostname() or "esta PC"


def maquina_vieja():
    """Key older versions used on Linux for this PC's connectors (maker and model, from DMI); "" on Windows,
    whose key did not change. Connectors noted under it are still shown, and move to the new key on the next save."""
    if ES_WINDOWS:
        return ""
    m = "%s %s" % (leer(ruta("sys/class/dmi/id/sys_vendor")), leer(ruta("sys/class/dmi/id/product_version")) or leer(ruta("sys/class/dmi/id/product_name")))
    return m.strip() or "esta PC"


def conectores_guardados(banco):
    """This PC's section of "conectores" in the bank (for showing): under its name, or else under the old Linux key."""
    con = seccion(banco, "conectores")
    datos = con.get(maquina())
    if datos is None and maquina_vieja():
        datos = con.get(maquina_vieja())
    return datos if isinstance(datos, dict) else {}


def _conectores_para_guardar(banco):
    """This PC's section of "conectores", to edit: what was under the old Linux key moves to the PC's name."""
    con = banco.setdefault("conectores", {})
    pc, vieja = maquina(), maquina_vieja()
    if pc not in con and vieja and vieja != pc and isinstance(con.get(vieja), dict):
        con[pc] = con.pop(vieja)
    datos = con.setdefault(pc, {})
    if not isinstance(datos, dict):
        raise BancoDanado('los conectores de "%s" no tienen la forma esperada' % pc)
    return datos


def conectores(todos=None):
    """Physical connectors of the PC. Pairs each USB 2.0 port with its SuperSpeed peer.
    Returns {key: {...}} and {port: key} (e.g. "usb2-port2" -> "usb1-port2")."""
    if ES_WINDOWS:
        return windows.conectores(todos or {})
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


def es_superspeed(d):
    """True for the USB 3 controller of a hub (SuperSpeed: 5000 Mb/s or more, or hub protocol 3)."""
    if d.get("superspeed"):
        return True
    m = re.search(r"\d+", d.get("velocidad") or "")
    return (m is not None and int(m.group(0)) >= 5000) or any(i.get("protocolo") == "03" for i in d["interfaces"])


def gemelos(todos):
    """A USB 3 hub has two controllers inside, a USB 3 one and a USB 2 one, both wired to every port,
    and each seen on its own bus. Returns {path of the USB 3 controller: path of the USB 2 controller},
    so both are shown as one hub. Linux: the hub ports of one controller point to the other's ("peer").
    Windows: both share the same ContainerId."""
    hubs = {n: d for n, d in todos.items() if d["tipo"] == "hub" and not d["raiz"]}
    pares = {}
    if ES_WINDOWS:
        por_cont = {}
        for n, d in hubs.items():
            if d.get("contenedor"):
                por_cont.setdefault(d["contenedor"], []).append(n)
        grupos = [g for g in por_cont.values() if len(g) == 2]
    else:
        base = ruta("sys/bus/usb/devices")
        grupos = []
        for n in hubs:
            try:
                puertos = [x for x in os.listdir(os.path.join(base, n, n + ":1.0")) if x.startswith(n + "-port")]
            except OSError:
                continue
            for x in puertos:
                p = os.path.join(base, n, n + ":1.0", x, "peer")
                if os.path.exists(p):
                    otro = os.path.basename(os.path.realpath(p)).rsplit("-port", 1)[0]
                    if otro in hubs and otro != n:
                        grupos.append([n, otro])
                    break
    for a, b in grupos:
        ss_a, ss_b = es_superspeed(hubs[a]), es_superspeed(hubs[b])
        if ss_a != ss_b:
            pares[a if ss_a else b] = b if ss_a else a
    return pares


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

    grupos, de_conector = conectores(todos)
    visibles = {}
    for n, d in todos.items():
        if es_externo(n):
            p = padre_de(n)
            while p is not None and not (p in todos and ext.get(p)):
                p = padre_de(p)
            v = {k: v for k, v in d.items() if k not in ("serie_completa", "byid_crudo", "clave", "lugar", "instancia")}
            v["padre"] = p or "pc"
            v["conector"] = n if (p is None) else ""
            if p is None:
                c = de_conector.get(puerto_de(n))
                if c:
                    v["padre"] = "con:" + c
            visibles[n] = v
    # One USB 3 hub = one card: the USB 2 controller's path stays (it is there on any port, so its name
    # is kept), the USB 3 controller is hidden and what works through it hangs from the same card.
    for ss, hs in gemelos(todos).items():
        if ss in visibles and hs in visibles:
            ctrl3 = visibles.pop(ss)
            visibles[hs]["usb3"] = True
            visibles[hs]["gemelo"] = ss
            visibles[hs]["nombre_sistema"] = ctrl3.get("nombre_sistema") or visibles[hs].get("nombre_sistema")
            # the card shows the speeds of the hub's USB 3 controller (top and now); the USB 2
            # controller's go to the detail. The USB 2 controller tops at 480 Mb/s: Windows may flag it
            # "SuperSpeed capable" because it is in the same box as the USB 3 one.
            h2 = visibles[hs]
            h2["velocidad_usb2"] = h2.get("velocidad", "")
            h2["velocidad_usb2_maxima"] = "480" if _num(h2.get("velocidad_maxima")) >= 480 else h2.get("velocidad_maxima", "")
            for k in ("velocidad", "velocidad_mas", "velocidad_maxima", "velocidad_maxima_mas", "lento"):
                if ctrl3.get("velocidad"):
                    h2[k] = ctrl3.get(k)
            for x in visibles.values():
                if x["padre"] == ss:
                    x["padre"] = hs
    # Hub power: what the owner notes wins; the hub's "self-powered" bit is only what the hub
    # declares, and many cheap hubs declare it without having a power supply.
    alim = seccion(cargar_banco(), "alimentacion")
    for n, v in visibles.items():
        v["alimentacion"] = alim.get(n, "") if v["tipo"] == "hub" else ""

    def debajo(n):
        """Visible devices plugged directly under n."""
        return [h for h in visibles.values() if h["padre"] == n]

    def consumo_total(n):
        """Total declared power of what hangs from a hub (goes through hubs without external power)."""
        return sum(mA(h["consumo"]) + (consumo_total(h["ruta"]) if h["tipo"] == "hub" and h["alimentacion"] != "externa" else 0)
                   for h in debajo(n))

    # What a PC port gives: 500 mA at USB 2.0, 900 mA at USB 3 speed (USB 2.0 and USB 3.2 specs). The hub's
    # own speed tells which: on a joined USB 3 hub it is its USB 3 controller's.
    for n, v in visibles.items():
        v["aviso"] = ""
        v["consumo_debajo"] = 0
        v["limite_puerto"] = 0
        if v["tipo"] == "hub":
            v["consumo_debajo"] = consumo_total(n)
            v["limite_puerto"] = 900 if _num(v.get("velocidad")) >= 5000 else 500
            if v["alimentacion"] != "externa" and v["consumo_debajo"] > v["limite_puerto"]:
                v["aviso"] = "lo conectado pide %d mA y un puerto %s da %d mA" % (
                    v["consumo_debajo"], "USB 3" if v["limite_puerto"] > 500 else "USB 2.0", v["limite_puerto"])
    # the PC connectors, empty ones included
    datos = conectores_guardados(cargar_banco())
    orden = datos.get("_orden", []) if isinstance(datos.get("_orden"), list) else []
    for c, g in grupos.items():
        usuario = datos.get(c) if isinstance(datos.get(c), dict) else {}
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
    def cambio(banco):
        """Notes the connector's shape and/or name."""
        c = _conectores_para_guardar(banco).setdefault(clave, {})
        if not isinstance(c, dict):
            raise BancoDanado('el conector "%s" no tiene la forma esperada' % clave)
        if forma is not None:
            c["forma"] = forma
        if nombre is not None:
            c["nombre"] = nombre
    modificar_banco(cambio)


def guardar_nombre(ruta_usb, nombre, huella=None):
    """Name the owner gives a device. Empty = back to the system name.
    Stored by serial number; devices without a useful serial store it per model and location.
    "huella" is the fingerprint of the device the owner was editing: if another device is on that port
    now, nothing is saved (the name would go to the wrong board)."""
    if not re.match(r"^\d+-[\d.]+$", ruta_usb):
        raise ValueError("ruta inválida")
    d = escanear().get(ruta_usb)
    if d is None:
        raise NoConectado("%s ya no está conectado: no se guardó" % ruta_usb)
    if huella and d["huella"] != huella:
        raise OtroDispositivo("en %s ahora hay otro dispositivo: no se guardó el nombre" % ruta_usb)
    nombre = (nombre or "").strip()[:40]

    def cambio(banco):
        """Stores or clears the name under the device's key."""
        nombres = banco.setdefault("nombres", {})
        if d["por_serie"]:
            clave = d["clave"]
        else:
            # no useful serial: the name stays with this location; old keys valid for any location are
            # removed, so an identical board does not show up with this name
            clave = d["lugar"]
            nombres.pop(d["clave"], None)
            if d["serie_completa"] and not d["serie_repetida"]:     # a shared serial's name belongs to no single board
                nombres.pop("serie:" + d["serie_completa"], None)
        if nombre:
            nombres[clave] = nombre
            usados = banco.setdefault("nombres_usados", [])
            if nombre not in usados:
                usados.append(nombre)
                del usados[:-300]
        else:
            nombres.pop(clave, None)
    modificar_banco(cambio)


def nombres_usados():
    """Every name the owner has already typed (to suggest while typing), without duplicates."""
    banco = cargar_banco()
    vistos = []
    for n in seccion(banco, "nombres_usados") + list(seccion(banco, "nombres").values()):
        if isinstance(n, str) and n and n not in vistos:
            vistos.append(n)
    return sorted(vistos, key=str.lower)


def guardar_orden(lista):
    """Order in which this PC's connectors are shown (top to bottom)."""
    if not isinstance(lista, list) or not all(isinstance(x, str) and re.match(r"^usb\d+-port\d+$", x) for x in lista):
        raise ValueError("orden inválido")
    def cambio(banco):
        """Stores the order of this PC's connectors."""
        _conectores_para_guardar(banco)["_orden"] = lista[:32]
    modificar_banco(cambio)


class Vigia:
    """Keeps the last state and computes the changes (plugged, unplugged, changed)."""

    def __init__(self):
        """Starts with no devices, no recently unplugged devices and an empty history."""
        self.actual = {}
        self.recientes = {}   # own id ("rec:path@ms") -> (device, unplug time)
        self.pendientes = {}  # path -> (plug time, seconds): new devices waiting for the system to finish
        self.historial = []   # (time, kind, text)
        self.omitidos = {}    # devices the last read could not understand: {path: error}

    def paso(self):
        """Reads the USB tree once, compares with the previous read and returns the events (alta=plugged, baja=unplugged, cambio=changed, olvido=forgotten, historial=history line)."""
        nuevo = externos(escanear())
        self.omitidos = dict(omitidos)
        ahora = time.time()
        hora = time.strftime("%H:%M:%S")
        eventos = []
        # another device in the same place between two reads = old one unplugged + new one plugged
        cambiados = {n for n in nuevo.keys() & self.actual.keys() if nuevo[n].get("huella") != self.actual[n].get("huella")}
        # the USB 3 controller of a hub that was briefly shown alone and is now joined to its USB 2 one:
        # it was not unplugged, so it leaves no grey card and no history line
        unidos = {v.get("gemelo") for v in nuevo.values() if v.get("gemelo")}
        for n in (self.actual.keys() - nuevo.keys()) | cambiados:
            if self.actual[n]["tipo"] == "conector":
                continue
            if n in unidos and n not in nuevo:
                self.pendientes.pop(n, None)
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
                "nombres_usados": nombres_usados(), "aviso_sistema": sistema(),
                "omitidos": self.omitidos, "maquina": maquina()}


def texto_corto(d):
    """History line: name, serial port (if any) and USB path."""
    if d.get("tipo") == "conector":
        return "conector %s" % d["ruta"][4:]
    nombre = d["nombre"] or d.get("nombre_sistema") or d["producto"] or d["chip"] or d["vidpid"]
    extra = (" " + "/".join(d["ttys"])) if d["ttys"] else ""
    return "%s%s  (%s)" % (nombre, extra, d["ruta"])
