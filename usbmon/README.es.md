# usbmon — puertos USB serie del banco

*English version: [README.md](README.md)*

Página web local que muestra qué hay conectado en cada puerto USB serie. Cuando conectás algo,
aparece su tarjeta; cuando lo desconectás, desaparece. El resto de la pantalla no se mueve.

```
python3 usbmon.py                  # abre http://127.0.0.1:8765
python3 usbmon.py --sin-navegador  # si preferís abrirla vos
```

Ctrl+C para cerrarla. Solo usa Python 3 (biblioteca estándar).

- **Solo mira:** no abre ningún puerto serie (abrir uno puede reiniciar un Arduino o meter ruido
  en una prueba). Lee `/dev/serial/by-id`, `/sys` y `/proc` cada medio segundo.
- **Solo en esta PC:** escucha en 127.0.0.1.
- Muestra el `ttyUSB`/`ttyACM` actual, el nombre estable `by-id`, el chip, la serie enmascarada
  (últimos 4), la latencia del FTDI y **qué programa tiene el puerto abierto** ("En uso").
- `placas.json` (opcional, queda en la PC, no está en el repositorio): qué placa es cada una,
  buscando un trozo del nombre `by-id`. Sin ese archivo se muestra el nombre del sistema.
