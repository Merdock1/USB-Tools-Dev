"""H04: many saves at once (the page serves requests in parallel; the console may be open too) lose nothing."""
import json
import os
import subprocess
import sys
import threading
import unittest

from apoyo import Prueba, nucleo

AQUI = os.path.dirname(os.path.abspath(__file__))


class Concurrencia(Prueba):
    def test_hilos(self):
        """40 saves from 40 threads at once: all 40 are in the bank and none fails."""
        errores = []

        def guardar(i):
            try:
                nucleo.guardar_alimentacion("1-%d" % i, "pc")
            except Exception as e:      # noqa: BLE001 -- any failure is what the test looks for
                errores.append(repr(e))
        hilos = [threading.Thread(target=guardar, args=(i,)) for i in range(1, 41)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()
        self.assertEqual(errores, [])
        with open(self.banco(), encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)["alimentacion"]), 40)

    def test_procesos(self):
        """4 programs (like web.py and consola.py open at once) saving 15 times each: 60 notes, none lost."""
        script = (
            "import sys; sys.path.insert(0, %r); import nucleo\n"
            "nucleo.AQUI = %r\n"
            "for i in range(15): nucleo.guardar_alimentacion('%%s-%%d' %% (sys.argv[1], i + 1), 'externa')\n"
        ) % (os.path.dirname(AQUI), self.datos)
        procs = [subprocess.Popen([sys.executable, "-c", script, str(n)], stderr=subprocess.PIPE)
                 for n in range(1, 5)]
        for p in procs:
            _, err = p.communicate(timeout=120)
            self.assertEqual(p.returncode, 0, err.decode(errors="replace"))
        with open(self.banco(), encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)["alimentacion"]), 60)


if __name__ == "__main__":
    unittest.main()
