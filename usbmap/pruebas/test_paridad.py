"""Parity: the same bench must look the same on Linux and on Windows.

The same physical setup (a USB 3 hub, seen by the system as two controllers, with a board on its USB 2
controller and a disk on its USB 3 one) is read once as Linux gives it (/sys) and once as windows.py gives
it, and the map must come out the same: one hub card, same names, power and warning, and the PC's name in
the title. Neither reads real USB ports: Linux uses a fake /sys tree, Windows a fake windows.leer().
Both run on Linux; on Windows the Linux part is skipped (a /sys tree has ":" in its folder names,
which Windows does not allow):

    python -m unittest discover usbmap/pruebas
"""
import json
import os
import types
import unittest

from apoyo import Prueba, dispositivo, nucleo

SERIE = "A1B2C3D4"


def interfaz(raiz, ruta_usb, clase, protocolo="00"):
    """Adds interface ruta_usb:1.0 to a device of the fake /sys tree."""
    d = os.path.join(raiz, "sys", "bus", "usb", "devices", ruta_usb, ruta_usb + ":1.0")
    os.makedirs(d, exist_ok=True)
    for k, v in (("bInterfaceClass", clase), ("bInterfaceProtocol", protocolo)):
        with open(os.path.join(d, k), "w") as f:
            f.write(v)
    return d


def crudo_windows(ruta_usb, **campos):
    """One device as windows.leer() returns it (same fields as the Linux reader, plus Windows' own)."""
    d = {"ruta": ruta_usb, "raiz": ruta_usb.startswith("usb"), "vidpid": "1234:0001", "fabricante": "",
         "producto": "Placa", "serie_completa": "", "clase": "00", "velocidad": "12", "velocidad_mas": False,
         "bcd": 0x0200, "capaz": "no", "capaz_mas": False, "puerto_hs": True, "consumo": "100mA",
         "removable": "removable", "autoalimentado": False, "interfaces": [], "ttys": [], "drivers": [],
         "byid_crudo": [], "uso": [], "es_red": False, "superspeed": False, "contenedor": "",
         "listo": True, "instancia": "USB\\" + ruta_usb}
    d.update(campos)
    return d


# What the owner must see on both systems: one hub card (its USB 3 controller's speeds, the USB 2 one's
# in the detail) holding both devices, 996 of 900 mA with its warning, power not confirmed, the
# manufacturer of each device, and the PC's name in the title.
ESPERADO = {
    "hub": ("USB3.2 Hub", "5000", "480", 996, 900, "lo conectado pide 996 mA y un puerto USB 3 da 900 mA", ""),
    "hijos": [("NetacPortableSSD", "Netac", "896mA", "5000", "5000"), ("Placa", "WCH", "100mA", "12", "12")],
    "maquina": "ST-FERNANDO",
}


class Paridad(Prueba):
    def linux(self):
        """The bench as Linux shows it: the hub is 1-3 (USB 2 controller, bus 1) and 2-3 (USB 3, bus 2);
        their ports point to each other ("peer")."""
        if os.name == "nt":
            # /sys names its interfaces "1-3:1.0", and Windows does not allow ":" in a folder name
            self.skipTest("el árbol /sys simulado no se puede armar en Windows (no admite ':' en carpetas)")
        r = self.raiz
        dispositivo(r, "usb2", idVendor="1d6b", idProduct="0003", bDeviceClass="09", speed="5000",
                    removable="fixed", product="Root hub")
        dispositivo(r, "1-3", idVendor="2109", idProduct="2817", bDeviceClass="09", speed="480", version=" 2.10",
                    product="USB2.1 Hub", bMaxPower="0mA", bmAttributes="e0")
        dispositivo(r, "2-3", idVendor="2109", idProduct="0817", bDeviceClass="09", speed="5000", version=" 3.20",
                    product="USB3.2 Hub", bMaxPower="0mA", bmAttributes="e0")
        interfaz(r, "1-3", "09")
        interfaz(r, "2-3", "09")
        dispositivo(r, "1-3.2", serial=SERIE, manufacturer="WCH", product="Placa", bMaxPower="100mA")
        dispositivo(r, "2-3.1", idVendor="0dd8", idProduct="0562", speed="5000", version=" 3.20",
                    manufacturer="Netac", product="NetacPortableSSD", bMaxPower="896mA")
        interfaz(r, "2-3.1", "08")
        base = os.path.join(r, "sys", "bus", "usb", "devices")
        puerto2 = os.path.join(base, "2-3", "2-3:1.0", "2-3-port1")
        os.makedirs(puerto2)
        puerto1 = os.path.join(base, "1-3", "1-3:1.0", "1-3-port1")
        os.makedirs(puerto1)
        try:
            os.symlink(puerto2, os.path.join(puerto1, "peer"))
        except (OSError, NotImplementedError):
            self.skipTest("este sistema no deja crear enlaces simbólicos")
        os.makedirs(os.path.join(r, "proc", "sys", "kernel"))
        with open(os.path.join(r, "proc", "sys", "kernel", "hostname"), "w") as f:
            f.write("ST-FERNANDO\n")

    def windows(self):
        """The same bench as windows.leer() gives it: the hub is 1-3 (USB 2) and 1-15 (USB 3), both with
        the same ContainerId; the PC's name comes from COMPUTERNAME."""
        crudos = {
            "usb1": crudo_windows("usb1", clase="09", producto="Root hub", removable="fixed", velocidad=""),
            "1-3": crudo_windows("1-3", vidpid="2109:2817", clase="09", producto="USB2.1 Hub", velocidad="480",
                                 bcd=0x0210, consumo="0mA", autoalimentado=True, contenedor="c1",
                                 interfaces=[{"clase": "09", "protocolo": "00", "driver": "usbhub", "ttys": []}]),
            "1-15": crudo_windows("1-15", vidpid="2109:0817", clase="09", producto="USB3.2 Hub", velocidad="5000",
                                  bcd=0x0320, capaz="5000", consumo="0mA", autoalimentado=True, contenedor="c1",
                                  superspeed=True,
                                  interfaces=[{"clase": "09", "protocolo": "03", "driver": "usbhub3", "ttys": []}]),
            "1-3.2": crudo_windows("1-3.2", serie_completa=SERIE, fabricante="WCH"),
            "1-15.1": crudo_windows("1-15.1", vidpid="0dd8:0562", producto="NetacPortableSSD", fabricante="Netac",
                                    velocidad="5000", bcd=0x0320, capaz="5000", consumo="896mA",
                                    interfaces=[{"clase": "08", "protocolo": "50", "driver": "usbstor", "ttys": []}]),
        }
        falso = types.SimpleNamespace(leer=lambda: json.loads(json.dumps(crudos)),
                                      conectores=lambda todos: ({}, {}))
        antes = (getattr(nucleo, "windows", None), os.environ.get("COMPUTERNAME"))
        nucleo.windows, nucleo.ES_WINDOWS, nucleo.ES_LINUX = falso, True, False
        os.environ["COMPUTERNAME"] = "ST-FERNANDO"

        def volver():
            """Puts back the real windows module and COMPUTERNAME."""
            if antes[0] is None:
                del nucleo.windows
            else:
                nucleo.windows = antes[0]
            if antes[1] is None:
                os.environ.pop("COMPUTERNAME", None)
            else:
                os.environ["COMPUTERNAME"] = antes[1]
        self.addCleanup(volver)

    def resumen(self):
        """What the owner sees, without the system paths (they are numbered differently on each system)."""
        v = nucleo.externos(nucleo.escanear())
        hubs = [d for d in v.values() if d["tipo"] == "hub"]
        self.assertEqual(len(hubs), 1, "un hub USB 3 = una sola tarjeta")
        hub = hubs[0]
        hijos = sorted((d["nombre_sistema"], d["fabricante"], d["consumo"], d["velocidad"], d["velocidad_maxima"])
                       for d in v.values() if d["padre"] == hub["ruta"])
        foto = nucleo.Vigia()
        foto.paso()
        return {"hub": (hub["nombre_sistema"], hub["velocidad"], hub["velocidad_usb2"], hub["consumo_debajo"],
                        hub["limite_puerto"], hub["aviso"], hub["alimentacion"]),
                "hijos": hijos, "maquina": foto.foto()["maquina"]}

    def test_linux(self):
        """Linux (fake /sys): the map the owner should see (ESPERADO)."""
        self.linux()
        self.assertEqual(self.resumen(), ESPERADO)

    def test_windows(self):
        """Windows (fake windows.leer()): exactly the same map as on Linux (ESPERADO)."""
        self.windows()
        self.assertEqual(self.resumen(), ESPERADO)


class NombreDeLaPC(Prueba):
    def setUp(self):
        """Fake Linux PC: host name "taller", maker and model "LENOVO ThinkPad"."""
        super().setUp()
        for archivo, texto in (("proc/sys/kernel/hostname", "taller"), ("sys/class/dmi/id/sys_vendor", "LENOVO"),
                               ("sys/class/dmi/id/product_version", "ThinkPad")):
            p = os.path.join(self.raiz, *archivo.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(texto)

    def test_linux_usa_el_nombre_del_equipo(self):
        """Like Windows (COMPUTERNAME), Linux names the PC by its host name, not by maker and model."""
        self.assertEqual(nucleo.maquina(), "taller")

    def test_conectores_guardados_antes_no_se_pierden(self):
        """Connectors noted by older versions (under maker and model) are still shown, and move to the
        PC's name on the next save, keeping what was there."""
        self.escribir_banco(json.dumps({"conectores": {"LENOVO ThinkPad": {"usb1-port1": {"nombre": "izquierdo"}}}}))
        self.assertEqual(nucleo.conectores_guardados(nucleo.cargar_banco()), {"usb1-port1": {"nombre": "izquierdo"}})
        nucleo.guardar_conector("usb1-port2", forma="C")
        with open(self.banco(), encoding="utf-8") as f:
            con = json.load(f)["conectores"]
        self.assertEqual(con, {"taller": {"usb1-port1": {"nombre": "izquierdo"}, "usb1-port2": {"forma": "C"}}})


if __name__ == "__main__":
    unittest.main()
