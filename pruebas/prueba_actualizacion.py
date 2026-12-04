"""Prueba de la interfaz de actualización con Chromium y una API simulada."""
import os, subprocess, sys, time
from playwright.sync_api import sync_playwright

WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web')
srv = subprocess.Popen([sys.executable, '-m', 'http.server', '8766', '--bind', '127.0.0.1'], cwd=WEB,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1)
MOCK = """
window.__log = []; window.__n = 0;
window.pywebview = { api: {
  estado_escaner: () => Promise.resolve({disponible:true, motor:'tesseract', detalle:'x'}),
  obtener_ajustes: () => Promise.resolve({}),
  info_app: () => Promise.resolve({version:'2.7.0', puede_actualizar:true, actualizado:%s}),
  buscar_actualizacion: (m) => { window.__log.push(['buscar', m]); return Promise.resolve({hay:true, version:'2.8.0', actual:'2.7.0'}); },
  descargar_actualizacion: () => Promise.resolve({estado:'descargando', progreso:0.1}),
  estado_descarga: () => { window.__n++; return Promise.resolve(window.__n < 3 ? {estado:'descargando', progreso:0.4*window.__n} : {estado:'listo', progreso:1}); },
  instalar_actualizacion: () => { window.__log.push(['instalar']); return Promise.resolve({ok:true}); }
}};
window.addEventListener('DOMContentLoaded', () => window.dispatchEvent(new Event('pywebviewready')));
"""
ok = True
def comprobar(c, msg):
    global ok
    print(('OK  ' if c else 'FALLA ') + msg); ok = ok and c
try:
    with sync_playwright() as p:
        b = p.chromium.launch(); errores = []
        pg = b.new_page(); pg.on('pageerror', lambda e: errores.append(str(e)))
        pg.add_init_script(MOCK % 'true'); pg.goto('http://127.0.0.1:8766/index.html')
        pg.wait_for_selector('.flotante', timeout=3000)
        comprobar('2.7.0' in pg.inner_text('#avisos-flotantes'), 'aviso "se actualizó a 2.7.0" al abrir tras actualizar')
        pg.wait_for_selector('.dialogo', timeout=6000)
        comprobar('2.8.0' in pg.inner_text('.dialogo'), 'búsqueda automática a los ~2.5 s muestra la versión nueva')
        comprobar(pg.is_visible('#punto-act'), 'punto de aviso en el botón')
        pg.click('.dialogo .btn:has-text("Más tarde")'); time.sleep(.3)
        comprobar(pg.locator('.dialogo').count() == 0, '"Más tarde" cierra el diálogo')
        pg.click('#btn-act'); pg.wait_for_selector('.dialogo')
        pg.click('.dialogo .btn.primario'); pg.wait_for_selector('.progreso')
        pg.wait_for_function('window.__log.some(l => l[0]=="instalar")', timeout=6000)
        comprobar(True, 'descarga con progreso y luego llama a instalar')
        comprobar(not errores, 'sin errores de consola: %s' % errores)
        b.close()
finally:
    srv.terminate()
sys.exit(0 if ok else 1)
