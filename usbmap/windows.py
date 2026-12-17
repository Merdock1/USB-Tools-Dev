"""
windows.py -- reads the USB tree on Windows, for nucleo.py.

Asks Windows directly (cfgmgr32.dll, through ctypes: standard library only, no PowerShell, fast enough
to read twice a second). Returns the same raw data the Linux reader takes from /sys, so the web page and
the console work the same on both systems.

Like on Linux, it only reads: it never opens a serial port.

Paths: Windows describes where each device is with "location paths", for example
    PCIROOT(0)#PCI(1400)#USBROOT(0)#USB(4)#USB(2)
(controller, root hub, port 4 of the PC, port 2 of the hub). They become Linux-style paths, "1-4.2",
numbering the USB controllers 1, 2, 3…; "usb1" is the root hub of controller 1.
"""
import ctypes
import re
from ctypes import wintypes

CR_SUCCESS = 0
CM_GETIDLIST_FILTER_ENUMERATOR = 0x1
CM_GETIDLIST_FILTER_PRESENT = 0x100
# Device registry properties (CM_DRP_*)
DRP_DEVICEDESC, DRP_HARDWAREID, DRP_COMPATIBLEIDS, DRP_SERVICE = 0x1, 0x2, 0x3, 0x5
DRP_CLASS, DRP_MFG, DRP_FRIENDLYNAME, DRP_CAPABILITIES, DRP_LOCATION_PATHS = 0x8, 0xC, 0xD, 0x10, 0x24
DEVCAP_REMOVABLE = 0x4
DN_STARTED = 0x8


class GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16), ("Data3", ctypes.c_uint16),
                ("Data4", ctypes.c_ubyte * 8)]


class DEVPROPKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", ctypes.c_uint32)]


def _guid(texto):
    """"540b947e-8b40-45bc-a8a2-6a0b894cbda2" -> GUID."""
    h = texto.replace("-", "")
    g = GUID(int(h[0:8], 16), int(h[8:12], 16), int(h[12:16], 16))
    for i in range(8):
        g.Data4[i] = int(h[16 + 2 * i:18 + 2 * i], 16)
    return g


# Product name exactly as the device reports it over USB (what Linux calls "product")
BUS_REPORTED_DESC = DEVPROPKEY(_guid("540b947e-8b40-45bc-a8a2-6a0b894cbda2"), 4)
DEVPROP_TYPE_STRING = 0x12
# Physical device a node belongs to. A USB 3 hub shows up twice (its USB 3 controller and its USB 2
# controller, on two root ports of the PC); both share this id, which tells they come from the same connector.
CONTAINER_ID = DEVPROPKEY(_guid("8c7ed206-3f8a-4827-b3ab-ae9e1faefc6c"), 2)
DEVPROP_TYPE_GUID = 0x0D
CONTENEDOR_PC = "00000000-0000-0000-ffff-ffffffffffff"   # id Windows gives to everything built into the PC

# Asking a hub about its ports (what the "USB View" tool of Windows does). Only the hub is opened, never
# the device on the port, and it is never reset. For the declared power the hub reads the device's
# configuration descriptor: the same standard request Windows makes when the device is plugged in.
GUID_HUB = "f18a0e88-c30c-11d0-8815-00a0c906bed8"          # GUID_DEVINTERFACE_USB_HUB
IOCTL_NODE_INFORMATION = 0x220408                          # USB_GET_NODE_INFORMATION: number of ports
IOCTL_CONNECTION_INFORMATION_EX = 0x220448                 # speed of what is on a port
IOCTL_PORT_CONNECTOR_PROPERTIES = 0x220458                 # user connector? Type-C? its USB 3/USB 2 pair
IOCTL_CONNECTION_INFORMATION_EX_V2 = 0x22045C              # USB 3 Gen 1 or faster (SuperSpeedPlus)
IOCTL_GET_DESCRIPTOR_FROM_NODE_CONNECTION = 0x220410       # a descriptor of what is on a port
VELOCIDADES = {0: "1.5", 1: "12", 2: "480", 3: "5000"}     # USB_DEVICE_SPEED -> Mb/s, as Linux writes it

_cm = None
_k32 = None
_vel_cache = {}      # (device instance, path) -> speed data: it does not change while it stays plugged in
_con_cache = {}      # root hub instance -> its connectors (they never change)


def _api():
    """Loads cfgmgr32.dll once and declares the functions used."""
    global _cm
    if _cm is None:
        cm = ctypes.WinDLL("cfgmgr32")
        U = wintypes.ULONG
        cm.CM_Get_Device_ID_List_SizeW.argtypes = [ctypes.POINTER(U), wintypes.LPCWSTR, U]
        cm.CM_Get_Device_ID_ListW.argtypes = [wintypes.LPCWSTR, ctypes.c_wchar_p, U, U]
        cm.CM_Locate_DevNodeW.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.LPCWSTR, U]
        cm.CM_Get_Parent.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, U]
        cm.CM_Get_Child.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, U]
        cm.CM_Get_Sibling.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, U]
        cm.CM_Get_Device_IDW.argtypes = [wintypes.DWORD, ctypes.c_wchar_p, U, U]
        cm.CM_Get_DevNode_Status.argtypes = [ctypes.POINTER(U), ctypes.POINTER(U), wintypes.DWORD, U]
        cm.CM_Get_DevNode_Registry_PropertyW.argtypes = [wintypes.DWORD, U, ctypes.POINTER(U), ctypes.c_void_p,
                                                        ctypes.POINTER(U), U]
        cm.CM_Get_Device_Interface_List_SizeW.argtypes = [ctypes.POINTER(U), ctypes.POINTER(GUID), wintypes.LPCWSTR, U]
        cm.CM_Get_Device_Interface_ListW.argtypes = [ctypes.POINTER(GUID), wintypes.LPCWSTR, ctypes.c_wchar_p, U, U]
        cm.CM_Get_DevNode_PropertyW.argtypes = [wintypes.DWORD, ctypes.POINTER(DEVPROPKEY), ctypes.POINTER(U),
                                                ctypes.c_void_p, ctypes.POINTER(U), U]
        _cm = cm
    return _cm


def _lista_multi(buf):
    """REG_MULTI_SZ / device id list (texts separated by \\0, ending in \\0\\0) -> list of texts."""
    return [x for x in buf.split("\0") if x]


def _kernel():
    """kernel32 functions to open a hub and ask it questions."""
    global _k32
    if _k32 is None:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                  wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        k.CreateFileW.restype = wintypes.HANDLE
        k.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                      ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        k.DeviceIoControl.restype = wintypes.BOOL
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        _k32 = k
    return _k32


def ruta_hub(instancia):
    """Path to open a hub (its "device interface"), or "" if Windows gives none."""
    cm = _api()
    g = _guid(GUID_HUB)
    n = wintypes.ULONG(0)
    if cm.CM_Get_Device_Interface_List_SizeW(ctypes.byref(n), ctypes.byref(g), instancia, 0) != CR_SUCCESS or n.value < 2:
        return ""
    buf = ctypes.create_unicode_buffer(n.value)
    if cm.CM_Get_Device_Interface_ListW(ctypes.byref(g), instancia, buf, n.value, 0) != CR_SUCCESS:
        return ""
    lista = _lista_multi(buf[:n.value])
    return lista[0] if lista else ""


class Hub:
    """An open hub, to ask about its ports. Use with "with"."""

    def __init__(self, instancia):
        self.h = None
        p = ruta_hub(instancia)
        if p:
            h = _kernel().CreateFileW(p, 0x40000000, 0x2, None, 3, 0, None)   # GENERIC_WRITE, FILE_SHARE_WRITE, OPEN_EXISTING
            if h and h != wintypes.HANDLE(-1).value:
                self.h = h

    def __enter__(self):
        return self

    def __exit__(self, *a):
        if self.h:
            _kernel().CloseHandle(self.h)

    def pedir(self, codigo, entrada, largo=512):
        """Sends one question to the hub; returns the answer bytes or None."""
        if not self.h:
            return None
        buf = ctypes.create_string_buffer(entrada, max(largo, len(entrada)))
        n = wintypes.DWORD(0)
        ok = _kernel().DeviceIoControl(self.h, codigo, buf, len(entrada), buf, len(buf), ctypes.byref(n), None)
        return buf.raw[:n.value] if ok else None

    def puertos(self):
        """Number of ports of the hub (0 if unknown)."""
        r = self.pedir(IOCTL_NODE_INFORMATION, bytes(76), 512)
        return r[6] if r and len(r) > 6 else 0

    def velocidad(self, puerto):
        """Speed data of what is plugged into a port, read from the hub (nothing is sent to the device):
        {"velocidad": speed it works at now, "velocidad_mas": True when it may be faster than that,
         "bcd": bcdUSB of its device descriptor, "capaz": "" unknown / "no" not USB 3 / "5000" / "10000",
         "capaz_mas": True when it may reach more than "capaz", "puerto_hs": the port does USB 2.0 (480)}.
        Speeds in Mb/s as Linux writes them ("12", "480", "5000"); "" when unknown."""
        datos = {"velocidad": "", "velocidad_mas": False, "bcd": None, "capaz": "", "capaz_mas": False, "puerto_hs": None,
                 "i_fabricante": 0}
        r = self.pedir(IOCTL_CONNECTION_INFORMATION_EX, puerto.to_bytes(4, "little") + bytes(60), 512)
        if not r or len(r) < 24:
            return datos
        datos["velocidad"] = VELOCIDADES.get(r[23], "")
        datos["bcd"] = int.from_bytes(r[6:8], "little")     # device descriptor: bcdUSB at offset 2
        datos["i_fabricante"] = r[18]                        # device descriptor: iManufacturer at offset 14
        # USB_NODE_CONNECTION_INFORMATION_EX_V2: SupportedUsbProtocols (bytes 8-11) and Flags (bytes 12-15).
        # A USB 3 device is reported by the EX question as "high speed" (480): only these flags tell
        # it runs at USB 3 speed. Flags: 1 = operating at SuperSpeed (5 Gb/s), 2 = SuperSpeed capable,
        # 4 = operating at SuperSpeedPlus (10 Gb/s, or 20 Gb/s for Gen 2x2: not told apart here),
        # 8 = SuperSpeedPlus capable.
        r2 = self.pedir(IOCTL_CONNECTION_INFORMATION_EX_V2,
                        puerto.to_bytes(4, "little") + (16).to_bytes(4, "little") + (7).to_bytes(4, "little") + bytes(4), 16)
        if r2 and len(r2) >= 16:
            protocolos = int.from_bytes(r2[8:12], "little")
            banderas = int.from_bytes(r2[12:16], "little")
            datos["puerto_hs"] = bool(protocolos & 0x2)      # USB_PROTOCOLS: bit 1 = USB 2.0
            if banderas & 0x4:
                datos["velocidad"], datos["velocidad_mas"] = "10000", True
            elif banderas & 0x1:
                datos["velocidad"] = "5000"
            if banderas & 0x8:
                datos["capaz"], datos["capaz_mas"] = "10000", True
            elif banderas & 0x2:
                datos["capaz"] = "5000"
            else:
                datos["capaz"] = "no"
        return datos

    def consumo(self, puerto, velocidad):
        """Power that what is on a port declares (bMaxPower of its configuration descriptor), like Linux's
        sysfs: ("500mA", declares itself self-powered) or ("", False). It is what the device declares,
        not a measure. The hub asks the device for the descriptor, the same standard request Windows
        makes when it is plugged in and that "USB View" makes."""
        # USB_DESCRIPTOR_REQUEST: ConnectionIndex (4) + SetupPacket (8: bmRequest 0x80, bRequest 6 =
        # GET_DESCRIPTOR, wValue = configuration descriptor 2 << 8, wIndex 0, wLength 9) + room for the answer
        pedido = (puerto.to_bytes(4, "little") + bytes([0x80, 6]) + (0x0200).to_bytes(2, "little")
                  + bytes(2) + (9).to_bytes(2, "little") + bytes(9))
        r = self.pedir(IOCTL_GET_DESCRIPTOR_FROM_NODE_CONNECTION, pedido, len(pedido))
        if not r or len(r) < 21 or r[13] != 2:          # bDescriptorType 2 = configuration
            return "", False
        cfg = r[12:21]
        # bMaxPower unit: 8 mA when the device works at USB 3 speed, 2 mA otherwise (USB 3.2 spec,
        # configuration descriptor)
        unidad = 8 if (velocidad.isdigit() and int(velocidad) >= 5000) else 2
        return "%dmA" % (cfg[8] * unidad), bool(cfg[7] & 0x40)

    def _cadena(self, puerto, indice, idioma):
        """String descriptor number "indice" of what is on a port, as raw bytes of the descriptor, or None."""
        # USB_DESCRIPTOR_REQUEST: ConnectionIndex (4) + SetupPacket (8: bmRequest 0x80, bRequest 6 =
        # GET_DESCRIPTOR, wValue = string descriptor 3 << 8 | index, wIndex = language, wLength 255) + room
        pedido = (puerto.to_bytes(4, "little") + bytes([0x80, 6]) + ((3 << 8) | indice).to_bytes(2, "little")
                  + idioma.to_bytes(2, "little") + (255).to_bytes(2, "little") + bytes(255))
        r = self.pedir(IOCTL_GET_DESCRIPTOR_FROM_NODE_CONNECTION, pedido, len(pedido))
        if not r or len(r) < 14 or r[13] != 3:              # bDescriptorType 3 = string
            return None
        return r[12:12 + min(r[12], len(r) - 12)]

    def fabricante(self, puerto, indice):
        """Manufacturer text the device reports (its iManufacturer string), what Linux shows as
        "manufacturer"; "" if it has none. Like Linux, in the first language the device lists (string
        descriptor 0). Standard requests the hub makes, the same ones "USB View" makes."""
        if not indice:
            return ""
        idiomas = self._cadena(puerto, 0, 0)
        if not idiomas or len(idiomas) < 4:
            return ""
        texto = self._cadena(puerto, indice, int.from_bytes(idiomas[2:4], "little"))
        if not texto or len(texto) < 2:
            return ""
        return texto[2:len(texto) - (len(texto) % 2)].decode("utf-16-le", "replace").strip("\0 ")

    def conector(self, puerto):
        """(user connector?, Type-C?, companion port number) of a port, or None if Windows does not say."""
        r = self.pedir(IOCTL_PORT_CONNECTOR_PROPERTIES, puerto.to_bytes(4, "little") + bytes(60), 256)
        if not r or len(r) < 18:
            return None
        bits = int.from_bytes(r[8:12], "little")
        return bool(bits & 0x1), bool(bits & 0x8), int.from_bytes(r[14:16], "little")


def ids_usb():
    """Instance ids of every present device enumerated by the USB bus (devices, hubs and interfaces)."""
    cm = _api()
    n = wintypes.ULONG(0)
    flags = CM_GETIDLIST_FILTER_ENUMERATOR | CM_GETIDLIST_FILTER_PRESENT
    if cm.CM_Get_Device_ID_List_SizeW(ctypes.byref(n), "USB", flags) != CR_SUCCESS or not n.value:
        return []
    buf = ctypes.create_unicode_buffer(n.value + 2)
    if cm.CM_Get_Device_ID_ListW("USB", buf, n.value + 2, flags) != CR_SUCCESS:
        return []
    return _lista_multi(buf[:n.value + 2])


def nodo(instancia):
    """Device node (DEVINST) of an instance id, or None."""
    dn = wintypes.DWORD(0)
    return dn.value if _api().CM_Locate_DevNodeW(ctypes.byref(dn), instancia, 0) == CR_SUCCESS else None


def id_de(dn):
    """Instance id of a node."""
    buf = ctypes.create_unicode_buffer(400)
    return buf.value if _api().CM_Get_Device_IDW(dn, buf, 400, 0) == CR_SUCCESS else ""


def prop(dn, cual):
    """Registry property of a node: text, list of texts (multi) or integer; None if it has none."""
    cm = _api()
    tipo, largo = wintypes.ULONG(0), wintypes.ULONG(0)
    cm.CM_Get_DevNode_Registry_PropertyW(dn, cual, ctypes.byref(tipo), None, ctypes.byref(largo), 0)
    if not largo.value:
        return None
    buf = ctypes.create_string_buffer(largo.value)
    if cm.CM_Get_DevNode_Registry_PropertyW(dn, cual, ctypes.byref(tipo), buf, ctypes.byref(largo), 0) != CR_SUCCESS:
        return None
    if tipo.value == 4:                                     # REG_DWORD
        return int.from_bytes(buf.raw[:4], "little")
    texto = buf.raw[:largo.value].decode("utf-16-le", "replace")
    if tipo.value == 7:                                     # REG_MULTI_SZ
        return _lista_multi(texto)
    return texto.split("\0", 1)[0]


def _prop_clave(dn, clave):
    """Unified property of a node: (type, bytes), or (0, b"") if it has none."""
    cm = _api()
    tipo, largo = wintypes.ULONG(0), wintypes.ULONG(0)
    cm.CM_Get_DevNode_PropertyW(dn, ctypes.byref(clave), ctypes.byref(tipo), None, ctypes.byref(largo), 0)
    if not largo.value:
        return 0, b""
    buf = ctypes.create_string_buffer(largo.value)
    if cm.CM_Get_DevNode_PropertyW(dn, ctypes.byref(clave), ctypes.byref(tipo), buf, ctypes.byref(largo), 0) != CR_SUCCESS:
        return 0, b""
    return tipo.value, buf.raw[:largo.value]


def texto_bus(dn):
    """Product name as the device reports it over USB (BusReportedDeviceDesc)."""
    tipo, b = _prop_clave(dn, BUS_REPORTED_DESC)
    return b.decode("utf-16-le", "replace").split("\0", 1)[0] if tipo == DEVPROP_TYPE_STRING else ""


def contenedor(dn):
    """ContainerId of a node as text ("" if none or if it is the PC's own)."""
    tipo, b = _prop_clave(dn, CONTAINER_ID)
    if tipo != DEVPROP_TYPE_GUID or len(b) < 16:
        return ""
    g = "%08x-%04x-%04x-%s-%s" % (int.from_bytes(b[0:4], "little"), int.from_bytes(b[4:6], "little"),
                                   int.from_bytes(b[6:8], "little"), b[8:10].hex(), b[10:16].hex())
    return "" if g == CONTENEDOR_PC else g


def hijos(dn):
    """Child nodes of a node."""
    cm = _api()
    res = []
    h = wintypes.DWORD(0)
    if cm.CM_Get_Child(ctypes.byref(h), dn, 0) != CR_SUCCESS:
        return res
    while True:
        res.append(h.value)
        s = wintypes.DWORD(0)
        if cm.CM_Get_Sibling(ctypes.byref(s), h.value, 0) != CR_SUCCESS:
            return res
        h = s


def iniciado(dn):
    """True if Windows finished setting the device up (driver loaded)."""
    st, pr = wintypes.ULONG(0), wintypes.ULONG(0)
    return _api().CM_Get_DevNode_Status(ctypes.byref(st), ctypes.byref(pr), dn, 0) == CR_SUCCESS and bool(st.value & DN_STARTED)


# ---------- conversion to the Linux-style data nucleo.py expects ----------

def ruta_de(paths, buses):
    """Location path -> Linux-style path. "…#USBROOT(0)" -> "usb1"; "…#USBROOT(0)#USB(4)#USB(2)" -> "1-4.2".
    "buses" numbers the controllers (prefix before #USBROOT) in the order they are found."""
    for p in paths or []:
        m = re.match(r"^(.*?#USBROOT\(\d+\))((?:#USB\(\d+\))*)$", p)
        if not m:
            continue
        bus = buses.setdefault(m.group(1), len(buses) + 1)
        puertos = re.findall(r"#USB\((\d+)\)", m.group(2))
        return ("usb%d" % bus) if not puertos else "%d-%s" % (bus, ".".join(puertos))
    return ""


def clase_de(compatibles):
    """USB class, subclass and protocol from compatible ids ("USB\\Class_03&SubClass_01&Prot_02")."""
    for c in compatibles or []:
        m = re.search(r"Class_([0-9A-Fa-f]{2})(?:&SubClass_([0-9A-Fa-f]{2}))?(?:&Prot_([0-9A-Fa-f]{2}))?", c)
        if m:
            return m.group(1).lower(), (m.group(2) or "").lower(), (m.group(3) or "").lower()
    return "", "", ""


def puertos_com(dn, profundidad=0):
    """COM ports of a node and its descendants (e.g. the FTDI COM hangs one level below the USB device)."""
    res = []
    nombre = prop(dn, DRP_FRIENDLYNAME) or ""
    m = re.search(r"\((COM\d+)\)", nombre)
    if m:
        res.append(m.group(1))
    if profundidad < 3:
        for h in hijos(dn):
            if "&MI_" not in id_de(h).upper() or profundidad == 0:
                res += puertos_com(h, profundidad + 1)
    return res


def es_red(dn, profundidad=0):
    """True if the node or something below it is a network adapter (Windows class "Net")."""
    if (prop(dn, DRP_CLASS) or "").lower() == "net":
        return True
    return profundidad < 2 and any(es_red(h, profundidad + 1) for h in hijos(dn))


def leer():
    """Raw data of every USB device: {path: {...}} with the same fields the Linux reader fills
    (ruta, raiz, vidpid, fabricante, producto, serie_completa, clase, velocidad, consumo, removable,
    autoalimentado, interfaces, ttys, drivers, byid_crudo, uso). Interfaces of composite devices are
    attached to their device, not listed apart."""
    nodos = []
    for inst in sorted(ids_usb()):
        if "&MI_" in inst.upper():
            continue                          # interface of a composite device: read through its parent
        dn = nodo(inst)
        if dn is not None:
            nodos.append((inst, dn, prop(dn, DRP_LOCATION_PATHS) or []))
    # controllers numbered by their location (always the same order, whatever is plugged in)
    prefijos = sorted({m.group(1) for _, _, ps in nodos for p in ps
                       for m in [re.match(r"^(.*?#USBROOT\(\d+\))", p)] if m})
    buses = {p: i + 1 for i, p in enumerate(prefijos)}
    crudos = {}
    for inst, dn, paths in nodos:
        r = ruta_de(paths, buses)
        if not r:
            continue
        partes = inst.split("\\")
        m = re.search(r"VID_([0-9A-Fa-f]{4})&PID_([0-9A-Fa-f]{4})", inst)
        raiz = r.startswith("usb")
        # The serial is the last part of the id when Windows took it from the device; ids that Windows
        # made up itself (no serial) contain "&" (e.g. 5&1DAC11DF&0&8).
        serie = partes[2] if len(partes) > 2 and "&" not in partes[2] and m else ""
        compat = prop(dn, DRP_COMPATIBLEIDS) or []
        clase, sub, prot = clase_de(compat)
        servicio = prop(dn, DRP_SERVICE) or ""
        if servicio.lower() in ("usbhub", "usbhub3", "usbhub3.sys") or "ROOT_HUB" in inst.upper():
            clase = "09"
        # interfaces: the children of a composite device (…&MI_00, …&MI_01), or the device itself
        interfaces = []
        mi = [h for h in hijos(dn) if "&MI_" in id_de(h).upper()]
        for h in (mi or [dn]):
            c, s, p = clase_de(prop(h, DRP_COMPATIBLEIDS))
            interfaces.append({"clase": c or clase, "protocolo": p or prot,
                               "driver": (prop(h, DRP_SERVICE) or "") if h != dn else servicio,
                               "ttys": puertos_com(h) if h != dn else []})
        ttys = sorted(set(puertos_com(dn)))
        if ttys and not any(i["ttys"] for i in interfaces):
            interfaces[0]["ttys"] = ttys
        cap = prop(dn, DRP_CAPABILITIES) or 0
        producto = texto_bus(dn) if not raiz else (prop(dn, DRP_DEVICEDESC) or "")
        crudos[r] = {
            "ruta": r,
            "raiz": raiz,
            "vidpid": ("%s:%s" % (m.group(1), m.group(2))).lower() if m else ":",
            "fabricante": "",                 # filled by velocidades(), from the hub
            "producto": producto or (prop(dn, DRP_DEVICEDESC) or ""),
            "serie_completa": serie,
            "clase": clase,
            "velocidad": "",                  # Windows does not give it without opening the hub
            "velocidad_mas": False, "bcd": None, "capaz": "", "capaz_mas": False, "puerto_hs": None,
            "consumo": "",                    # filled by velocidades(), from the hub
            "removable": "removable" if (isinstance(cap, int) and cap & DEVCAP_REMOVABLE) else "fixed",
            "autoalimentado": False,
            "interfaces": interfaces,
            "ttys": ttys,
            "drivers": sorted({i["driver"] for i in interfaces if i["driver"]}),
            "byid_crudo": [],
            "uso": [],
            "es_red": es_red(dn),
            # USB 3 controller of a hub: Windows gives it the compatible id USB\USB30_HUB (USB 2 one: USB20_HUB)
            "superspeed": any(c.upper().endswith("USB30_HUB") for c in compat) or prot == "03",
            "contenedor": contenedor(dn),
            "listo": iniciado(dn),
            "instancia": inst,
        }
    velocidades(crudos)
    return crudos


def padre_y_puerto(r):
    """"1-15.4" -> ("1-15", 4); "1-6" -> ("usb1", 6)."""
    bus, resto = r.split("-", 1)
    if "." in resto:
        p, n = r.rsplit(".", 1)
        return p, int(n)
    return "usb" + bus, int(resto)


def velocidades(crudos):
    """Fills each device's speed, declared power and manufacturer by asking the hub it is plugged into
    (opened once per hub)."""
    por_hub = {}
    for r, d in crudos.items():
        if d["raiz"]:
            continue
        clave = (d["instancia"], r)
        if clave in _vel_cache:
            d.update(_vel_cache[clave])
            continue
        p, n = padre_y_puerto(r)
        if p in crudos:
            por_hub.setdefault(crudos[p]["instancia"], []).append((n, d, clave))
    for inst, lista in por_hub.items():
        try:
            with Hub(inst) as h:
                for n, d, clave in lista:
                    datos = h.velocidad(n)
                    datos["consumo"], datos["autoalimentado"] = h.consumo(n, datos["velocidad"])
                    datos["fabricante"] = h.fabricante(n, datos.pop("i_fabricante", 0))
                    d.update(datos)
                    if datos["velocidad"]:
                        _vel_cache[clave] = datos
        except OSError:
            pass
    vivos = {(d["instancia"], r) for r, d in crudos.items()}
    for k in list(_vel_cache):
        if k not in vivos:
            del _vel_cache[k]


def conectores_raiz(crudos):
    """Connectors of the PC from the root hubs: [(bus, [ports]), typec], empty ones included.
    Each USB 3 connector has two ports (USB 2 and USB 3); Windows tells the pair ("companion")."""
    res = []
    for r, d in crudos.items():
        if not d["raiz"]:
            continue
        inst, bus = d["instancia"], int(r[3:])
        if inst not in _con_cache:
            props = {}
            try:
                with Hub(inst) as h:
                    for n in range(1, h.puertos() + 1):
                        c = h.conector(n)
                        if c:
                            props[n] = c
            except OSError:
                props = {}
            _con_cache[inst] = props
        props = _con_cache[inst]
        hechos = set()
        for n in sorted(props):
            usuario, typec, par = props[n]
            if n in hechos or not usuario:
                continue
            miembros = [n] + ([par] if par and par in props and par not in hechos else [])
            hechos.update(miembros)
            res.append((bus, sorted(miembros), typec or any(props[m][1] for m in miembros)))
    return res


def conectores(crudos):
    """PC connectors on Windows: the user-visible ports the root hubs describe, empty ones included
    (conectores_raiz); if a root hub does not describe them, the occupied removable ports.
    A USB 3 hub uses two root ports at once (its USB 3 controller and its USB 2 controller): both have
    the same ContainerId, so their two ports are one connector (like "peer" on Linux).
    Returns the same shape as nucleo.conectores(): ({key: {...}}, {port: key})."""
    grupos, de = {}, {}
    try:
        lista = conectores_raiz(crudos)
    except OSError:
        lista = []
    for bus, puertos_n, typec in lista:
        puertos = ["usb%d-port%d" % (bus, n) for n in puertos_n]
        clave = puertos[0]
        grupos[clave] = {"clave": clave, "puertos": puertos, "usb3": len(puertos) > 1, "velocidad_max": 0,
                         "tipo_conexion": "hotplug", "typec": typec, "typec_modo": ""}
        for p in puertos:
            de[p] = clave
    # Windows did not describe them (old driver): the occupied removable ports, paired by ContainerId
    por_cont = {}
    for r, d in crudos.items():
        m = re.match(r"^(\d+)-(\d+)$", r)
        if not m or d["removable"] != "removable":
            continue
        puerto = "usb%s-port%s" % (m.group(1), m.group(2))
        if puerto in de:
            continue
        por_cont.setdefault(d.get("contenedor") or puerto, []).append((int(m.group(1)), int(m.group(2)), puerto))
    for miembros in por_cont.values():
        miembros.sort()
        puertos = [p for _, _, p in miembros]
        clave = puertos[0]                 # the lowest port names the connector, so it stays the same
        grupos[clave] = {"clave": clave, "puertos": puertos, "usb3": len(puertos) > 1, "velocidad_max": 0,
                         "tipo_conexion": "hotplug", "typec": False, "typec_modo": ""}
        for p in puertos:
            de[p] = clave
    return grupos, de
