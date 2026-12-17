"""Declared power and manufacturer: read from the hub on Windows, and the warning when a hub powered by the PC asks too much."""
import os
import sys
import unittest

from apoyo import Prueba, dispositivo, nucleo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import windows  # noqa: E402  (only its parsing is tested here: no hub is opened)


def hub_falso(respuesta):
    """A windows.Hub that answers every question with the given bytes (None = the question failed)."""
    h = windows.Hub.__new__(windows.Hub)
    h.h = None
    h.pedir = lambda codigo, entrada, largo=512: respuesta
    return h


def config(bmaxpower, atributos=0x80):
    """Answer of the hub: the 12 bytes of the request, then a configuration descriptor of 9 bytes."""
    return bytes(12) + bytes([9, 2, 32, 0, 1, 1, 0, atributos, bmaxpower])


class ConsumoWindows(unittest.TestCase):
    def test_usb2_en_unidades_de_2_mA(self):
        """At USB 2.0 speed bMaxPower counts 2 mA: 50 -> 100 mA."""
        self.assertEqual(hub_falso(config(50)).consumo(3, "480"), ("100mA", False))

    def test_usb3_en_unidades_de_8_mA(self):
        """At USB 3 speed bMaxPower counts 8 mA: 112 -> 896 mA."""
        self.assertEqual(hub_falso(config(112)).consumo(1, "5000"), ("896mA", False))

    def test_declara_fuente_propia(self):
        """Bit 6 of bmAttributes: the device declares its own power supply (only declared, not trusted)."""
        self.assertEqual(hub_falso(config(0, 0xE0)).consumo(1, "480"), ("0mA", True))

    def test_sin_respuesta(self):
        """If the hub does not answer, or answers something that is not a configuration descriptor, nothing is made up."""
        self.assertEqual(hub_falso(None).consumo(1, "480"), ("", False))
        self.assertEqual(hub_falso(bytes(12) + bytes([18, 1, 0, 2, 0, 0, 0, 64, 0])).consumo(1, "480"), ("", False))


def hub_cadenas(cadenas):
    """A windows.Hub that answers string descriptor requests from {(index, language): text}; None if missing."""
    h = windows.Hub.__new__(windows.Hub)
    h.h = None

    def pedir(codigo, entrada, largo=512):
        indice, tipo, idioma = entrada[6], entrada[7], int.from_bytes(entrada[8:10], "little")
        if codigo != windows.IOCTL_GET_DESCRIPTOR_FROM_NODE_CONNECTION or tipo != 3 or (indice, idioma) not in cadenas:
            return None
        v = cadenas[(indice, idioma)]
        cuerpo = v if isinstance(v, bytes) else v.encode("utf-16-le")
        return entrada[:12] + bytes([2 + len(cuerpo), 3]) + cuerpo
    h.pedir = pedir
    return h


class FabricanteWindows(unittest.TestCase):
    def test_en_el_primer_idioma(self):
        """The manufacturer text, asked in the first language the device lists (like Linux)."""
        h = hub_cadenas({(0, 0): (0x0409).to_bytes(2, "little") + (0x0c0a).to_bytes(2, "little"),
                         (1, 0x0409): "Netac"})
        self.assertEqual(h.fabricante(4, 1), "Netac")

    def test_sin_fabricante(self):
        """iManufacturer 0 (it has none), or the device does not answer: "" (nothing is made up)."""
        self.assertEqual(hub_cadenas({}).fabricante(4, 0), "")
        self.assertEqual(hub_cadenas({}).fabricante(4, 1), "")
        self.assertEqual(hub_cadenas({(0, 0): (0x0409).to_bytes(2, "little")}).fabricante(4, 1), "")

    def test_indice_desde_la_conexion(self):
        """The iManufacturer index comes from the device descriptor the hub returns (offset 14)."""
        r = bytes(4) + bytes([18, 1, 0, 2, 0, 0, 0, 64, 0x34, 0x12, 1, 0, 0, 1, 7, 2, 3, 1]) + bytes([1, 1])
        self.assertEqual(hub_falso(r).velocidad(1)["i_fabricante"], 7)


class AvisoDeEnergia(Prueba):
    def test_usb2_avisa_pasados_500_mA(self):
        """A USB 2.0 hub powered by the PC with 600 mA below it gets the warning."""
        dispositivo(self.raiz, "1-3", bDeviceClass="09", product="Hub", speed="480", bMaxPower="0mA")
        dispositivo(self.raiz, "1-3.1", bMaxPower="300mA")
        dispositivo(self.raiz, "1-3.2", bMaxPower="300mA", idProduct="0002")
        v = nucleo.externos(nucleo.escanear())["1-3"]
        self.assertEqual((v["consumo_debajo"], v["limite_puerto"]), (600, 500))
        self.assertIn("500 mA", v["aviso"])

    def test_usb3_da_900_mA(self):
        """On a USB 3 port the hub gets 900 mA: 600 mA below it is no warning, 1000 mA is."""
        dispositivo(self.raiz, "2-1", bDeviceClass="09", product="Hub", speed="5000", bMaxPower="0mA")
        dispositivo(self.raiz, "2-1.1", bMaxPower="296mA", speed="5000")
        dispositivo(self.raiz, "2-1.2", bMaxPower="304mA", speed="5000", idProduct="0002")
        v = nucleo.externos(nucleo.escanear())["2-1"]
        self.assertEqual((v["consumo_debajo"], v["limite_puerto"], v["aviso"]), (600, 900, ""))
        dispositivo(self.raiz, "2-1.3", bMaxPower="400mA", speed="5000", idProduct="0003")
        self.assertIn("900 mA", nucleo.externos(nucleo.escanear())["2-1"]["aviso"])

    def test_alimentacion_sin_confirmar(self):
        """Until the owner notes it, a hub's power is empty ("sin confirmar"), whatever the hub declares."""
        dispositivo(self.raiz, "1-3", bDeviceClass="09", product="Hub", speed="480", bmAttributes="e0")
        self.assertEqual(nucleo.externos(nucleo.escanear())["1-3"]["alimentacion"], "")


if __name__ == "__main__":
    unittest.main()
