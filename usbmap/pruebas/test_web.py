"""web.py: the watcher survives a failed read, saves tell why they failed, only requests to 127.0.0.1 are served."""
import http.client
import json
import os
import shutil
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer

from apoyo import Prueba, dispositivo, nucleo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import web  # noqa: E402


class Monitor(Prueba):
    def test_sobrevive_a_un_error_y_se_recupera(self):
        """H03: a failed read does not stop the watcher; the page gets "error" and then "ok" again."""
        dispositivo(self.raiz, "1-2", serial="ABCDEF123456")
        estado = web.Estado()
        q = __import__("queue").Queue()
        estado.oyentes.append(q)
        estado.vuelta()
        self.assertEqual(q.get_nowait()["monitor"]["estado"], "ok")
        real = estado.vigia.paso

        def rota():
            raise AttributeError("'NoneType' object has no attribute 'get'")
        estado.vigia.paso = rota
        stderr, sys.stderr = sys.stderr, open(os.devnull, "w")
        try:
            estado.vuelta()
            estado.vuelta()             # the same error again: not sent twice
        finally:
            sys.stderr.close()
            sys.stderr = stderr
        foto = q.get_nowait()
        self.assertTrue(q.empty())
        self.assertEqual(foto["monitor"]["estado"], "error")
        self.assertIn("NoneType", foto["monitor"]["error"])
        self.assertTrue(foto["monitor"]["ultimo_ok"])
        self.assertEqual([d["ruta"] for d in foto["dispositivos"]], ["1-2"])   # the last good map is kept
        estado.vigia.paso = real
        estado.vuelta()
        self.assertEqual(q.get_nowait()["monitor"]["estado"], "ok")


class Servidor(Prueba):
    def setUp(self):
        """Starts web.py's server on a free port, on the fake tree."""
        super().setUp()
        dispositivo(self.raiz, "1-3", bDeviceClass="09", product="Hub", speed="480")
        dispositivo(self.raiz, "1-2", serial="ABCDEF123456")
        self.estado = web.Estado()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), web.manejador(self.estado))
        self.srv.daemon_threads = True
        self.puerto = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        """Stops the server."""
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def pedir(self, metodo, ruta, datos=None, host=None):
        """Sends a request like the page does; returns (status, JSON body or None)."""
        c = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=10)
        cab = {"Host": host or "127.0.0.1:%d" % self.puerto, "X-Usbmap": "1", "Content-Type": "application/json"}
        c.request(metodo, ruta, body=json.dumps(datos) if datos is not None else None, headers=cab)
        r = c.getresponse()
        cuerpo = r.read()
        c.close()
        try:
            return r.status, json.loads(cuerpo)
        except ValueError:
            return r.status, None

    def test_pagina(self):
        """The page is served to 127.0.0.1 and to localhost."""
        self.assertEqual(self.pedir("GET", "/")[0], 200)
        self.assertEqual(self.pedir("GET", "/", host="localhost:%d" % self.puerto)[0], 200)

    def test_host_ajeno(self):
        """Another site pointed at 127.0.0.1 (DNS rebinding) gets 403 and cannot save."""
        self.assertEqual(self.pedir("GET", "/", host="malo.example:%d" % self.puerto)[0], 403)
        self.assertEqual(self.pedir("GET", "/eventos", host="malo.example:%d" % self.puerto)[0], 403)
        self.assertEqual(self.pedir("POST", "/alimentacion", {"ruta": "1-3", "valor": "pc"},
                                    host="malo.example:%d" % self.puerto)[0], 403)
        self.assertFalse(os.path.exists(self.banco()))

    def test_demasiado_grande(self):
        """A save bigger than any the page sends is refused (413) and nothing is written."""
        self.assertEqual(self.pedir("POST", "/nombre", {"ruta": "1-3", "nombre": "x" * 20000})[0], 413)
        self.assertFalse(os.path.exists(self.banco()))

    def test_guardar(self):
        """A good save answers 204 and reaches the bank."""
        self.assertEqual(self.pedir("POST", "/alimentacion", {"ruta": "1-3", "valor": "pc"})[0], 204)
        self.assertEqual(nucleo.leer_banco()["alimentacion"], {"1-3": "pc"})

    def test_banco_danado_dice_por_que(self):
        """A refused save tells the page why, so it can show it."""
        self.escribir_banco('{"alimentacion": null}')
        estado, cuerpo = self.pedir("POST", "/alimentacion", {"ruta": "1-3", "valor": "pc"})
        self.assertEqual(estado, 400)
        self.assertEqual(cuerpo["codigo"], "banco_danado")
        self.assertIn("dañado", cuerpo["error"])

    def test_nombre_a_otro_dispositivo(self):
        """H08: the board was replaced while its name was being typed: nothing is saved."""
        huella = nucleo.escanear()["1-2"]["huella"]
        shutil.rmtree(os.path.join(self.raiz, "sys", "bus", "usb", "devices", "1-2"))
        dispositivo(self.raiz, "1-2", serial="OTRA999999")
        estado, cuerpo = self.pedir("POST", "/nombre", {"ruta": "1-2", "nombre": "Nano", "huella": huella})
        self.assertEqual((estado, cuerpo["codigo"]), (400, "otro_dispositivo"))
        self.assertFalse(os.path.exists(self.banco()))
        nueva = nucleo.escanear()["1-2"]["huella"]
        self.assertEqual(self.pedir("POST", "/nombre", {"ruta": "1-2", "nombre": "Nano", "huella": nueva})[0], 204)


if __name__ == "__main__":
    unittest.main()
