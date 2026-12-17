"""banco.local.json: a damaged bank is never overwritten, the map keeps working, a .bak copy is kept."""
import json
import os
import unittest

from apoyo import Prueba, dispositivo, nucleo

DANADOS = {
    "JSON cortado": '{"nombres": {"serie:ABCDEF": "UNO"}, "alimentacion": {"1-2": "externa"',
    "no es un objeto": "[1, 2]",
    "alimentacion null": '{"nombres": {"serie:ABCDEF": "UNO"}, "alimentacion": null}',
    "nombres null": '{"nombres": null}',
    "conectores null": '{"conectores": null}',
    "nombres_usados numero": '{"nombres_usados": 5}',
    "conector de otra forma": '{"conectores": {"esta PC": {"usb1-port1": "C"}}}',
    "vacio": "",
}


class BancoDanado(Prueba):
    def setUp(self):
        """A hub on connector 1-3, to have something to save."""
        super().setUp()
        dispositivo(self.raiz, "1-3", bDeviceClass="09", product="Hub", speed="480")

    def test_no_se_sobrescribe(self):
        """H02: every way of saving refuses a damaged bank and leaves it byte for byte as it was."""
        guardados = [
            lambda: nucleo.guardar_alimentacion("1-3", "pc"),
            lambda: nucleo.guardar_nombre("1-3", "Hub mesa"),
            lambda: nucleo.guardar_conector("usb1-port3", forma="A"),
            lambda: nucleo.guardar_orden(["usb1-port3"]),
        ]
        for caso, contenido in DANADOS.items():
            for i, guardar in enumerate(guardados):
                with self.subTest(caso=caso, guardado=i):
                    self.escribir_banco(contenido)
                    with self.assertRaises(nucleo.BancoDanado):
                        guardar()
                    self.assertEqual(self.leer_banco_texto(), contenido)

    def test_el_mapa_sigue_funcionando(self):
        """H03 (data part): a damaged bank does not stop the map; the watcher and the snapshot keep working."""
        dispositivo(self.raiz, "1-3.1", serial="ABCDEF123456")
        for caso, contenido in DANADOS.items():
            with self.subTest(caso=caso):
                self.escribir_banco(contenido)
                vig = nucleo.Vigia()
                vig.paso()
                foto = vig.foto()
                self.assertEqual({d["ruta"] for d in foto["dispositivos"] if d["tipo"] != "conector"},
                                 {"1-3", "1-3.1"})

    def test_lo_sano_se_sigue_viendo(self):
        """If only one part is damaged, the rest is still shown: the names stay on the map."""
        dispositivo(self.raiz, "1-2", serial="ABCDEF123456")
        self.escribir_banco('{"nombres": {"serie:ABCDEF123456": "UNO"}, "alimentacion": null}')
        self.assertEqual(nucleo.externos(nucleo.escanear())["1-2"]["nombre"], "UNO")

    def test_banco_danado_es_valueerror(self):
        """The page and the console already catch ValueError: they show the message instead of breaking."""
        self.assertTrue(issubclass(nucleo.BancoDanado, ValueError))


class BancoSano(Prueba):
    def setUp(self):
        """A hub on connector 1-3, to have something to save."""
        super().setUp()
        dispositivo(self.raiz, "1-3", bDeviceClass="09", product="Hub", speed="480")

    def test_sin_banco_se_crea(self):
        """With no bank yet, the first save creates it."""
        nucleo.guardar_alimentacion("1-3", "pc")
        self.assertEqual(json.loads(self.leer_banco_texto()), {"alimentacion": {"1-3": "pc"}})

    def test_conserva_lo_demas(self):
        """Saving one thing keeps the rest, including sections this version does not know."""
        self.escribir_banco(json.dumps({"nombres": {"serie:ABCDEF": "UNO"}, "futuro": {"x": 1}}))
        nucleo.guardar_alimentacion("1-3", "pc")
        d = json.loads(self.leer_banco_texto())
        self.assertEqual(d["nombres"], {"serie:ABCDEF": "UNO"})
        self.assertEqual(d["futuro"], {"x": 1})
        self.assertEqual(d["alimentacion"], {"1-3": "pc"})

    def test_copia_bak(self):
        """Before replacing the bank, the previous version is kept in banco.local.json.bak."""
        anterior = json.dumps({"nombres": {"serie:ABCDEF": "UNO"}})
        self.escribir_banco(anterior)
        nucleo.guardar_alimentacion("1-3", "pc")
        with open(self.banco() + ".bak", encoding="utf-8") as f:
            self.assertEqual(f.read(), anterior)

    def test_utf8_y_acentos(self):
        """Names with accents are written in UTF-8 and read back the same."""
        dispositivo(self.raiz, "1-2", serial="ABCDEF123456")
        nucleo.guardar_nombre("1-2", "Señal ñandú")
        with open(self.banco(), "rb") as f:
            self.assertIn("Señal ñandú".encode("utf-8"), f.read())
        self.assertEqual(nucleo.escanear()["1-2"]["nombre"], "Señal ñandú")

    def test_banco_viejo_de_windows(self):
        """A bank written by older versions on Windows (code page 1252, not UTF-8) is not taken as damaged:
        it is read and saved again as UTF-8, keeping the accents."""
        viejo = json.dumps({"nombres": {"serie:ABCDEF": "Señal"}}, ensure_ascii=False).encode("cp1252")
        with open(self.banco(), "wb") as f:
            f.write(viejo)
        real = nucleo.locale.getpreferredencoding
        nucleo.locale.getpreferredencoding = lambda *_: "cp1252"
        try:
            nucleo.guardar_alimentacion("1-3", "pc")
        finally:
            nucleo.locale.getpreferredencoding = real
        self.assertEqual(json.loads(self.leer_banco_texto())["nombres"], {"serie:ABCDEF": "Señal"})

    def test_no_quedan_temporales(self):
        """After saving, no .tmp file is left behind."""
        nucleo.guardar_alimentacion("1-3", "pc")
        self.assertEqual([n for n in os.listdir(self.datos) if n.endswith(".tmp")], [])


if __name__ == "__main__":
    unittest.main()
