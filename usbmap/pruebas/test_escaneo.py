"""Reading the USB tree: what is external, who hangs from whom, names and hub power."""
import os
import shutil
import unittest

from apoyo import Prueba, dispositivo, nucleo


class Escaneo(Prueba):
    def test_hub_y_placa(self):
        """A hub on connector 1-3 and a board on its port 1: both external, the board hangs from the hub."""
        dispositivo(self.raiz, "1-3", bDeviceClass="09", product="Hub", speed="480")
        dispositivo(self.raiz, "1-3.1", idVendor="1a86", idProduct="7523", product="USB Serial", serial="")
        v = nucleo.externos(nucleo.escanear())
        self.assertEqual(v["1-3"]["tipo"], "hub")
        self.assertEqual(v["1-3.1"]["padre"], "1-3")
        self.assertEqual(v["1-3.1"]["chip"], "CH340")
        self.assertNotIn("usb1", v)

    def test_interno_no_aparece(self):
        """A device on a fixed (internal) port is not shown."""
        dispositivo(self.raiz, "1-5", removable="fixed", product="Camara interna")
        self.assertNotIn("1-5", nucleo.externos(nucleo.escanear()))

    def test_serie_enmascarada(self):
        """The full serial number never reaches the page: only the last 4 characters."""
        dispositivo(self.raiz, "1-2", serial="ABCDEF123456")
        v = nucleo.externos(nucleo.escanear())["1-2"]
        self.assertEqual(v["serie"], "…3456")
        self.assertNotIn("serie_completa", v)
        self.assertNotIn("ABCDEF123456", repr(v))

    def test_nombre_por_serie(self):
        """A name saved for a board with a serial follows it to another connector."""
        dispositivo(self.raiz, "1-2", serial="ABCDEF123456")
        nucleo.guardar_nombre("1-2", "Nano banco")
        self.assertEqual(nucleo.escanear()["1-2"]["nombre"], "Nano banco")
        shutil.rmtree(os.path.join(self.raiz, "sys", "bus", "usb", "devices", "1-2"))
        dispositivo(self.raiz, "1-4", serial="ABCDEF123456")
        self.assertEqual(nucleo.escanear()["1-4"]["nombre"], "Nano banco")

    def test_alimentacion_y_aviso(self):
        """A hub without external power warns above 500 mA; noted as external, it does not."""
        dispositivo(self.raiz, "1-3", bDeviceClass="09", product="Hub", speed="480", bMaxPower="0mA")
        dispositivo(self.raiz, "1-3.1", bMaxPower="300mA", serial="AAAAAA1")
        dispositivo(self.raiz, "1-3.2", bMaxPower="300mA", serial="AAAAAA2")
        self.assertIn("600 mA", nucleo.externos(nucleo.escanear())["1-3"]["aviso"])
        nucleo.guardar_alimentacion("1-3", "externa")
        v = nucleo.externos(nucleo.escanear())["1-3"]
        self.assertEqual(v["alimentacion"], "externa")
        self.assertEqual(v["aviso"], "")

    def test_vigia_alta_y_baja(self):
        """The watcher reports a device plugged in and then unplugged (it stays grey)."""
        vig = nucleo.Vigia()
        vig.paso()
        dispositivo(self.raiz, "1-2", serial="ABCDEF123456")
        self.assertIn("alta", [t for t, _, _ in vig.paso()])
        shutil.rmtree(os.path.join(self.raiz, "sys", "bus", "usb", "devices", "1-2"))
        self.assertIn("baja", [t for t, _, _ in vig.paso()])
        self.assertEqual(len(vig.foto()["recientes"]), 1)


if __name__ == "__main__":
    unittest.main()
