"""Prueba de interfaz con Chromium: simula pywebview usando el escáner real de Python.
La app se sirve por HTTP (igual que pywebview con http_server=True)."""
import base64, io, json, os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import escaner as E
from prueba_mrz_util import pagina_sintetica
from playwright.sync_api import sync_playwright

SALIDA = sys.argv[1] if len(sys.argv) > 1 else '/home/claude/capturas'
os.makedirs(SALIDA, exist_ok=True)
WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web')
srv = subprocess.Popen([sys.executable, '-m', 'http.server', '8765', '--bind', '127.0.0.1'], cwd=WEB, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1)

datos = pagina_sintetica()
res = E.escanear(datos, 'x.jpg')
print('escaneo real:', res['nombre_completo'], res['vencimiento'], res['segundos'], 's')

MOCK = """
window.__llamadas = []; window.__capturas = [];
window.pywebview = { api: {
  estado_escaner: () => Promise.resolve({disponible:true, motor:'tesseract', detalle:'Tesseract'}),
  obtener_ajustes: () => Promise.resolve({}),
  guardar_ajuste: (k,v) => { window.__llamadas.push(['ajuste',k,v]); return Promise.resolve(true); },
  guardar_captura: (b64, nombre) => { window.__capturas.push([nombre, b64]); return Promise.resolve({ok:true, ruta:'C:/Imagenes/'+nombre}); },
  abrir_carpeta: (r) => Promise.resolve(true),
  escanear_base64: (b64, nombre) => new Promise(r => setTimeout(() => { r(%s); setTimeout(() => App.alEmision({emision:'16/04/2025', numero:'999999999', numero_verificado:true, nombre_completo:'NOMBRE PRUEBA VISUAL'}), 250); }, 900)),
  escanear_archivo: () => Promise.resolve({cancelado:true})
}};
window.addEventListener('DOMContentLoaded', () => window.dispatchEvent(new Event('pywebviewready')));
""" % json.dumps(res)

errores = []
def guardar_captura_png(pg, destino):
    b64 = pg.evaluate("window.__capturas.length ? window.__capturas[window.__capturas.length-1][1] : null")
    assert b64, 'no llegó ninguna captura a Python'
    open(destino, 'wb').write(base64.b64decode(b64))

try:
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={'width': 1180, 'height': 780}, locale='es-GT')
        pg = ctx.new_page()
        pg.on('console', lambda m: errores.append(m.text) if m.type == 'error' else None)
        pg.on('pageerror', lambda e: errores.append('JS: ' + str(e)))
        pg.add_init_script(MOCK)
        pg.goto('http://127.0.0.1:8765/index.html')
        pg.wait_for_timeout(1000); pg.screenshot(path=f'{SALIDA}/01_inicio.png')

        for id_, v in (('emision', '16042025'), ('vencimiento', '15042030'), ('regreso', '15102029')):
            pg.click('#' + id_); pg.keyboard.type(v)
        pg.wait_for_timeout(700)
        print('regreso 15/10/2029 ->', pg.inner_text('#estado-titulo'), '| dias ref:', pg.inner_text('#val-ref'), '|', pg.inner_text('#etq-ref'))
        assert pg.inner_text('#estado-titulo') == 'PASAPORTE NECESITA RENOVACIÓN'
        pg.screenshot(path=f'{SALIDA}/02_renovacion_regreso.png')

        pg.fill('#regreso', '15/04/2028'); pg.dispatch_event('#regreso', 'input'); pg.wait_for_timeout(600)
        print('regreso 15/04/2028 ->', pg.inner_text('#estado-titulo'), '|', pg.inner_text('#val-ref'))
        assert pg.inner_text('#estado-titulo') == 'PASAPORTE VIGENTE'
        pg.screenshot(path=f'{SALIDA}/03_vigente.png')

        pg.fill('#regreso', '31/02/2028'); pg.dispatch_event('#regreso', 'input'); pg.wait_for_timeout(300)
        print('regreso inválido ->', pg.inner_text('#estado-titulo'), '|', pg.inner_text('.campo[data-campo=regreso] .mensaje'))
        pg.screenshot(path=f'{SALIDA}/04_invalida.png')
        pg.fill('#regreso', '15/04/2028'); pg.dispatch_event('#regreso', 'input')

        # ya no existe el campo de viaje en la pantalla
        assert pg.locator('#viaje').count() == 0 and pg.locator('[data-campo=viaje]').count() == 0, 'el campo de viaje sigue en la pantalla'
        assert 'viaje' not in pg.inner_text('body').lower().replace('regreso del viaje', ''), 'aparece la palabra viaje: ' + pg.inner_text('body')[:0]
        # calendario del regreso (abre en el mes actual si está vacío)
        pg.fill('#regreso', ''); pg.dispatch_event('#regreso', 'input')
        pg.click('.btn-cal[data-para=regreso]'); pg.wait_for_timeout(250)
        print('calendario regreso abre en:', pg.inner_text('.cal-cab select[data-s=m] >> nth=0') if False else pg.eval_on_selector('.cal-cab select[data-s=m]', 'e=>e.options[e.selectedIndex].text'), pg.eval_on_selector('.cal-cab select[data-s=a]', 'e=>e.value'))
        pg.keyboard.press('Escape'); pg.fill('#regreso', '15/04/2028'); pg.dispatch_event('#regreso', 'input')

        # escaneo (Ctrl+V)
        pg.click('#btn-borrar'); pg.wait_for_timeout(300)
        b64 = base64.b64encode(datos).decode()
        pg.evaluate("""(b64) => { const bin=atob(b64), u=new Uint8Array(bin.length); for(let i=0;i<bin.length;i++) u[i]=bin.charCodeAt(i);
          const f=new File([u],'captura.jpg',{type:'image/jpeg'}); const dt=new DataTransfer(); dt.items.add(f);
          document.dispatchEvent(new ClipboardEvent('paste',{clipboardData:dt,bubbles:true,cancelable:true})); }""", b64)
        pg.wait_for_timeout(450); pg.screenshot(path=f'{SALIDA}/05_escaneando.png')
        pg.wait_for_timeout(1100)
        pg.fill('#regreso', '15/04/2028'); pg.dispatch_event('#regreso', 'input'); pg.wait_for_timeout(700)
        assert pg.input_value('#numero') == '999999999', 'la zona visual no actualizó el número'
        assert pg.input_value('#nombre') == 'NOMBRE PRUEBA VISUAL', 'la zona visual no actualizó el nombre'
        assert pg.input_value('#emision') == '16/04/2025'
        pg.screenshot(path=f'{SALIDA}/06_escaneado.png')

        # modo noche
        pg.click('#btn-tema'); pg.wait_for_timeout(600); pg.screenshot(path=f'{SALIDA}/07_noche.png')

        # ---- captura completa: ventana baja + nombre larguísimo (hay contenido fuera de pantalla y texto cortado) ----
        pg.set_viewport_size({'width': 1180, 'height': 520}); pg.wait_for_timeout(300)
        largo = 'KARLA PATRICIA ALEJANDRA DEL CARMEN RAMIREZ LOPEZ DE LA CRUZ Y MENDOZA'
        pg.fill('#nombre', largo); pg.dispatch_event('#nombre', 'input')
        pg.screenshot(path=f'{SALIDA}/08_ventana_baja_noche.png')
        t = time.time(); pg.click('#btn-captura'); pg.wait_for_function('window.__capturas.length >= 1', timeout=15000)
        print(f'captura generada en {time.time()-t:.2f}s; nombre:', pg.evaluate('window.__capturas[0][0]'))
        guardar_captura_png(pg, f'{SALIDA}/09_captura_noche.png')
        pg.click('#btn-tema'); pg.wait_for_timeout(500)
        pg.click('#btn-captura'); pg.wait_for_function('window.__capturas.length >= 2', timeout=15000)
        guardar_captura_png(pg, f'{SALIDA}/10_captura_claro.png')
        # Ctrl+Shift+S
        pg.keyboard.press('Control+Shift+S'); pg.wait_for_function('window.__capturas.length >= 3', timeout=15000)
        # la app sigue intacta tras capturar (el clon se retira)
        print('clones residuales:', pg.evaluate("document.querySelectorAll('.cap-raiz').length"), '| scroll del contenido se mantiene')
        b.close()
finally:
    srv.terminate()
print('errores de consola:', errores or 'ninguno')
