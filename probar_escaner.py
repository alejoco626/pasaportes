"""Diagnóstico del escáner sin abrir la app:   python probar_escaner.py ruta\\pasaporte.jpg

Imprime el estado del entorno (motor de OCR, paquetes), el resultado y, si falla, lo que el OCR alcanzó a ver.
"""
import importlib
import json
import sys
import time

import escaner

print("=== Entorno ===")
print("Python:", sys.version.split()[0], "|", sys.platform)
for modulo in ("numpy", "PIL", "pypdfium2", "pytesseract", "winrt.windows.media.ocr",
               "winrt.windows.graphics.imaging", "winrt.windows.storage.streams", "winrt.windows.globalization"):
    try:
        importlib.import_module(modulo)
        print(f"  {modulo:34s} OK")
    except Exception as e:
        print(f"  {modulo:34s} FALTA ({e.__class__.__name__}: {e})")
print("  tesseract.exe:", escaner._buscar_tesseract() or "no encontrado")
print("Motor elegido:", escaner.estado_motor())

if len(sys.argv) < 2:
    print("\nUso: python probar_escaner.py <imagen o PDF>")
    sys.exit(0)

if "--lab" in sys.argv:
    # Modo laboratorio: muestra el texto CRUDO que devuelve el motor activo para la franja de abajo (MRZ),
    # a varios tamaños. Sirve para ajustar el escáner a un motor concreto.
    from PIL import ImageOps
    with open(sys.argv[1], "rb") as f:
        pag = escaner.cargar_paginas(f.read(), sys.argv[1])[0]
    g = escaner._enderezar(ImageOps.grayscale(pag)) if escaner.np is not None else ImageOps.grayscale(pag)
    loc = escaner._localizar_mrz(g) if escaner.np is not None else None
    print("\n=== LABORATORIO ===\nFranja localizada:", loc)
    if loc:
        rec = g.crop((int(g.width * loc[2]), int(g.height * loc[0]), int(g.width * loc[3]), int(g.height * loc[1])))
    else:
        rec = g.crop((0, int(g.height * 0.7), g.width, g.height))
    for ancho in (500, 700, 1100, 1800):
        var = next(v for n, v in escaner._variantes(rec, ancho) if n == "plano") if escaner.np is not None else escaner._preparar(rec, ancho)
        for modo, imagen in (("bloque", var),
                             ("linea1", var.crop((0, 0, var.width, int(var.height * (loc[4] if loc and loc[4] else 0.5))))),
                             ("linea2", var.crop((0, int(var.height * (loc[4] if loc and loc[4] else 0.5)), var.width, var.height)))):
            try:
                txt = escaner.leer_texto(escaner._con_borde(imagen), "mrz" if modo == "bloque" else modo)
            except Exception as e:
                txt = f"ERROR {e.__class__.__name__}: {e}"
            print(f"[ancho {ancho:4d}] [{modo:6s}] {txt.strip()!r}")
    sys.exit(0)

print("\n=== Escaneo ===")
with open(sys.argv[1], "rb") as f:
    datos = f.read()
t = time.perf_counter()
res = escaner.escanear(datos, sys.argv[1], al_parcial=None)
print(f"Tiempo: {time.perf_counter() - t:.2f} s")
print(json.dumps({k: v for k, v in res.items() if k not in ("verificacion",)}, indent=2, ensure_ascii=False))
if res.get("ok"):
    pagina = escaner.cargar_paginas(datos, sys.argv[1])[0]
    texto = escaner.leer_texto(escaner._preparar(pagina, 2000), "pagina")
    print("Emisión detectada:", escaner.buscar_emision(texto, res["vencimiento"], res["nacimiento"]))
else:
    print("\n>>> NO SE LEYÓ. Envíe esta salida completa para ver el motivo exacto.")
