"""
Dream & Travel - Pasaportes
Control de vigencia de pasaportes con escáner (imagen, captura pegada o PDF) y captura completa de la app.

Ejecutar:  python pasaporte.py
Generar .exe:  construir.bat
"""
import base64
import http.client
import json
import os
import queue
import sys
import threading
import time

import webview

import config_app
_t = time.time()
import escaner
T_ESCANER = time.time() - _t
import version

T_INICIO = time.time()
MARCAS = []
VERSION = version.VERSION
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
    # solo se limpia cuando cambió la versión: borrarla en cada arranque obliga a WebView2 a recompilar todo (más lento)
    marca = os.path.join(carpeta_datos(), "version_web.txt")
    try:
        with open(marca, encoding="utf-8") as f:
            if f.read().strip() == VERSION:
                return
    except OSError:
        pass
    try:
        with open(marca, "w", encoding="utf-8") as f:
            f.write(VERSION)
    except OSError:
        pass
    raiz = os.path.join(carpeta_datos(), "EBWebView")
    for sub in ("Cache", "Code Cache", "Service Worker"):
        for base in (raiz, os.path.join(raiz, "Default")):
            ruta = os.path.join(base, sub)
            if os.path.isdir(ruta):
                shutil.rmtree(ruta, ignore_errors=True)


class DescargaEnCurso:
    """Estado de la descarga de una actualización, consultado por la página."""

    def __init__(self, info):
        import actualizador
        self.info = info
        self.cola = queue.Queue()
        self.progreso = 0.0
        self.resultado = None  # ("listo", ruta) o ("error", mensaje)
        threading.Thread(target=actualizador.hilo_descargar, args=(info, self.cola), daemon=True).start()

    def estado(self):
        while self.resultado is None:
            try:
                mensaje = self.cola.get_nowait()
            except queue.Empty:
                break
            if mensaje[0] == "progreso":
                if mensaje[2]:
                    self.progreso = min(1.0, mensaje[1] / mensaje[2])
            else:
                self.resultado = mensaje
        if self.resultado is None:
            return {"estado": "descargando", "progreso": self.progreso}
        if self.resultado[0] == "error":
            return {"estado": "error", "mensaje": f"No se pudo descargar la actualización.\n{self.resultado[1]}"}
        return {"estado": "listo", "progreso": 1.0}


def registrar_error(texto):
    try:
        os.makedirs(config_app.CARPETA_REGISTRO, exist_ok=True)
        with open(config_app.ARCHIVO_ERRORES, "a", encoding="utf-8") as f:
            f.write(texto.rstrip() + "\n")
    except OSError:
        pass


class Api:
    """Funciones que el HTML puede llamar con window.pywebview.api.*"""

    def __init__(self):
        self._ventana = None
        self._archivo_ajustes = os.path.join(carpeta_datos(), "ajustes.json")
        self._actualizacion = None
        self._descarga = None
        self._candado = threading.Lock()
        self._listo = threading.Event()
        self._t_listo = 0.0

    # ------------------------------------------------------------------ versión y actualizaciones
    def info_app(self):
        """Lo primero que pide la página: avisa que cargó y trae versión, si puede actualizarse y si viene de una actualización."""
        if not self._listo.is_set():
            self._t_listo = time.time()
        self._listo.set()
        import actualizador
        return {"version": VERSION, "puede_actualizar": actualizador.puede_actualizarse(),
                "actualizado": config_app.ARGUMENTO_ACTUALIZADO in sys.argv}

    def buscar_actualizacion(self, manual=False):
        """{"hay": False} si no hay nada nuevo; {"hay": True, version, actual}; {"error": texto} si falló y fue manual."""
        import actualizador
        if not actualizador.puede_actualizarse():
            return {"hay": False}
        actualizador.limpiar_descargas()
        try:
            info = actualizador.consultar_ultima_version()
        except (OSError, ValueError, AttributeError, http.client.HTTPException) as e:
            return {"hay": False, "error": f"No se pudo consultar GitHub: {e}"} if manual else {"hay": False}
        if not info or not actualizador.es_mas_nueva(info["version"], VERSION):
            return {"hay": False}
        self._actualizacion = info
        return {"hay": True, "version": info["version"], "actual": VERSION}

    def descargar_actualizacion(self):
        with self._candado:
            if self._actualizacion is None:
                return {"estado": "error", "mensaje": "No hay una actualización pendiente."}
            if self._descarga is None:
                self._descarga = DescargaEnCurso(self._actualizacion)
            return self._descarga.estado()

    def estado_descarga(self):
        with self._candado:
            if self._descarga is None:
                return {"estado": "error", "mensaje": "La descarga no ha empezado."}
            estado = self._descarga.estado()
            if estado["estado"] == "error":
                self._descarga = None  # se puede volver a intentar
            return estado

    def instalar_actualizacion(self):
        import actualizador
        with self._candado:
            descarga = self._descarga
        if descarga is None or descarga.resultado is None or descarga.resultado[0] != "listo":
            return {"ok": False, "mensaje": "La actualización todavía no se ha descargado."}
        try:
            actualizador.lanzar_instalador(descarga.resultado[1], descarga.info["sha256"])
        except (OSError, ValueError) as error:
            return {"ok": False, "mensaje": f"No se pudo instalar la actualización.\n{error}"}
        if self._ventana is not None:
            threading.Timer(0.2, self._ventana.destroy).start()
        # El instalador necesita el .exe libre: si algo mantiene vivo el proceso, se termina a la fuerza.
        cierre = threading.Timer(2.0, lambda: os._exit(0))
        cierre.daemon = True
        cierre.start()
        return {"ok": True}

    def registrar_error_pagina(self, texto):
        registrar_error("Error en la página:\n" + str(texto)[:4000])
        return True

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


def _nitidez_en_windows():
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(config_app.ID_APP_WINDOWS)
        except Exception:
            pass


def main():
    MARCAS.append(("entra a main()", time.time()))
    _nitidez_en_windows()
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
    MARCAS.append(("ventana creada", time.time()))
    ventana.events.shown += lambda: (MARCAS.append(("ventana mostrada", time.time())), poner_icono_windows(ventana))
    ventana.events.loaded += lambda: MARCAS.append(("página cargada", time.time()))
    argumentos = {}
    if os.environ.get("PASAPORTES_PRUEBA_ARRANQUE"):  # lo usa el flujo de GitHub: la página debe cargar y cerrarse
        def prueba():
            if api._listo.wait(45):
                try:  # tiempos medidos desde que arrancó el proceso (el flujo de GitHub los publica)
                    with open(os.path.join(carpeta_datos(), "tiempos.txt"), "w", encoding="utf-8") as f:
                        f.write(f"Versión {VERSION}\nPython listo hasta interfaz cargada: {api._t_listo - T_INICIO:.2f} s\n"
                                f"Importar escáner: {T_ESCANER:.2f} s\n"
                                + "".join(f"{n}: {t - T_INICIO:.2f} s\n" for n, t in MARCAS))
                except OSError:
                    pass
                threading.Event().wait(3)
            else:
                registrar_error("Prueba de arranque: la interfaz no terminó de cargar a tiempo.")
            ventana.destroy()
        argumentos = {"func": prueba}
    webview.start(http_server=True, private_mode=False, storage_path=carpeta_datos(),
                  icon=ruta_recurso("Icono_Pasaporte.ico"), **argumentos)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        registrar_error(f"No se pudo abrir la aplicación: {e!r}")
        if sys.platform.startswith("win"):
            try:
                import ctypes
                ctypes.windll.user32.MessageBoxW(
                    None, f"No se pudo abrir la aplicación:\n\n{e}\n\nSi falta WebView2, instálalo desde "
                    "https://developer.microsoft.com/microsoft-edge/webview2/", "Pasaportes", 0x10)
            except Exception:
                pass
        raise
