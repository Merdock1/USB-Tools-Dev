#!/usr/bin/env python3
"""
usbmon.py -- monitor de puertos USB serie del banco, en una página web local.

    python3 usbmon.py            # abre http://127.0.0.1:8765 en el navegador
    python3 usbmon.py --puerto 9000 --sin-navegador

Solo mira: no abre ningún puerto serie (abrir un puerto puede reiniciar un Arduino o
meter ruido en una prueba). Lee /dev/serial/by-id, /sys y /proc cada medio segundo y
manda a la página solo lo que cambió. Escucha únicamente en 127.0.0.1.

Solo biblioteca estándar de Python 3. Las placas conocidas se nombran con placas.json,
que está al lado de este archivo (se edita a mano).
"""
import argparse
import json
import os
import queue
import re
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = "/"  # --raiz permite probar con un árbol falso


def ruta(*p):
    return os.path.join(RAIZ, *[x.lstrip("/") for x in p])


def leer(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def cargar_placas():
    try:
        with open(os.path.join(AQUI, "placas.json")) as f:
            return json.load(f).get("placas", [])
    except (OSError, ValueError):
        return []


CHIPS = {
    ("1a86", "7523"): "CH340", ("1a86", "55d4"): "CH9102", ("1a86", "55d3"): "CH343",
    ("10c4", "ea60"): "CP2102", ("0403", "6001"): "FTDI FT232R", ("0403", "6015"): "FTDI FT231X",
    ("2341", "0042"): "Arduino Mega (16U2)", ("2341", "0043"): "Arduino Uno (16U2)",
    ("0483", "5740"): "STM32 CDC", ("2e8a", "000a"): "RP2040 CDC", ("2e8a", "0003"): "RP2040 boot",
    ("303a", "1001"): "ESP32-S3 USB",
}


def enmascarar(texto, serie):
    if serie and len(serie) > 4 and serie in texto:
        return texto.replace(serie, "…" + serie[-4:])
    return texto


def usb_de(tty):
    """Sube por /sys desde el tty hasta el dispositivo USB (el que tiene idVendor)."""
    dev = ruta("sys/class/tty", tty, "device")
    if not os.path.exists(dev):
        return None, ""
    real = os.path.realpath(dev)
    driver = os.path.basename(os.path.realpath(os.path.join(real, "driver"))) if os.path.exists(os.path.join(real, "driver")) else ""
    d = real
    for _ in range(6):
        if os.path.exists(os.path.join(d, "idVendor")):
            return d, driver
        d = os.path.dirname(d)
    return None, driver


def quien_lo_usa():
    """{tty: [(pid, comando)]} para los procesos que este usuario puede ver."""
    uso = {}
    proc = ruta("proc")
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return uso
    for pid in pids:
        fd_dir = os.path.join(proc, pid, "fd")
        try:
            fds = os.listdir(fd_dir)
        except OSError:
            continue
        for fd in fds:
            try:
                destino = os.readlink(os.path.join(fd_dir, fd))
            except OSError:
                continue
            m = re.match(r"^/dev/(tty(?:USB|ACM)\d+)$", destino)
            if m:
                comando = leer(os.path.join(proc, pid, "comm")) or "?"
                uso.setdefault(m.group(1), [])
                if (int(pid), comando) not in uso[m.group(1)]:
                    uso[m.group(1)].append((int(pid), comando))
    return uso


def familia(nombre_placa, chip):
    t = (nombre_placa + " " + chip).lower()
    for clave, fam in (("rs-485", "adaptador"), ("rs485", "adaptador"), ("adaptador", "adaptador"),
                       ("nano", "avr"), ("mega", "avr"), ("uno", "avr"), ("arduino", "avr"),
                       ("esp", "esp"), ("stm32", "stm32"), ("f411", "stm32"), ("rp2040", "rp2040")):
        if clave in t:
            return fam
    return "otro"


def escanear():
    placas = cargar_placas()
    uso = quien_lo_usa()
    vistos = {}
    byid_dir = ruta("dev/serial/by-id")
    enlaces = {}
    try:
        for nombre in os.listdir(byid_dir):
            tty = os.path.basename(os.path.realpath(os.path.join(byid_dir, nombre)))
            enlaces[tty] = nombre
    except OSError:
        pass
    try:
        ttys = sorted(t for t in os.listdir(ruta("sys/class/tty")) if re.match(r"^tty(USB|ACM)\d+$", t))
    except OSError:
        ttys = []
    for tty in ttys:
        usb, driver = usb_de(tty)
        if usb is None:
            continue
        vid, pid = leer(os.path.join(usb, "idVendor")), leer(os.path.join(usb, "idProduct"))
        serie = leer(os.path.join(usb, "serial"))
        byid = enlaces.get(tty, "")
        placa, unidad, nota = "", "", ""
        for p in placas:
            if p.get("busca") and p["busca"] in byid:
                placa, unidad, nota = p.get("placa", ""), str(p.get("unidad", "")), p.get("nota", "")
                break
        chip = CHIPS.get((vid, pid), "")
        lat = leer(ruta("sys/bus/usb-serial/devices", tty, "latency_timer"))
        clave = byid or ("%s:%s:%s" % (vid, pid, os.path.basename(usb)))
        vistos[clave] = {
            "clave": clave,
            "tty": tty,
            "byid": enmascarar(byid, serie) if byid else "(sin by-id)",
            "vidpid": "%s:%s" % (vid, pid),
            "chip": chip or (leer(os.path.join(usb, "product")) or "desconocido"),
            "fabricante": leer(os.path.join(usb, "manufacturer")),
            "producto": leer(os.path.join(usb, "product")),
            "serie": ("…" + serie[-4:]) if len(serie) > 4 else serie,
            "driver": driver,
            "latencia": lat,
            "puerto_usb": os.path.basename(usb),
            "placa": placa,
            "unidad": unidad,
            "nota": nota,
            "familia": familia(placa, chip),
            "uso": [{"pid": a, "comando": b} for a, b in uso.get(tty, [])],
        }
    return vistos


class Estado:
    def __init__(self):
        self.lock = threading.Lock()
        self.puertos = {}
        self.historial = []  # [(hora, tipo, texto)]
        self.oyentes = []

    def publicar(self, evento):
        with self.lock:
            for q in list(self.oyentes):
                q.put(evento)

    def foto(self):
        with self.lock:
            return {"tipo": "foto", "puertos": list(self.puertos.values()), "historial": self.historial[-60:]}


def vigilar(estado, periodo):
    primero = True
    while True:
        nuevo = escanear()
        with estado.lock:
            viejo = estado.puertos
        ahora = time.strftime("%H:%M:%S")
        for clave in nuevo.keys() - viejo.keys():
            p = nuevo[clave]
            if not primero:
                h = (ahora, "alta", "%s  %s  %s" % (p["placa"] or p["chip"], p["tty"], p["byid"]))
                estado.historial.append(h)
                estado.publicar({"tipo": "alta", "puerto": p, "historial": h})
        for clave in viejo.keys() - nuevo.keys():
            p = viejo[clave]
            h = (ahora, "baja", "%s  %s  %s" % (p["placa"] or p["chip"], p["tty"], p["byid"]))
            estado.historial.append(h)
            estado.publicar({"tipo": "baja", "clave": clave, "historial": h})
        for clave in nuevo.keys() & viejo.keys():
            if nuevo[clave] != viejo[clave]:
                estado.publicar({"tipo": "cambio", "puerto": nuevo[clave]})
        with estado.lock:
            estado.puertos = nuevo
            del estado.historial[:-200]
        primero = False
        time.sleep(periodo)


def manejador(estado):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/":
                cuerpo = PAGINA.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)
            elif self.path == "/eventos":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                q = queue.Queue()
                with estado.lock:
                    estado.oyentes.append(q)
                try:
                    self._enviar(estado.foto())
                    while True:
                        try:
                            self._enviar(q.get(timeout=15))
                        except queue.Empty:
                            self.wfile.write(b": latido\n\n")
                            self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    with estado.lock:
                        if q in estado.oyentes:
                            estado.oyentes.remove(q)
            else:
                self.send_error(404)

        def _enviar(self, obj):
            self.wfile.write(("data: " + json.dumps(obj) + "\n\n").encode())
            self.wfile.flush()
    return H


PAGINA = r"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<title>Banco · puertos USB</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root{--fondo:#0f1216;--panel:#171b21;--borde:#262c35;--texto:#e6e9ee;--suave:#8b93a0;
--avr:#4f9dff;--esp:#f2a33a;--stm32:#3ecf8e;--rp2040:#e5527a;--adaptador:#a98bff;--otro:#8b93a0}
@media (prefers-color-scheme: light){:root{--fondo:#f4f5f7;--panel:#fff;--borde:#e1e4e8;--texto:#1d2229;--suave:#68707c}}
*{box-sizing:border-box}
body{margin:0;background:var(--fondo);color:var(--texto);font:14px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
header{display:flex;align-items:baseline;gap:16px;padding:20px 28px 8px}
h1{font-size:18px;font-weight:600;margin:0;letter-spacing:.2px}
#estado{color:var(--suave);font-size:12px}
#punto{display:inline-block;width:8px;height:8px;border-radius:50%;background:#3ecf8e;margin-right:6px;vertical-align:middle}
#punto.caido{background:#e5527a}
main{display:grid;grid-template-columns:1fr 300px;gap:20px;padding:12px 28px 28px}
@media (max-width:900px){main{grid-template-columns:1fr}}
#tarjetas{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px;align-content:start}
.t{background:var(--panel);border:1px solid var(--borde);border-left:4px solid var(--c);border-radius:10px;padding:14px 16px;
transition:opacity .35s ease, transform .35s ease, border-color .3s}
.t.entra{opacity:0;transform:translateY(6px)} .t.sale{opacity:0;transform:scale(.97)}
.t.cambio{box-shadow:0 0 0 2px var(--c) inset}
.fila1{display:flex;justify-content:space-between;align-items:baseline;gap:8px}
.placa{font-size:16px;font-weight:600}
.tty{font:600 13px ui-monospace,SFMono-Regular,Menlo,monospace;color:var(--c)}
.chip{color:var(--suave);font-size:12px;margin-top:2px}
.unidad{display:inline-block;font-size:11px;padding:1px 7px;border-radius:9px;background:color-mix(in srgb,var(--c) 18%,transparent);color:var(--c);margin-left:6px;vertical-align:2px}
dl{display:grid;grid-template-columns:auto 1fr;gap:3px 10px;margin:10px 0 0;font-size:12px}
dt{color:var(--suave)} dd{margin:0;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;word-break:break-all}
.uso{margin-top:10px;font-size:12px;padding:6px 8px;border-radius:6px;background:color-mix(in srgb,#e5527a 14%,transparent);color:#e5527a}
.libre{margin-top:10px;font-size:12px;color:var(--suave)}
.nota{margin-top:6px;font-size:12px;color:var(--suave);font-style:italic}
aside{background:var(--panel);border:1px solid var(--borde);border-radius:10px;padding:14px 16px;align-self:start;max-height:calc(100vh - 120px);overflow:auto}
aside h2{font-size:13px;font-weight:600;margin:0 0 10px;color:var(--suave);text-transform:uppercase;letter-spacing:.6px}
.ev{display:grid;grid-template-columns:62px 14px 1fr;gap:6px;font-size:12px;padding:4px 0;border-bottom:1px solid var(--borde)}
.ev time{color:var(--suave);font-family:ui-monospace,monospace}
.alta b{color:#3ecf8e} .baja b{color:#e5527a}
#vacio{color:var(--suave);padding:30px 0}
</style></head><body>
<header><h1>Banco · puertos USB</h1><span id="estado"><span id="punto"></span><span id="txt">conectando…</span></span></header>
<main><section id="tarjetas"><div id="vacio">No hay puertos serie USB conectados.</div></section>
<aside><h2>Historial</h2><div id="hist"></div></aside></main>
<script>
const T=document.getElementById('tarjetas'),H=document.getElementById('hist'),V=document.getElementById('vacio');
const tarjetas=new Map();
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function html(p){
  const titulo=p.placa||p.producto||p.chip;
  const uni=p.unidad?`<span class="unidad">unidad ${esc(p.unidad)}</span>`:'';
  const uso=p.uso.length?`<div class="uso">En uso: ${p.uso.map(u=>esc(u.comando)+' (pid '+u.pid+')').join(', ')}</div>`:`<div class="libre">Libre</div>`;
  return `<div class="fila1"><div class="placa">${esc(titulo)}${uni}</div><div class="tty">/dev/${esc(p.tty)}</div></div>
  <div class="chip">${esc(p.chip)} · ${esc(p.vidpid)}${p.driver?' · '+esc(p.driver):''}</div>
  <dl><dt>by-id</dt><dd>${esc(p.byid)}</dd><dt>serie</dt><dd>${esc(p.serie||'—')}</dd>
  <dt>USB</dt><dd>${esc(p.puerto_usb)}</dd>${p.latencia?`<dt>latencia</dt><dd>${esc(p.latencia)} ms</dd>`:''}</dl>
  ${p.nota?`<div class="nota">${esc(p.nota)}</div>`:''}${uso}`;
}
function color(el,p){el.style.setProperty('--c',`var(--${p.familia})`)}
function poner(p,animar){
  let el=tarjetas.get(p.clave);
  if(!el){el=document.createElement('div');el.className='t'+(animar?' entra':'');tarjetas.set(p.clave,el);
    T.appendChild(el);ordenar();if(animar)requestAnimationFrame(()=>requestAnimationFrame(()=>el.classList.remove('entra')));}
  else if(animar){el.classList.add('cambio');setTimeout(()=>el.classList.remove('cambio'),900)}
  color(el,p);el.dataset.orden=(p.placa?'0':'1')+p.tty.padStart(10,'0');el.innerHTML=html(p);V.style.display='none';
}
function quitar(clave){const el=tarjetas.get(clave);if(!el)return;tarjetas.delete(clave);el.classList.add('sale');
  setTimeout(()=>{el.remove();if(!tarjetas.size)V.style.display=''},350)}
function ordenar(){[...tarjetas.values()].sort((a,b)=>(a.dataset.orden||'').localeCompare(b.dataset.orden||'')).forEach(e=>T.appendChild(e))}
function hist(h,arriba){const d=document.createElement('div');d.className='ev '+h[1];
  d.innerHTML=`<time>${esc(h[0])}</time><b>${h[1]==='alta'?'+':'−'}</b><span>${esc(h[2])}</span>`;
  arriba?H.prepend(d):H.appendChild(d);while(H.children.length>60)H.lastChild.remove()}
function conectar(){
  const es=new EventSource('/eventos');
  es.onopen=()=>{punto.className='';txt.textContent='en vivo · solo lectura, no abre los puertos'};
  es.onerror=()=>{punto.className='caido';txt.textContent='sin conexión con usbmon.py'};
  es.onmessage=m=>{const e=JSON.parse(m.data);
    if(e.tipo==='foto'){T.querySelectorAll('.t').forEach(x=>x.remove());tarjetas.clear();H.innerHTML='';
      e.puertos.forEach(p=>poner(p,false));ordenar();if(!e.puertos.length)V.style.display='';
      e.historial.slice().reverse().forEach(h=>hist(h,false))}
    else if(e.tipo==='alta'){poner(e.puerto,true);hist(e.historial,true)}
    else if(e.tipo==='baja'){quitar(e.clave);hist(e.historial,true)}
    else if(e.tipo==='cambio'){poner(e.puerto,true);ordenar()}};
}
conectar();
</script></body></html>"""


def main():
    global RAIZ
    ap = argparse.ArgumentParser(description="Monitor de puertos USB serie (solo lectura)")
    ap.add_argument("--puerto", type=int, default=8765)
    ap.add_argument("--periodo", type=float, default=0.5, help="segundos entre lecturas")
    ap.add_argument("--sin-navegador", action="store_true")
    ap.add_argument("--raiz", default="/", help=argparse.SUPPRESS)  # para pruebas
    a = ap.parse_args()
    RAIZ = a.raiz
    estado = Estado()
    threading.Thread(target=vigilar, args=(estado, a.periodo), daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", a.puerto), manejador(estado))
    srv.daemon_threads = True
    url = "http://127.0.0.1:%d" % a.puerto
    print("usbmon: %s  (Ctrl+C para salir)" % url)
    if not a.sin_navegador:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
