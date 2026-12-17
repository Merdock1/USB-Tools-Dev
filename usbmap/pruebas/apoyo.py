"""
apoyo.py -- shared helpers for the tests: a fake USB tree (like Linux's /sys) and a bank in a temporary
folder, so the tests never touch the real USB ports nor the owner's banco.local.json.
They run the same on Linux and Windows:

    python -m unittest discover usbmap/pruebas
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nucleo  # noqa: E402


def dispositivo(raiz, ruta_usb, **campos):
    """Creates a device in the fake /sys/bus/usb/devices (one file per field, like Linux)."""
    d = os.path.join(raiz, "sys", "bus", "usb", "devices", ruta_usb)
    os.makedirs(d, exist_ok=True)
    datos = {"idVendor": "1234", "idProduct": "0001", "product": "Placa", "serial": "", "bDeviceClass": "00",
             "speed": "12", "version": " 2.00", "bMaxPower": "100mA", "removable": "removable",
             "bmAttributes": "80"}
    datos.update(campos)
    for k, v in datos.items():
        if v is not None:
            with open(os.path.join(d, k), "w") as f:
                f.write(v)
    return d


class Prueba(unittest.TestCase):
    """Base test: fake USB tree with only the root hub (usb1) and an empty folder for the bank."""

    def setUp(self):
        """Points nucleo to the fake tree and to the temporary bank, in Linux mode."""
        self.carpeta = tempfile.mkdtemp(prefix="usbmap-prueba-")
        self.raiz = os.path.join(self.carpeta, "raiz")
        self.datos = os.path.join(self.carpeta, "datos")
        os.makedirs(self.datos)
        self.antes = (nucleo.RAIZ, nucleo.AQUI, nucleo.ES_WINDOWS, nucleo.ES_LINUX)
        nucleo.RAIZ, nucleo.AQUI, nucleo.ES_WINDOWS, nucleo.ES_LINUX = self.raiz, self.datos, False, True
        dispositivo(self.raiz, "usb1", idVendor="1d6b", idProduct="0002", bDeviceClass="09", speed="480",
                    removable="fixed", product="Root hub")
        # alias.json is read from AQUI: an empty one, so the tests do not depend on the real one
        with open(os.path.join(self.datos, "alias.json"), "w") as f:
            f.write("{}")

    def tearDown(self):
        """Puts nucleo back as it was and deletes the temporary folder."""
        nucleo.RAIZ, nucleo.AQUI, nucleo.ES_WINDOWS, nucleo.ES_LINUX = self.antes
        shutil.rmtree(self.carpeta, ignore_errors=True)

    def banco(self):
        """Path of the test bank."""
        return os.path.join(self.datos, nucleo.BANCO)

    def escribir_banco(self, contenido, codificacion="utf-8"):
        """Writes the test bank as raw text (to simulate damaged or old files)."""
        with open(self.banco(), "w", encoding=codificacion) as f:
            f.write(contenido)

    def leer_banco_texto(self):
        """Raw text of the test bank."""
        with open(self.banco(), encoding="utf-8") as f:
            return f.read()
