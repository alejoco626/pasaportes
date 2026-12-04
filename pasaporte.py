"""
Dream & Travel - Pasaportes
Control de vigencia de pasaportes con escáner (imagen, captura pegada o PDF) y captura completa de la app.

Ejecutar:  python pasaporte.py
Generar .exe:  construir.bat
"""
import base64
import json
import os
import sys

import webview

import escaner

VERSION = "2.7"
TITULO = "Dream & Travel - Pasaportes v" + VERSION


def ruta_recurso(relativa):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relativa)


def carpeta_datos():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    carpeta = os.path.join(base, "DreamTravelPasaportes")
    os.makedirs(carpeta, exist_ok=True)
    return carpeta


def limpiar_cache_web():
    """Borra la caché de WebView2 (HTML/JS/CSS guardados) para que siempre cargue la interfaz actual."""
    import shutil
    raiz = os.path.join(carpeta_datos(), "EBWebView")
    for sub in ("Cache", "Code Cache", "GPUCache", "Service Worker"):
        for base in (raiz, os.path.join(raiz, "Default")):
            ruta = os.path.join(base, sub)
            if os.path.isdir(ruta):
                shutil.rmtree(ruta, ignore_errors=True)


class Api:
    """Funciones que el HTML puede llamar con window.pywebview.api.*"""

    def __init__(self):
        self._ventana = None
        self._archivo_ajustes = os.path.join(carpeta_datos(), "ajustes.json")

    # ---- ajustes (tema claro/noche) ----
    def obtener_ajustes(self):
        try:
            with open(self._archivo_ajustes, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def guardar_ajuste(self, clave, valor):
        ajustes = self.obtener_ajustes()
        ajustes[str(clave)] = valor
        try:
            with open(self._archivo_ajustes, "w", encoding="utf-8") as f:
                json.dump(ajustes, f)
        except OSError:
            pass
        return True

    # ---- captura completa ----
    def guardar_captura(self, datos, nombre="captura.png"):
        """Guarda la captura (PNG en base64) en Imágenes\\Capturas Pasaportes."""
        try:
            carpeta = os.path.join(os.path.expanduser("~"), "Pictures", "Capturas Pasaportes")
            os.makedirs(carpeta, exist_ok=True)
            seguro = "".join(c for c in os.path.basename(nombre) if c.isalnum() or c in "._- ") or "captura.png"
            ruta = os.path.join(carpeta, seguro)
            base, ext = os.path.splitext(ruta)
            n = 1
            while os.path.exists(ruta):
                n += 1
                ruta = f"{base}_{n}{ext}"
            with open(ruta, "wb") as f:
                f.write(base64.b64decode(datos))
            return {"ok": True, "ruta": ruta}
        except Exception as e:
            return {"ok": False, "error": f"{e.__class__.__name__}: {e}"}

    def abrir_carpeta(self, ruta):
        """Abre la carpeta de la captura (resaltando el archivo en Windows)."""
        try:
            if sys.platform == "win32":
                import subprocess
                subprocess.Popen(["explorer", "/select,", os.path.normpath(ruta)])
            elif sys.platform == "darwin":
                import subprocess
                subprocess.Popen(["open", "-R", ruta])
            else:
                import subprocess
                subprocess.Popen(["xdg-open", os.path.dirname(ruta)])
            return True
        except Exception:
            return False

    def leer_recurso(self, nombre):
        """Respaldo: devuelve el texto de un archivo de la carpeta web (p. ej. estilo.css)."""
        ruta = os.path.join(ruta_recurso("web"), os.path.basename(nombre))
        with open(ruta, encoding="utf-8") as f:
            return f.read()

    # ---- escáner ----
    def estado_escaner(self):
        return escaner.estado_motor()

    def escanear_base64(self, datos, nombre=""):
        try:
            contenido = base64.b64decode(datos)
        except Exception:
            return {"ok": False, "error": "El archivo llegó dañado."}
        return self._escanear(contenido, nombre)

    def escanear_archivo(self):
        tipos = ("Imágenes y PDF (*.png;*.jpg;*.jpeg;*.bmp;*.webp;*.tif;*.tiff;*.pdf)",
                 "Todos los archivos (*.*)")
        modo = webview.FileDialog.OPEN if hasattr(webview, "FileDialog") else webview.OPEN_DIALOG
        seleccion = self._ventana.create_file_dialog(modo, allow_multiple=False, file_types=tipos)
        if not seleccion:
            return {"cancelado": True}
        ruta = seleccion[0] if isinstance(seleccion, (list, tuple)) else seleccion
        try:
            with open(ruta, "rb") as f:
                contenido = f.read()
        except OSError as e:
            return {"ok": False, "error": f"No se pudo leer el archivo ({e.__class__.__name__})."}
        self._ventana.evaluate_js("App.empezar()")
        return self._escanear(contenido, os.path.basename(ruta))

    def _escanear(self, contenido, nombre):
        def emision(datos):
            try:
                self._ventana.evaluate_js(f"App.alEmision({json.dumps(datos)})")
            except Exception:
                pass

        try:
            return escaner.escanear(contenido, nombre, al_parcial=emision)
        except Exception as e:  # nunca dejar la interfaz esperando
            return {"ok": False, "error": f"Error inesperado al escanear ({e.__class__.__name__}: {e})."}


def poner_icono_windows(ventana):
    """Icono de la barra de título cuando se ejecuta desde Python (el .exe ya lo trae)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        hwnd = int(ventana.native.Handle.ToInt64())
        user32 = ctypes.windll.user32
        ruta = ruta_recurso("Icono_Pasaporte.ico")
        for tam, tipo in ((16, 0), (32, 1)):  # ICON_SMALL, ICON_BIG
            icono = user32.LoadImageW(None, ruta, 1, tam, tam, 0x10)  # IMAGE_ICON, LR_LOADFROMFILE
            user32.SendMessageW(hwnd, 0x80, tipo, icono)  # WM_SETICON
    except Exception:
        pass


def main():
    try:
        limpiar_cache_web()
    except Exception:
        pass
    escaner.LOG_RUTA = os.path.join(carpeta_datos(), "escaner.log")
    api = Api()
    ventana = webview.create_window(
        TITULO,
        ruta_recurso(os.path.join("web", "index.html")),
        js_api=api,
        width=1180,
        height=780,
        min_size=(900, 620),
        background_color="#EAF0FF",
    )
    api._ventana = ventana
    ventana.events.shown += lambda: poner_icono_windows(ventana)
    webview.start(http_server=True, private_mode=False, storage_path=carpeta_datos(), icon=ruta_recurso("Icono_Pasaporte.ico"))


if __name__ == "__main__":
    main()
