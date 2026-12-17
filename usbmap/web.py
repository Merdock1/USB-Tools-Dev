#!/usr/bin/env python3
"""
web.py -- USB map "from the PC outwards" as a local web page.

    python3 web.py                  # opens http://127.0.0.1:8766
    python3 web.py --sin-navegador

Read-only (never opens serial ports) and listens only on 127.0.0.1.
"""
import argparse
import json
import queue
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import nucleo

MAX_CUERPO = 16384      # largest save the page sends (bytes); anything bigger is refused


class Estado:
    """Shared server state: the USB watcher, the last snapshot and the open pages waiting for updates."""
    def __init__(self):
        """Creates the watcher and the listener list (one queue per open page)."""
        self.vigia = nucleo.Vigia()
        self.lock = threading.Lock()
        self.oyentes = []
        self.ultima = None
        self.forzar = False
        # State of the reading, shown at the top of the page: "ok", or "error" since "desde" (last good read: "ultimo_ok")
        self.monitor = {"estado": "esperando", "ultimo_ok": "", "desde": "", "error": "", "omitidos": {}}

    def bucle(self, periodo):
        """Every "periodo" seconds reads the USB tree; on changes, sends the new snapshot to every open page.
        A failed read never stops the loop: it is reported and tried again on the next pass."""
        while True:
            self.vuelta()
            time.sleep(periodo)

    def vuelta(self):
        """One pass: reads the USB tree and sends the snapshot if something changed (or the reading broke or came back)."""
        hora = time.strftime("%H:%M:%S")
        try:
            with self.lock:
                eventos = self.vigia.paso()
                foto = self.vigia.foto()
        except Exception as e:      # noqa: BLE001 -- any failure must be shown, not stop the watcher
            texto = "%s: %s" % (type(e).__name__, e)
            nuevo = self.monitor["estado"] != "error" or self.monitor["error"] != texto
            if nuevo:               # the full error goes to the terminal once, not twice a second
                print("usbmap: la lectura de los USB falló (%s); se reintenta" % hora, file=sys.stderr)
                traceback.print_exc()
            if self.monitor["estado"] != "error":
                self.monitor["desde"] = hora
            self.monitor.update(estado="error", error=texto)
            if self.ultima is None:     # it failed from the first read: an empty map, so the page can say why
                self.ultima = {"dispositivos": [], "recientes": [], "historial": [], "nombres_usados": [],
                               "aviso_sistema": ""}
            if nuevo:
                self.enviar(dict(self.ultima, eventos=[], monitor=dict(self.monitor)))
            return
        # "parcial": the tree was read but some device could not be understood (it is left out)
        estado = "parcial" if foto.get("omitidos") else "ok"
        cambio = self.monitor["estado"] != estado or self.monitor.get("omitidos") != foto.get("omitidos")
        if cambio and estado == "parcial":
            print("usbmap: no se pudieron leer: %s" % "; ".join("%s (%s)" % kv for kv in sorted(foto["omitidos"].items())),
                  file=sys.stderr)
        self.monitor.update(estado=estado, ultimo_ok=hora, desde="", error="", omitidos=foto.get("omitidos", {}))
        if eventos or self.ultima is None or self.forzar or cambio:
            self.forzar = False
            foto["eventos"] = [{"tipo": t, "ruta": d["ruta"]} for t, d, _ in eventos]
            foto["monitor"] = dict(self.monitor)
            self.ultima = foto
            self.enviar(foto)

    def enviar(self, foto):
        """Puts a snapshot in the queue of every open page."""
        with self.lock:
            for q in list(self.oyentes):
                q.put(foto)


def manejador(estado):
    """Creates the HTTP request handler class, with access to the shared state."""
    class H(BaseHTTPRequestHandler):
        """Serves the page (GET /), the update stream (GET /eventos) and what is noted from the page (POST)."""
        def log_message(self, *a):
            """Does not log every request to the terminal."""
            pass

        def host_propio(self):
            """True if the request is addressed to this server by its own name (127.0.0.1 or localhost and our port).
            Answers 403 otherwise: a web page whose name was pointed at 127.0.0.1 ("DNS rebinding") arrives
            with its own name in the Host header and gets nothing."""
            puerto = self.server.server_address[1]
            if self.headers.get("Host", "").lower() in ("127.0.0.1:%d" % puerto, "localhost:%d" % puerto):
                return True
            self.send_error(403)
            return False

        def do_GET(self):
            """"/" serves the page; "/eventos" keeps a stream open through which new snapshots arrive (Server-Sent Events)."""
            if not self.host_propio():
                return
            if self.path == "/":
                cuerpo = PAGINA.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)
                return
            if self.path != "/eventos":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            q = queue.Queue()
            with estado.lock:
                estado.oyentes.append(q)
            try:
                if estado.ultima:
                    self._enviar(dict(estado.ultima, eventos=[], monitor=dict(estado.monitor)))
                while True:
                    try:
                        self._enviar(q.get(timeout=15))
                    except queue.Empty:
                        self.wfile.write(b": latido\n\n")
                        self.wfile.flush()
            except OSError:
                pass
            finally:
                with estado.lock:
                    if q in estado.oyentes:
                        estado.oyentes.remove(q)

        def do_POST(self):
            # Only from our own page: the X-Usbmap header forces a browser to ask for permission
            # (CORS) before sending it from another site, and this server never grants it.
            """Saves what is noted from the page: device name, hub power, connector shape/name/order."""
            # The body is read before any answer, even a refusal: closing a connection with unread data
            # makes Windows reset it, and the other side may then never see the answer.
            try:
                largo = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                largo = -1
            if not 0 <= largo <= MAX_CUERPO:
                if MAX_CUERPO < largo <= 1 << 20:
                    self.rfile.read(largo)          # read and dropped, for the same reason
                self.close_connection = True
                self.send_error(413 if largo > MAX_CUERPO else 400)
                return
            cuerpo = self.rfile.read(largo) if largo else b""
            if not self.host_propio():
                return
            if self.path not in ("/alimentacion", "/conector", "/orden", "/nombre") or self.headers.get("X-Usbmap") != "1":
                self.send_error(403)
                return
            try:
                datos = json.loads(cuerpo or b"{}")
                if self.path == "/orden":
                    nucleo.guardar_orden(datos.get("lista"))
                elif self.path == "/nombre":
                    nucleo.guardar_nombre(str(datos.get("ruta", "")), str(datos.get("nombre", "")),
                                          huella=str(datos.get("huella", "")) or None)
                elif self.path == "/alimentacion":
                    nucleo.guardar_alimentacion(str(datos.get("ruta", "")), str(datos.get("valor", "")))
                else:
                    nucleo.guardar_conector(str(datos.get("clave", "")),
                                            forma=datos["forma"] if "forma" in datos else None,
                                            nombre=datos["nombre"] if "nombre" in datos else None)
            except (ValueError, OSError) as e:
                self._error(400, e)
                return
            except Exception as e:      # noqa: BLE001 -- the page must hear about it; the terminal gets the details
                traceback.print_exc()
                self._error(500, e)
                return
            estado.forzar = True
            self.send_response(204)
            self.end_headers()

        def _error(self, codigo, e):
            """Answers a failed save with its reason, so the page can show it: {"codigo": ..., "error": ...}."""
            cuerpo = json.dumps({"codigo": getattr(e, "codigo", ""), "error": str(e)}).encode()
            self.send_response(codigo)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def _enviar(self, obj):
            """Sends a snapshot through the update stream, in Server-Sent Events format."""
            self.wfile.write(("data: " + json.dumps(obj) + "\n\n").encode())
            self.wfile.flush()
    return H


PAGINA = r"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><title>USB map</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root{--fondo:#0f1216;--panel:#171b21;--panel2:#1d222a;--borde:#2a313b;--linea:#3a4250;--texto:#e6e9ee;--suave:#8b93a0;
--avr:#19b5b0;--esp:#f2a33a;--stm32:#3ecf8e;--rp2040:#e5527a;--adaptador:#a98bff;--serie:#d4b45c;--hub:#8b93a0;--otro:#b08968;--pc:#e6e9ee;--libre:#5c6370;--ocupado:#e6e9ee;--h1:#3b82f6;--h2:#6366f1;--h3:#a855f7;--h4:#0ea5e9;--h5:#94a3b8;--p1:#ef4444;--p2:#f97316;--p3:#eab308;--p4:#22c55e;--p5:#14b8a6;--p6:#ec4899;--p7:#d4a373;--aviso:#f2a33a;--rojo:#e5527a;--verde:#3ecf8e}
@media (prefers-color-scheme: light){:root{--fondo:#f4f5f7;--panel:#fff;--panel2:#f7f8fa;--borde:#e1e4e8;--linea:#c9ced6;--texto:#1d2229;--suave:#68707c;--pc:#1d2229;--ocupado:#3a4250;--libre:#b4bac3}}
*{box-sizing:border-box}
body{margin:0;background:var(--fondo);color:var(--texto);font:14px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
header{display:flex;align-items:baseline;gap:16px;padding:20px 28px 6px;flex-wrap:wrap}
h1{font-size:18px;font-weight:600;margin:0}
.sub{color:var(--suave);font-size:12px}
#punto{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--verde);margin-right:6px;vertical-align:middle}
#punto.caido{background:var(--rojo)}
#punto.falla{background:var(--aviso)}
main{display:grid;grid-template-columns:1fr 320px;gap:20px;padding:10px 28px 28px}
@media (max-width:1000px){main{grid-template-columns:1fr}}
#arbol{min-width:0}
.fila{display:flex;align-items:stretch;transition:opacity .35s ease, transform .35s ease}
.fila.entra{opacity:0;transform:translateX(-8px)} .fila.sale{opacity:0}
.guia{width:26px;flex:none;position:relative}
.guia.v::before{content:"";position:absolute;left:12px;top:0;bottom:0;border-left:2px solid var(--linea)}
.guia.t::before,.guia.l::before{content:"";position:absolute;left:12px;top:0;border-left:2px solid var(--linea)}
.guia.t::before{bottom:0} .guia.l::before{height:24px}
.guia.t::after,.guia.l::after{content:"";position:absolute;left:12px;top:24px;width:14px;border-top:2px solid var(--linea)}
.nodo{flex:1;min-width:0;margin:5px 0;background:var(--panel);border:1px solid var(--borde);border-left:4px solid var(--c);
border-radius:10px;padding:8px 12px;cursor:pointer;transition:box-shadow .3s, opacity .3s}
.nodo:hover{border-color:var(--linea);border-left-color:var(--c)}
.nodo.cambio{box-shadow:0 0 0 2px var(--c)}
.nodo.reciente{opacity:.45;border-style:dashed;border-left-style:solid}
.nodo.pc{background:transparent;border:none;padding:4px 0;cursor:default}
.cab{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.ico{width:22px;height:22px;flex:none;color:var(--f,var(--c))}
.tit{font-weight:600;font-size:15px}
.nodo:not(.pc) .tit{cursor:copy;border-radius:4px;padding:0 3px;margin-left:-3px}
.nodo:not(.pc) .tit:hover{background:var(--panel2)}

.etq{font-size:11px;padding:1px 7px;border-radius:9px;background:var(--panel2);color:var(--suave);border:1px solid var(--borde);white-space:nowrap}
.etq.c{color:var(--c);border-color:color-mix(in srgb,var(--c) 45%,transparent);background:color-mix(in srgb,var(--c) 12%,transparent)}
.etq.f{color:var(--f);border-color:color-mix(in srgb,var(--f) 45%,transparent);background:color-mix(in srgb,var(--f) 12%,transparent)}
.ref b{font-size:13px;margin:0 1px 0 6px}
.idioma{margin-left:auto;display:inline-flex;gap:2px}
.idioma button{font:inherit;font-size:11px;padding:2px 8px;border-radius:6px;border:1px solid var(--borde);background:var(--panel2);color:var(--suave);cursor:pointer}
.idioma button.on{background:var(--texto);color:var(--fondo);border-color:var(--texto)}
.etq.rep{color:var(--aviso);border-color:color-mix(in srgb,var(--aviso) 45%,transparent)}
.etq.uso{color:var(--rojo);border-color:color-mix(in srgb,var(--rojo) 45%,transparent)}
.etq.av{color:var(--aviso);border-color:color-mix(in srgb,var(--aviso) 45%,transparent)}
.alim{font-size:11px;color:var(--suave);display:inline-flex;align-items:center;gap:4px}
.alim button{font:inherit;font-size:11px;padding:1px 8px;border-radius:9px;border:1px solid var(--borde);background:var(--panel2);color:var(--suave);cursor:pointer}
.alim button:hover{border-color:var(--linea);color:var(--texto)}
.alim button.on{color:var(--fondo);background:var(--texto);border-color:var(--texto)}
.alim .sc{color:var(--aviso);font-style:normal}
.mover{display:inline-flex;gap:2px}
.mover button{font-size:10px;line-height:1;padding:3px 5px;border-radius:5px;border:1px solid var(--borde);background:var(--panel2);color:var(--suave);cursor:pointer}
.mover button:hover{color:var(--texto);border-color:var(--linea)}
.nombre{margin-top:8px;font-size:12px;color:var(--suave);display:flex;gap:6px;align-items:center}
.nombre input{font:inherit;font-size:12px;padding:3px 8px;border-radius:6px;border:1px solid var(--borde);background:var(--panel2);color:var(--texto);width:220px}
.nombre button{font:inherit;font-size:12px;padding:3px 10px;border-radius:6px;border:1px solid var(--borde);background:var(--panel2);color:var(--texto);cursor:pointer}
.tty{font:600 12px ui-monospace,SFMono-Regular,Menlo,monospace;color:var(--f,var(--c));margin-left:auto}
.det{display:none;margin-top:8px;padding-top:8px;border-top:1px solid var(--borde)}
.nodo.abierto .det{display:block}
dl{display:grid;grid-template-columns:auto 1fr;gap:2px 12px;margin:0;font-size:12px}
dt{color:var(--suave)} dd{margin:0;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;word-break:break-all}
.nota{margin-top:6px;font-size:12px;color:var(--suave);font-style:italic}
aside{background:var(--panel);border:1px solid var(--borde);border-radius:10px;padding:14px 16px;align-self:start;max-height:calc(100vh - 110px);overflow:auto}
aside h2{font-size:12px;font-weight:600;margin:0 0 10px;color:var(--suave);text-transform:uppercase;letter-spacing:.6px}
.ev{display:grid;grid-template-columns:60px 12px 1fr;gap:6px;font-size:12px;padding:4px 0;border-bottom:1px solid var(--borde)}
.ev time{color:var(--suave);font-family:ui-monospace,monospace}
.ev.alta b{color:var(--verde)} .ev.baja b{color:var(--rojo)} .ev.inicio b{color:var(--suave)}
#vacio{color:var(--suave);padding:8px 0 0 30px;font-size:13px}
.copiar{font:inherit;font-size:11px;padding:1px 8px;border-radius:9px;border:1px solid var(--borde);background:var(--panel2);color:var(--suave);cursor:pointer}
.copiar:hover{border-color:var(--linea);color:var(--texto)}
dd{cursor:copy;border-radius:4px} dd:hover{background:var(--panel2);color:var(--c)}
#copiado{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);background:var(--texto);color:var(--fondo);font-size:12px;padding:6px 14px;border-radius:8px;opacity:0;transition:opacity .2s;pointer-events:none;max-width:80vw;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#copiado.ver{opacity:1}
.nombre{position:relative}
.sug{position:absolute;left:52px;top:100%;z-index:20;margin-top:2px;min-width:220px;max-height:190px;overflow:auto;background:var(--panel);border:1px solid var(--linea);border-radius:6px;box-shadow:0 4px 14px rgba(0,0,0,.25)}
.sug div{padding:4px 10px;font-size:12px;cursor:pointer;color:var(--texto)}
.sug div.sel,.sug div:hover{background:var(--panel2);color:var(--c)}

/* Readability: three-line header, state pill, specs in aligned columns colored by USB generation */
:root{--suave:#9aa3b0;--g1:#a8b0bc;--g2:#b4a7ff;--g3:#5aa9ff;--g4:#2dd4bf;--tipo:#d5dae2}
@media (prefers-color-scheme: light){:root{--suave:#5f6773;--g1:#5f6773;--g2:#6d5bd0;--g3:#1d6fd1;--g4:#0f8f80;--tipo:#3a4250}}
header{row-gap:4px;padding:22px 28px 10px}
h1{font-size:20px}
#ayuda{order:5;flex-basis:100%}
#ref{order:6;flex-basis:100%;opacity:.85}
.ref b{font-size:12px}
#estado{display:inline-flex;align-items:center;padding:3px 12px 3px 10px;border-radius:999px;font-size:13px;
 color:var(--verde);background:color-mix(in srgb,var(--verde) 12%,transparent);border:1px solid color-mix(in srgb,var(--verde) 40%,transparent)}
#estado:has(#punto.falla){color:var(--aviso);background:color-mix(in srgb,var(--aviso) 12%,transparent);border-color:color-mix(in srgb,var(--aviso) 40%,transparent)}
#estado:has(#punto.caido){color:var(--rojo);background:color-mix(in srgb,var(--rojo) 12%,transparent);border-color:color-mix(in srgb,var(--rojo) 40%,transparent)}
main{grid-template-columns:minmax(0,1280px) 340px;justify-content:start}
.nodo{container-type:inline-size}
.cab{gap:8px;row-gap:6px}
.nodo{padding:9px 14px}
.lugar{font:500 12px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;color:var(--suave);margin-left:4px}
.etq{font-size:12px;padding:2px 8px;border-radius:6px;border-color:transparent;background:color-mix(in srgb,var(--panel2) 70%,transparent)}
.alim{font-size:12px;gap:6px;margin-left:4px}
.alim button,.copiar,.mover button{border-radius:6px}
.alim button,.mover button{border-color:var(--linea)}
.alim button,.copiar{font-size:12px;padding:2px 10px}
.nodo:has(.mover) .alim{margin-left:auto}
/* specs: type, top speed and current speed, same columns on every card (aligned to the right edge) */
.cab .tty{order:49;margin-left:auto}
.cab .etq.tipo,.cab .etq.mx,.cab .etq.ah,.cab .etq.ma{background:none;border:none;padding:0;font-size:13px;white-space:nowrap}
.cab .etq.tipo{order:50;margin-left:auto;width:130px;color:var(--tipo);font-weight:500}
.cab .tty~.etq.tipo{margin-left:12px}
.cab .etq.mx{order:51;width:250px}
.cab .etq.ah{order:52;width:130px}
.cab .etq.ma{order:53;width:140px}
.cab .etq i{font-style:normal;font-size:11px;text-transform:uppercase;letter-spacing:.5px;color:var(--suave);margin-right:4px}
.cab .etq b{font-weight:600;color:var(--texto);font-variant-numeric:tabular-nums}
.cab .etq.g1 b{color:var(--g1)} .cab .etq.g2 b{color:var(--g2)} .cab .etq.g3 b{color:var(--g3)} .cab .etq.g4 b{color:var(--g4)}
.cab .etq.ah.av,.cab .etq.ah.av b{color:var(--aviso);border:none}
.copiar{order:58;margin-left:14px;opacity:.55;transition:opacity .2s}
.nodo:hover .copiar{opacity:1}
/* warnings (slower than it can, too much current) on their own line, and the card outlined in amber */
.cab:has(.lentoav,.etq.av:not(.ah))::after{content:"";flex-basis:100%;order:59}
.cab .etq.lentoav,.cab .etq.av:not(.ah){order:60;padding:3px 10px;color:var(--aviso);background:color-mix(in srgb,var(--aviso) 12%,transparent);border:1px solid color-mix(in srgb,var(--aviso) 45%,transparent)}
.cab .etq.av:not(.ah)::before{content:"⚠ "}
.nodo:has(.lentoav,.etq.av:not(.ah)){border-color:color-mix(in srgb,var(--aviso) 60%,transparent);border-left-color:var(--c);background:color-mix(in srgb,var(--aviso) 5%,var(--panel))}
/* narrow cards (small window, deep in the tree): the specs follow the name instead of fixed columns */
@container (max-width:1100px){
 .cab .tty,.cab .etq.tipo,.cab .tty~.etq.tipo{margin-left:0}
 .cab .etq.tipo,.cab .etq.mx,.cab .etq.ah,.cab .etq.ma{width:auto;margin-right:10px}
 .copiar{margin-left:auto}
}
aside h2{display:flex;justify-content:space-between}
aside h2 .n{text-transform:none;letter-spacing:0;font-weight:400}
.ev{font-size:13px;padding:5px 0}
.ev time{font-size:12px;font-variant-numeric:tabular-nums}
</style></head><body>
<header><h1 id="titulo"></h1><span class="sub" id="estado"><span id="punto"></span><span id="txt"></span></span>
<span class="idioma"><button data-l="es">ES</button><button data-l="en">EN</button></span>
<span class="sub" id="ayuda"></span><span class="sub ref" id="ref"></span></header>
<div id="copiado"></div>
<main><section id="arbol"></section><aside><h2 id="thist"></h2><div id="hist"></div></aside></main>
<script>
const A=document.getElementById('arbol'),H=document.getElementById('hist');
// Page language: Spanish texts are the keys; EN holds the English version.
const EN={'Mapa USB':'USB map','pide':'draws','consumo':'power','lo que declara consumir lo conectado debajo, y lo que da el puerto de la PC':'what the devices below declare they draw, and what the PC port gives','conectando…':'connecting…','Historial':'History',
 'De la PC para afuera · clic en el nombre para copiarlo · clic en el resto de la tarjeta para ver el detalle · clic en un dato para copiarlo':
 'From the PC outwards · click the name to copy it · click the rest of the card for details · click a value to copy it',
 'máx':'max','ahora':'now','sin dato':'unknown','o más':'or more','más lento de lo que puede':'slower than it can go',
 'controlador USB 2 del hub':"hub's USB 2 controller",'para lo que es USB 2 o 1.1':'for USB 2 or 1.1 devices','velocidad actual en esta PC':'current speed on this PC','velocidad máxima del aparato':'device top speed',
 'Va más lento de lo que puede. Suele ser el puerto o el hub; también puede ser el cable.':'It works slower than it can. Usually the port or the hub; it can also be the cable.',
 'Conector':'Connector','vacío':'empty','en uso':'in use','Hub nivel':'Hub level','Puerto':'Port',
 'en vivo · solo lectura, no abre los puertos':'live · read-only, never opens the ports','sin conexión con web.py':'no connection with web.py',
 'hub':'hub','puerto serie':'serial port','mouse':'mouse','teclado':'keyboard','entrada (HID)':'input (HID)','almacenamiento':'storage','red':'network',
 'conector':'connector','cámara':'camera','audio':'audio','inalámbrico':'wireless','otro':'other',
 'subir':'move up','bajar':'move down','USB-C (lo informa la PC)':'USB-C (reported by the PC)','La PC no informa la forma del conector: elegila vos':'The PC does not report the connector shape: choose it',
 'forma':'shape','corriente':'current','puertos del sistema':'system ports','tipo de conexión':'connection type','velocidad máxima del controlador':'controller max speed',
 'nombre':'name','guardar':'save','p. ej. izquierdo, derecho atrás':'e.g. left, right back',
 'La velocidad real del conector la da el fabricante de la PC; el controlador puede llegar a más.':'The real speed of the connector comes from the PC maker; the controller may support more.',
 'unidad':'unit','alimentación':'power','externa':'external','De dónde toma energía este hub (lo anotás vos; el hub ':'Where this hub takes power from (you note it; the hub ',
 'declara tener fuente propia':'declares its own power supply','declara tomarla del USB':'declares it takes it from USB',
 'lo conectado pide':'devices below draw','y un puerto':'and a','da':'port gives','sin confirmar':'not confirmed',
 'desconectado':'unplugged','El sistema no sabe si este conector es externo':'The system does not know if this connector is external','conector ?':'connector ?',
 'nombre del sistema':'system name','puerto':'port','ruta USB':'USB path','(conector de la PC)':'(PC connector)','fabricante':'manufacturer','producto':'product',
 'serie':'serial','consumo declarado':'declared power','el hub declara':'hub declares','fuente propia (no confiable)':'own power supply (not trusted)','toma energía del USB':'takes power from USB',
 'pide lo conectado debajo':'drawn by devices below','Copia el nombre y todos los datos':'Copies the name and every detail','copiar':'copy',
 'Se reconoce por su serie: el nombre la sigue a cualquier conector.':'Recognized by its serial number: the name follows it to any connector.',
 'No tiene serie única: el nombre queda para este modelo en este conector. Si la movés de lugar, hay que volver a ponérselo.':'No unique serial: the name stays with this model at this location. If you move it, name it again.',
 'Vacío = nombre del sistema.':'Empty = system name.','adaptador':'adapter','serie sin familia':'serial, unknown family',
 'copiado':'copied','(y sus datos)':'(with its details)','no se pudo copiar':'could not copy','nombre guardado':'name saved','no se pudo guardar':'could not save',
 'Esta PC':'This PC','externos':'external','No hay nada conectado en los USB de la PC.':'Nothing is plugged into the PC\'s USB ports.',
 'dispositivos externos':'external devices','nota':'note',
 'la lectura de los USB falla desde':'reading the USB ports fails since','última lectura buena':'last good read','ninguna':'none',
 'banco.local.json está dañado: no se guardó para no perder datos (ver README)':'banco.local.json is damaged: nothing was saved, so nothing is lost (see README)',
 'en ese puerto ahora hay otro dispositivo: no se guardó el nombre':'another device is on that port now: the name was not saved',
 'ya no está conectado: no se guardó':'it is no longer plugged in: nothing was saved','dato inválido':'invalid data','evento':'event','eventos':'events','en vivo':'live','aparato no se pudo leer':'device could not be read','aparatos no se pudieron leer':'devices could not be read',
 'serie repetida':'repeated serial','Otro aparato conectado tiene la misma serie (chips clonados): se reconoce por el lugar.':'Another plugged-in device has the same serial (cloned chips): it is recognized by its location.',
 'Su serie está repetida en otro aparato conectado (chips clonados): el nombre queda para este conector. Si la movés de lugar, hay que volver a ponérselo.':'Its serial is repeated on another plugged-in device (cloned chips): the name stays with this connector. If you move it, name it again.',
 'STM32 en modo carga (HID de WeAct)':'STM32 in bootloader mode (WeAct HID)','STM32 en modo carga (DFU)':'STM32 in bootloader mode (DFU)','RP2040 en modo carga (BOOTSEL)':'RP2040 in bootloader mode (BOOTSEL)'};
let IDIOMA='es';
try{IDIOMA=localStorage.getItem('usbmap_idioma')||((navigator.language||'').toLowerCase().startsWith('es')?'es':'en')}catch(e){IDIOMA=(navigator.language||'').toLowerCase().startsWith('es')?'es':'en'}
const T=s=>IDIOMA==='en'&&EN[s]!==undefined?EN[s]:s;
// Header, legend and language buttons, in the current language.
let MAQUINA='';
function cabecera(){
 document.documentElement.lang=IDIOMA;document.title=titulo.textContent=T('Mapa USB')+(MAQUINA?' '+MAQUINA:'');thist.textContent=T('Historial');
 ayuda.textContent=T('De la PC para afuera · clic en el nombre para copiarlo · clic en el resto de la tarjeta para ver el detalle · clic en un dato para copiarlo');
 const b=v=>`<b style="color:var(--${v})">●</b>`;
 ref.innerHTML=`${T('Conector')} ${b('libre')}${T('vacío')} ${b('ocupado')}${T('en uso')} · ${T('Hub nivel')} ${[1,2,3,4,5].map(n=>b('h'+n)+n).join(' ')} · ${T('Puerto')} ${[1,2,3,4,5,6,7].map(n=>b('p'+n)+n).join(' ')}`;
 document.querySelectorAll('.idioma button').forEach(x=>x.classList.toggle('on',x.dataset.l===IDIOMA));
 if(!txt.textContent||txt.dataset.e==='')txt.textContent=T('conectando…')}
document.querySelectorAll('.idioma button').forEach(x=>x.onclick=()=>{IDIOMA=x.dataset.l;try{localStorage.setItem('usbmap_idioma',IDIOMA)}catch(e){}
 txt.textContent=T(txt.dataset.e||'conectando…');firmas.clear();cabecera();if(ultimaFoto.historial)pintar(ultimaFoto,[]);estadoLectura()});
// State of the USB reading (from web.py): green = live, amber = the reading fails (the map shows the last good one), red = no connection.
let conectado=false;
function estadoLectura(){
 const m=ultimaFoto.monitor;if(!conectado)return;
 if(m&&m.estado==='error'){punto.className='falla';txt.dataset.e='';
  txt.textContent=`${T('la lectura de los USB falla desde')} ${m.desde} · ${T('última lectura buena')} ${m.ultimo_ok||T('ninguna')} · ${m.error}`}
 else if(m&&m.estado==='parcial'){const o=Object.keys(m.omitidos||{});punto.className='falla';txt.dataset.e='';
  txt.textContent=`${T('en vivo')} · ${o.length} ${T(o.length===1?'aparato no se pudo leer':'aparatos no se pudieron leer')} (${o.join(', ')})`;
  txt.title=Object.entries(m.omitidos).map(([r,e])=>r+': '+e).join('\n')}
 else{punto.className='';txt.dataset.e='en vivo · solo lectura, no abre los puertos';txt.textContent=T(txt.dataset.e);txt.title=''}}
const filas=new Map(), firmas=new Map(), abiertos=new Set();
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const ICO={
 pc:'<rect x="3" y="4" width="18" height="12" rx="1.5"/><path d="M8 20h8M12 16v4"/>',
 hub:'<circle cx="12" cy="5" r="2"/><circle cx="5" cy="19" r="2"/><circle cx="12" cy="19" r="2"/><circle cx="19" cy="19" r="2"/><path d="M12 7v10M12 12H5v5M12 12h7v5"/>',
 serie:'<rect x="6" y="6" width="12" height="12" rx="1.5"/><path d="M9 3v3M12 3v3M15 3v3M9 18v3M12 18v3M15 18v3M3 9h3M3 12h3M3 15h3M18 9h3M18 12h3M18 15h3"/>',
 mouse:'<rect x="7" y="3" width="10" height="18" rx="5"/><path d="M12 3v6"/>',
 teclado:'<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h0M10 10h0M14 10h0M18 10h0M7 14h10"/>',
 almacenamiento:'<rect x="4" y="5" width="16" height="14" rx="2"/><path d="M4 14h16M8 17h0"/>',
 conector:'<path d="M8 3h8v6H8zM6 9h12v4a6 6 0 0 1-12 0zM12 19v2"/>',
 red:'<rect x="3" y="8" width="18" height="10" rx="1.5"/><path d="M7 8V5h10v3M7 13h0M11 13h0M15 13h0"/>',
 otro:'<circle cx="12" cy="12" r="8"/><path d="M12 8v5M12 16h0"/>'
};
// SVG icon for the device type.
function icono(t){const p=ICO[t]||(t==='hid'||t==='inalámbrico'?ICO.mouse:ICO.otro);
 return `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${p}</svg>`}
// Link speed as text ("USB 2.0 · 480 Mb/s").
function vel(s,mas){const v=+s;if(!v)return'';const t=v<1000?String(v).replace('.',',')+' Mb/s':(v/1000)+' Gb/s';return t+(mas?' '+T('o más'):'')}
// Top speed with its generation ("USB 3 Gen 2 · 10 Gb/s"): only for the device's top speed, never for the speed it works at now.
function gen(s,mas){const v=+s;if(!v)return T('sin dato');const g=v<=1.5?'USB 1.1 Low Speed':v<=12?'USB 1.1':v<=480?'USB 2.0':v<=5000?'USB 3 Gen 1':v<=10000?'USB 3 Gen 2':'USB 3 Gen 2x2';return g+' · '+vel(s,mas)}
// The two speed tags of a device: top (generation) and now (on this PC); amber when it works slower than it can.
// Color of a speed by USB generation: 1.x grey, 2.0 lilac, 3 Gen 1 blue (like USB 3 port plastics), 10 Gb/s or more teal.
function gcol(v){v=+v||0;return !v?'':v<=12?'g1':v<=480?'g2':v<10000?'g3':'g4'}
// Power: what the device declares; on a hub, what hangs below it and what its PC port gives.
function etqMa(d){if(d.reciente)return[];
 if(d.tipo==='hub')return[`<span class="etq ma" title="${T('lo que declara consumir lo conectado debajo, y lo que da el puerto de la PC')}"><i>${T('pide')}</i> <b>${d.consumo_debajo||0}${d.alimentacion!=='externa'&&d.limite_puerto?' / '+d.limite_puerto:''} mA</b></span>`];
 const m=parseInt(d.consumo,10);
 return[`<span class="etq ma" title="${T('consumo declarado')}"><i>${T('consumo')}</i> <b>${isNaN(m)?T('sin dato'):m+' mA'}</b></span>`]}
function etqVel(d){if(!d.velocidad&&!d.velocidad_maxima)return[];
 const lento=T('Va más lento de lo que puede. Suele ser el puerto o el hub; también puede ser el cable.');
 return[`<span class="etq mx ${gcol(d.velocidad_maxima)}" title="${T('velocidad máxima del aparato')}"><i>${T('máx')}</i> <b>${esc(gen(d.velocidad_maxima,d.velocidad_maxima_mas))}</b></span>`,
  `<span class="etq ah ${gcol(d.velocidad)}${d.lento?' av':''}" title="${d.lento?lento:T('velocidad actual en esta PC')}"><i>${T('ahora')}</i> <b>${esc(vel(d.velocidad,d.velocidad_mas)||T('sin dato'))}</b></span>`].concat(d.lento?[`<span class="etq lentoav">⚠ ${lento}</span>`]:[])}
const NOMBRE_TIPO={hub:'hub',serie:'puerto serie',mouse:'mouse',teclado:'teclado',hid:'entrada (HID)',almacenamiento:'almacenamiento',red:'red',conector:'conector','cámara':'cámara',audio:'audio','inalámbrico':'inalámbrico',otro:'otro'};
const TIPO=t=>T(NOMBRE_TIPO[t]||t);
// Sends what is noted on the page to web.py. The X-Usbmap header keeps other sites from doing it.
function post(url,obj){return fetch(url,{method:'POST',headers:{'Content-Type':'application/json','X-Usbmap':'1'},body:JSON.stringify(obj)})}
// Saves through post() and tells the owner when web.py refused it, with the reason it gave.
const MOTIVO={banco_danado:'banco.local.json está dañado: no se guardó para no perder datos (ver README)',
 otro_dispositivo:'en ese puerto ahora hay otro dispositivo: no se guardó el nombre',no_conectado:'ya no está conectado: no se guardó',invalido:'dato inválido'};
function guardar(url,obj,bien){
 return post(url,obj).then(async r=>{
  if(r.ok){if(bien)avisar(T(bien));return true}
  let j={};try{j=await r.json()}catch(e){}
  avisar(T('no se pudo guardar')+(j.codigo&&MOTIVO[j.codigo]?': '+T(MOTIVO[j.codigo]):j.error?': '+j.error:''),6000);return false},
  ()=>{avisar(T('no se pudo guardar')+': '+T('sin conexión con web.py'),6000);return false})}
// Card of a PC connector: shape, order, name and maximum speed.
function cuerpoConector(d){
 const clave=d.ruta.slice(4), num=clave.replace(/^usb(\d+)-port/,'$1.');
 const tit=d.nombre||(T('Conector')+' '+clave.replace('usb','').replace('-port','-'));
 const mover=`<span class="mover"><button data-m="-1" title="${T('subir')}">▲</button><button data-m="1" title="${T('bajar')}">▼</button></span>`;
 const forma=d.forma_auto?mover+`<span class="etq c">${T('USB-C (lo informa la PC)')}</span>`:
  mover+`<span class="alim" title="${T('La PC no informa la forma del conector: elegila vos')}">${T('forma')} <button data-f="A" class="${d.forma==='A'?'on':''}">USB-A</button><button data-f="C" class="${d.forma==='C'?'on':''}">USB-C</button></span>`;
 const et=[forma,`<span class="etq">${d.usb3?'USB 2.0 + USB 3':'USB 2.0'}</span>`];
 if(d.typec_modo)et.push(`<span class="etq">${T('corriente')}: ${esc(d.typec_modo)}</span>`);
 if(!d.ocupado)et.push(`<span class="etq">${T('vacío')}</span>`);
 const dl=[[T('puertos del sistema'),d.puertos.join(' + ')],[T('tipo de conexión'),d.tipo_conexion],[T('velocidad máxima del controlador'),!d.velocidad_max?'':d.velocidad_max>=1000?(d.velocidad_max/1000)+' Gb/s':d.velocidad_max+' Mb/s']].filter(x=>x[1]);
 return `<div class="cab">${icono('conector')}<span class="tit">${esc(tit)}</span>${et.join('')}</div>
  <div class="det"><dl>${dl.map(([a,b])=>`<dt>${a}</dt><dd>${esc(b)}</dd>`).join('')}</dl>
  <div class="nombre">${T('nombre')} <input maxlength="40" placeholder="${T('p. ej. izquierdo, derecho atrás')}" value="${esc(d.nombre)}"><button>${T('guardar')}</button></div>
  <div class="nota">${T('La velocidad real del conector la da el fabricante de la PC; el controlador puede llegar a más.')}</div></div>`;
}
// Serial port name: /dev/ttyUSB0 on Linux, COM3 on Windows.
function pto(t){return /^COM\d+$/.test(t)?t:'/dev/'+t}
// Current label: name + where it is plugged in (1-4.4.4 -> 1444). Not stored: it changes if the device moves.
function lugar(d){const p=String(d.ruta_usb||d.ruta).split(/[-.]/);return p.some(x=>x.length>1)?p.join('.'):p.join('')}
// Card of a device: title, tags, serial port, details and name field.
function cuerpo(d){
 if(d.tipo==='conector')return cuerpoConector(d);
 const tit=d.nombre||d.nombre_sistema||d.producto||d.chip||d.vidpid;
 const et=[];
 if(d.unidad)et.push(`<span class="etq c">${T('unidad')} ${esc(d.unidad)}</span>`);
 et.push(`<span class="etq tipo">${esc(TIPO(d.tipo))}</span>`);
 if(FAMILIAS.includes(d.familia))et.push(`<span class="etq f">${esc(T(NOMBRE_FAMILIA[d.familia]))}</span>`);
 if(d.chip&&d.chip!==tit)et.push(`<span class="etq">${esc(T(d.chip))}</span>`);
 et.push(...etqVel(d),...etqMa(d));
 if(d.tipo==='hub'&&!d.reciente)et.push(`<span class="alim" title="${T('De dónde toma energía este hub (lo anotás vos; el hub ')}${T(d.autoalimentado?'declara tener fuente propia':'declara tomarla del USB')})">${T('alimentación')}
   <button data-v="pc" class="${d.alimentacion==='pc'?'on':''}">PC</button><button data-v="externa" class="${d.alimentacion==='externa'?'on':''}">${T('externa')}</button>${d.alimentacion?'':`<i class="sc">${T('sin confirmar')}</i>`}</span>`);
 if(d.serie_repetida)et.push(`<span class="etq rep" title="${T('Otro aparato conectado tiene la misma serie (chips clonados): se reconoce por el lugar.')}">${T('serie repetida')}</span>`);
 if(d.uso&&d.uso.length)et.push(`<span class="etq uso">${T('en uso')}: ${esc(d.uso.map(u=>u.comando).join(', '))}</span>`);
 if(d.aviso)et.push(`<span class="etq av">${esc(T('lo conectado pide')+' '+d.consumo_debajo+' mA '+T('y un puerto')+' '+(d.limite_puerto>500?'USB 3':'USB 2.0')+' '+T('da')+' '+d.limite_puerto+' mA')}</span>`);
 if(d.desde)et.push(`<span class="etq">${T('desconectado')} ${esc(d.desde)}</span>`);
 if(d.removable==='unknown'&&d.padre==='pc')et.push(`<span class="etq" title="${T('El sistema no sabe si este conector es externo')}">${T('conector ?')}</span>`);
 const tty=d.ttys&&d.ttys.length?`<span class="tty">${d.ttys.map(t=>esc(pto(t))).join(' ')}</span>`:'';
 const dl=[[T('nombre del sistema'),d.nombre&&d.nombre!==d.nombre_sistema?d.nombre_sistema:''],
  [T('puerto'),(d.ttys||[]).map(pto).join(' ')],[T('unidad'),d.unidad],
  [T('ruta USB'),(d.ruta_usb||d.ruta)+(d.conector?' '+T('(conector de la PC)'):'')],['VID:PID',d.vidpid],[T('fabricante'),d.fabricante],[T('producto'),d.producto],
  [T('serie'),d.serie],['drivers',(d.drivers||[]).join(', ')],[T('velocidad máxima del aparato'),d.velocidad||d.velocidad_maxima?gen(d.velocidad_maxima,d.velocidad_maxima_mas):''],[T('velocidad actual en esta PC'),d.velocidad||d.velocidad_maxima?(vel(d.velocidad,d.velocidad_mas)||T('sin dato'))+(d.lento?' · '+T('más lento de lo que puede'):''):''],[T('controlador USB 2 del hub'),d.velocidad_usb2?T('máx')+' '+gen(d.velocidad_usb2_maxima)+' · '+T('ahora')+' '+vel(d.velocidad_usb2)+' · '+T('para lo que es USB 2 o 1.1'):''],[T('consumo declarado'),d.consumo],[T('el hub declara'),d.tipo==='hub'?T(d.autoalimentado?'fuente propia (no confiable)':'toma energía del USB'):''],[T('pide lo conectado debajo'),d.tipo==='hub'&&d.consumo_debajo?d.consumo_debajo+' mA':''],['by-id',(d.byid||[]).join('  ')],
  [T('en uso'),(d.uso||[]).map(u=>u.tty+': '+u.comando+' (pid '+u.pid+')').join(', ')]].filter(x=>x[1]);
 return `<div class="cab">${icono(d.tipo)}<span class="tit">${esc(String(tit).trim())}<span class="lugar">-${esc(lugar(d))}</span></span>${et.join('')}${tty}<button class="copiar" title="${T('Copia el nombre y todos los datos')}">${T('copiar')}</button></div>
  <div class="det"><dl>${dl.map(([a,b])=>`<dt>${a}</dt><dd>${esc(b)}</dd>`).join('')}</dl>${d.nota?`<div class="nota">${esc(d.nota)}</div>`:''}
  ${d.reciente?'':`<div class="nombre">${T('nombre')} <input maxlength="40" autocomplete="off" placeholder="${esc(d.nombre_sistema)}" value="${esc(d.nombre_usuario)}"><button>${T('guardar')}</button></div>
  <div class="nota">${T(d.por_serie?'Se reconoce por su serie: el nombre la sigue a cualquier conector.':d.serie_repetida?'Su serie está repetida en otro aparato conectado (chips clonados): el nombre queda para este conector. Si la movés de lugar, hay que volver a ponérselo.':'No tiene serie única: el nombre queda para este modelo en este conector. Si la movés de lugar, hay que volver a ponérselo.')} ${T('Vacío = nombre del sistema.')}</div>`}</div>`;
}
// Orders the list as a tree (parent before children) and computes the tree guide lines.
function orden(lista){
 const hijos=new Map();lista.forEach(d=>{const p=hijos.get(d.padre)||[];p.push(d);hijos.set(d.padre,p)});
 for(const v of hijos.values())v.sort((a,b)=>((a.orden??0)-(b.orden??0))||a.ruta.localeCompare(b.ruta,undefined,{numeric:true}));
 const out=[];
 (function rec(p,guias){const h=hijos.get(p)||[];h.forEach((d,i)=>{const ult=i===h.length-1;out.push({d,guias:[...guias,ult?'l':'t']});rec(d.ruta,[...guias,ult?'':'v'])})})('pc',[]);
 return out;
}
const FAMILIAS=['avr','esp','stm32','rp2040','adaptador','serie'];
const NOMBRE_FAMILIA={avr:'AVR',esp:'ESP',stm32:'STM32',rp2040:'RP2040',adaptador:'adaptador',serie:'serie sin familia'};
// Border color follows the wiring. PC connector: empty or in use. Hub: by level (1 = plugged into the PC).
// Everything else: by the port number it is plugged into (1 to 7; hubs with more ports start over).
function color(d){
 const r=String(d.ruta_usb||d.ruta);
 if(d.tipo==='conector')return d.ocupado?'ocupado':'libre';
 if(d.tipo==='hub')return 'h'+Math.min((r.split('.').length),5);
 const n=+r.split(/[-.]/).pop()||1;return 'p'+(((n-1)%7)+1)}
// Family that colors the icon and the tag (empty for hubs and connectors).
function familia(d){return FAMILIAS.includes(d.familia)?d.familia:(d.tipo==='hub'||d.tipo==='conector'?'':'otro')}
let ultimaFoto={dispositivos:[]};
// Own suggestion list for the name field (works in any browser).
function sugerencias(inp,guardar){
 let caja=null,sel=-1,items=[];
 const cerrar=()=>{if(caja){caja.remove();caja=null}sel=-1};
 const marcar=()=>{if(caja)[...caja.children].forEach((x,i)=>x.classList.toggle('sel',i===sel))};
 const elegir=t=>{inp.value=t;cerrar();inp.focus()};
 const abrir=()=>{
  const q=inp.value.trim().toLowerCase();
  items=(ultimaFoto.nombres_usados||[]).filter(n=>n.toLowerCase().includes(q)&&n!==inp.value).slice(0,12);
  cerrar(); if(!items.length)return;
  caja=document.createElement('div');caja.className='sug';
  items.forEach(t=>{const o=document.createElement('div');o.textContent=t;
   o.onmousedown=e=>{e.preventDefault();e.stopPropagation();elegir(t)};caja.appendChild(o)});
  inp.parentNode.appendChild(caja)};
 inp.addEventListener('input',abrir);inp.addEventListener('focus',abrir);
 inp.addEventListener('blur',()=>setTimeout(cerrar,120));
 inp.onkeydown=e=>{
  if(caja&&e.key==='ArrowDown'){e.preventDefault();sel=Math.min(sel+1,items.length-1);marcar();return}
  if(caja&&e.key==='ArrowUp'){e.preventDefault();sel=Math.max(sel-1,0);marcar();return}
  if(e.key==='Escape'){cerrar();return}
  if(e.key==='Enter'){if(caja&&sel>=0){e.preventDefault();elegir(items[sel]);return}cerrar();guardar(e)}};
}
const C=document.getElementById('copiado');let tC;
// Short notice at the bottom of the screen (e.g. "copiado: …").
function avisar(t,ms){C.textContent=t;C.classList.add('ver');clearTimeout(tC);tC=setTimeout(()=>C.classList.remove('ver'),ms||1400)}
// Copies text to the clipboard; falls back to the old method if the browser refuses.
function copiar(t){
 const ok=()=>avisar(T('copiado')+': '+t.split('\n')[0]+(t.includes('\n')?' '+T('(y sus datos)'):''));
 if(navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(t).then(ok,()=>viejo(t,ok))}else viejo(t,ok)}
// Copies through a hidden text field (for browsers without clipboard access).
function viejo(t,ok){const a=document.createElement('textarea');a.value=t;a.style.position='fixed';a.style.opacity='0';
 document.body.appendChild(a);a.select();try{document.execCommand('copy')?ok():avisar(T('no se pudo copiar'))}catch(e){avisar(T('no se pudo copiar'))}a.remove()}
// A card is not redrawn while its name is being typed (focus in the field, or text typed and not saved):
// that would wipe what is being written. Buttons do not count, so a click shows its result right away.
function editando(f){const a=document.activeElement;
 return !!(a&&f.contains(a)&&a.matches('input,textarea'))||!!f.querySelector('input[data-sucio]')}
// Draws the received snapshot. Only redraws the cards that changed, so nothing flickers.
function pintar(foto,eventos){
 if((foto.maquina||'')!==MAQUINA){MAQUINA=foto.maquina||'';cabecera()}
 ultimaFoto=foto;
 thist.innerHTML=T('Historial')+`<span class="n">${foto.historial.length} ${T(foto.historial.length===1?'evento':'eventos')}</span>`;

 const lista=foto.dispositivos.concat(foto.recientes.map(r=>Object.assign({},r,{reciente:true})));
 const ruta=new Set(lista.map(d=>d.ruta));
 const plan=[{d:{ruta:'pc',tipo:'pc'},guias:[]}].concat(orden(lista));
 const nuevos=new Set((eventos||[]).filter(e=>e.tipo==='alta').map(e=>e.ruta));
 const cambiados=new Set((eventos||[]).filter(e=>e.tipo==='cambio').map(e=>e.ruta));
 let pos=0;
 plan.forEach(({d,guias})=>{
  let f=filas.get(d.ruta);
  const firma=JSON.stringify([d,guias,d.tipo==='pc'?foto.dispositivos.length:0]);
  if(!f){f=document.createElement('div');f.className='fila'+(nuevos.has(d.ruta)?' entra':'');filas.set(d.ruta,f);
   if(nuevos.has(d.ruta))requestAnimationFrame(()=>requestAnimationFrame(()=>f.classList.remove('entra')))}
  if(firmas.get(d.ruta)!==firma&&!editando(f)){
   firmas.set(d.ruta,firma);
   if(d.tipo==='pc'){f.innerHTML=`<div class="nodo pc" style="--c:var(--pc)"><div class="cab">${icono('pc')}<span class="tit">${T('Esta PC')}</span><span class="etq">${foto.dispositivos.filter(x=>x.tipo!=='conector').length} ${T('externos')}</span></div></div>`}
   else{f.innerHTML=guias.map(g=>`<div class="guia ${g}"></div>`).join('')+`<div class="nodo${d.reciente?' reciente':''}${abiertos.has(d.ruta)?' abierto':''}" style="--c:var(--${color(d)})${familia(d)?`;--f:var(--${familia(d)})`:''}">${cuerpo(d)}</div>`;
    f.querySelectorAll('.alim button[data-v]').forEach(b=>b.onclick=e=>{e.stopPropagation();
      guardar('/alimentacion',{ruta:d.ruta,valor:b.classList.contains('on')?'':b.dataset.v})});
    f.querySelectorAll('.alim button[data-f]').forEach(b=>b.onclick=e=>{e.stopPropagation();
      guardar('/conector',{clave:d.ruta.slice(4),forma:b.classList.contains('on')?'':b.dataset.f})});
    f.querySelectorAll('.mover button').forEach(b=>b.onclick=e=>{e.stopPropagation();
      const cs=ultimaFoto.dispositivos.filter(x=>x.tipo==='conector').sort((a,b)=>a.orden-b.orden).map(x=>x.ruta.slice(4));
      const i=cs.indexOf(d.ruta.slice(4)),j=i+(+b.dataset.m);if(j<0||j>=cs.length)return;[cs[i],cs[j]]=[cs[j],cs[i]];guardar('/orden',{lista:cs})});
    const ni=f.querySelector('.nombre input'),nb=f.querySelector('.nombre button');
    if(ni){ni.onclick=e=>e.stopPropagation();
      // typed and not saved yet: the card waits; once saved (or left untouched) it catches up with what changed
      ni.addEventListener('input',()=>{ni.dataset.sucio='1'});
      ni.addEventListener('blur',()=>setTimeout(()=>pintar(ultimaFoto,[]),200));
      const g=e=>{e.stopPropagation();
      (d.tipo==='conector'?guardar('/conector',{clave:d.ruta.slice(4),nombre:ni.value},'nombre guardado')
        :guardar('/nombre',{ruta:d.ruta,nombre:ni.value,huella:d.huella},'nombre guardado'))
       .then(ok=>{if(ok){delete ni.dataset.sucio;setTimeout(()=>pintar(ultimaFoto,[]),300)}})};
      nb.onclick=g;if(d.tipo==='conector')ni.onkeydown=e=>{if(e.key==='Enter')g(e)};else sugerencias(ni,g)}
    f.querySelectorAll('dd').forEach(x=>x.onclick=e=>{e.stopPropagation();copiar(x.textContent)});
    const tt=f.querySelector('.tit');if(tt)tt.onclick=e=>{e.stopPropagation();copiar(tt.textContent)};
    const cb=f.querySelector('.copiar');
    if(cb)cb.onclick=e=>{e.stopPropagation();const n=f.querySelector('.nodo');
      copiar(n.querySelector('.tit').textContent+'\n'+[...n.querySelectorAll('dt')].map(t=>t.textContent+': '+t.nextElementSibling.textContent).join('\n')+(d.nota?'\n'+T('nota')+': '+d.nota:''))};
    f.querySelector('.nodo').onclick=e=>{e.currentTarget.classList.toggle('abierto');e.currentTarget.classList.contains('abierto')?abiertos.add(d.ruta):abiertos.delete(d.ruta)};
    if(cambiados.has(d.ruta)){const n=f.querySelector('.nodo');n.classList.add('cambio');setTimeout(()=>n.classList.remove('cambio'),900)}}
  }
  if(A.children[pos]!==f)A.insertBefore(f,A.children[pos]||null);
  pos++;
 });
 for(const [r,f] of filas){if(r!=='pc'&&!ruta.has(r)){filas.delete(r);firmas.delete(r);f.classList.add('sale');setTimeout(()=>f.remove(),350)}}
 let v=document.getElementById('vacio');
 if(!foto.dispositivos.length&&!foto.recientes.length){if(!v){v=document.createElement('div');v.id='vacio';}v.textContent=foto.aviso_sistema||T('No hay nada conectado en los USB de la PC.');A.appendChild(v)}else if(v)v.remove();
 H.innerHTML=foto.historial.slice().reverse().map(h=>`<div class="ev ${h[1]}"><time>${esc(h[0])}</time><b>${h[1]==='alta'?'+':h[1]==='baja'?'−':'·'}</b><span>${esc(h[1]==='inicio'?h[2].replace('dispositivos externos',T('dispositivos externos')):h[2])}</span></div>`).join('');
}
const es=new EventSource('/eventos');
es.onopen=()=>{conectado=true;punto.className='';txt.dataset.e='en vivo · solo lectura, no abre los puertos';txt.textContent=T(txt.dataset.e);estadoLectura()};
es.onerror=()=>{conectado=false;punto.className='caido';txt.dataset.e='sin conexión con web.py';txt.textContent=T(txt.dataset.e)};
cabecera();
es.onmessage=m=>{const f=JSON.parse(m.data);pintar(f,f.eventos);estadoLectura()};
</script></body></html>"""


def main():
    """Reads the options, starts the watcher in the background and the server on 127.0.0.1."""
    ap = argparse.ArgumentParser(description="Mapa USB de la PC para afuera (solo lectura)")
    ap.add_argument("--puerto", type=int, default=8766)
    ap.add_argument("--periodo", type=float, default=0.5)
    ap.add_argument("--sin-navegador", action="store_true")
    ap.add_argument("--raiz", default="/", help=argparse.SUPPRESS)
    a = ap.parse_args()
    nucleo.RAIZ = a.raiz
    estado = Estado()
    threading.Thread(target=estado.bucle, args=(a.periodo,), daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", a.puerto), manejador(estado))
    srv.daemon_threads = True
    url = "http://127.0.0.1:%d" % a.puerto
    print("Mapa USB: %s  (Ctrl+C para salir)" % url)
    if not a.sin_navegador:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
