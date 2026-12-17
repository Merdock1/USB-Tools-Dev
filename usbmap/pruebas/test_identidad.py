"""H01: a serial shared by two devices plugged in at once (cloned chips) does not merge them; one odd device
does not hide the rest of the tree."""
import os
import shutil
import sys
import unittest

from apoyo import Prueba, dispositivo, nucleo


class SeriesRepetidas(Prueba):
    def quitar(self, ruta_usb):
        """Unplugs a device of the fake tree."""
        shutil.rmtree(os.path.join(self.raiz, "sys", "bus", "usb", "devices", ruta_usb))

    def test_distinto_modelo_misma_serie(self):
        """The audit's case: two models with the same serial get different identities and their own names."""
        dispositivo(self.raiz, "1-1", idProduct="0001", serial="ABC123")
        dispositivo(self.raiz, "1-2", idProduct="0002", serial="ABC123")
        nucleo.guardar_nombre("1-1", "UNO")
        t = nucleo.escanear()
        self.assertEqual((t["1-1"]["nombre"], t["1-2"]["nombre"]), ("UNO", ""))
        self.assertNotEqual(t["1-1"]["huella"], t["1-2"]["huella"])
        self.assertTrue(t["1-1"]["serie_repetida"] and t["1-2"]["serie_repetida"])
        self.assertFalse(t["1-1"]["por_serie"])

    def test_clones_iguales(self):
        """Two FTDI clones (same serial and VID:PID): two cards, two identities."""
        for r in ("1-1", "1-2"):
            dispositivo(self.raiz, r, idVendor="0403", idProduct="6001", serial="A50285BI")
        v = nucleo.externos(nucleo.escanear())
        self.assertNotEqual(v["1-1"]["huella"], v["1-2"]["huella"])
        self.assertEqual(v["1-1"]["serie"], "…85BI")

    def test_nombre_por_serie_se_conserva(self):
        """A name saved by serial is not lost: while a clone is plugged in it is not shown on either board,
        naming one of them by location does not delete it, and it is back once the clone is unplugged."""
        dispositivo(self.raiz, "1-1", idVendor="0403", idProduct="6001", serial="A50285BI")
        nucleo.guardar_nombre("1-1", "FTDI viejo")
        dispositivo(self.raiz, "1-2", idVendor="0403", idProduct="6001", serial="A50285BI")
        t = nucleo.escanear()
        self.assertEqual((t["1-1"]["nombre"], t["1-2"]["nombre"]), ("", ""))
        nucleo.guardar_nombre("1-2", "FTDI nuevo")
        self.assertEqual(nucleo.leer_banco()["nombres"]["serie:A50285BI"], "FTDI viejo")
        self.assertEqual(nucleo.escanear()["1-2"]["nombre"], "FTDI nuevo")
        self.quitar("1-2")
        self.assertEqual(nucleo.escanear()["1-1"]["nombre"], "FTDI viejo")

    def test_serie_unica_sin_cambios(self):
        """A unique serial keeps the same key as before ("serie:…"): names already saved still apply."""
        dispositivo(self.raiz, "1-1", serial="ZXCVBN99")
        self.escribir_banco('{"nombres": {"serie:ZXCVBN99": "Nano"}}')
        d = nucleo.escanear()["1-1"]
        self.assertEqual((d["nombre"], d["por_serie"], d["serie_repetida"]), ("Nano", True, False))


class AparatoRaro(Prueba):
    def test_se_saltea_solo_ese(self):
        """A device with a file that cannot be understood is left out and reported; the rest is shown."""
        dispositivo(self.raiz, "1-1", serial="ZXCVBN99")
        dispositivo(self.raiz, "1-9", bmAttributes="zz")
        vig = nucleo.Vigia()
        vig.paso()
        foto = vig.foto()
        self.assertEqual([d["ruta"] for d in foto["dispositivos"] if d["tipo"] != "conector"], ["1-1"])
        self.assertIn("1-9", foto["omitidos"])

    def test_la_pagina_lo_avisa(self):
        """web.py reports "parcial" while a device is left out, and "ok" once it is gone."""
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        import web
        import queue
        dispositivo(self.raiz, "1-9", bmAttributes="zz")
        estado = web.Estado()
        q = queue.Queue()
        estado.oyentes.append(q)
        stderr, sys.stderr = sys.stderr, open(os.devnull, "w")
        try:
            estado.vuelta()
        finally:
            sys.stderr.close()
            sys.stderr = stderr
        m = q.get_nowait()["monitor"]
        self.assertEqual((m["estado"], list(m["omitidos"])), ("parcial", ["1-9"]))
        shutil.rmtree(os.path.join(self.raiz, "sys", "bus", "usb", "devices", "1-9"))
        estado.vuelta()
        self.assertEqual(q.get_nowait()["monitor"]["estado"], "ok")


if __name__ == "__main__":
    unittest.main()
