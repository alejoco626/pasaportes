"""Banco de pruebas del OCR: genera pasaportes sintéticos degradados y mide la precisión.

Uso:  python pruebas/banco_ocr.py [cantidad] [semilla]
Cada caso cuenta como acierto SOLO si todos los campos coinciden:
apellidos, nombres, número, nacionalidad, nacimiento, sexo y vencimiento.
"""
import io, os, sys, random, time, json
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont, ImageFilter
import escaner as E
from prueba_mrz_util import linea_mrz

FUENTES = ["/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
           "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
           "/usr/share/texmf/fonts/opentype/public/lm/lmmono10-regular.otf"]
# 60% comunes (están en nombres_comunes.py) y 40% poco comunes que el diccionario NO conoce
APE = ["RAMIREZ", "LOPEZ", "GARCIA", "MORALES", "CASTILLO", "HERNANDEZ", "PEREZ", "CARRILLO", "ORTIZ", "MENDOZA", "COLINDRES", "ALVARADO"]
APE_RAROS = ["XOL", "TZUL", "SANTIZO", "TZUNUN", "CUTZ", "BALAM", "CHOC", "COYOY", "QUIEJ", "TIUL", "XICAY", "BATZ", "LEMUS", "AJANEL", "YAXON"]
NOM = ["KARLA", "PATRICIA", "JOSE", "LUIS", "MARIA", "ANDREA", "ALEJANDRO", "SOFIA", "DIEGO", "ANA", "CARLOS", "ISABEL", "ELIAS", "OSCAR"]
NOM_RAROS = ["XIOMARA", "ITZEL", "BALTAZAR", "EVELINDA", "OTONIEL", "MIRZA", "ODILIA", "HERLINDA", "EBERTO", "YAXMIN", "AMILCAR", "ZOILA", "ELMER", "WILFREDO"]
PAISES = ["GTM", "SLV", "HND", "MEX", "USA", "COL", "ESP", "CRI", "PAN", "NIC"]
LETRAS = "ABCDEFGHJKLMNPRSTUVWXYZ"


def _f(d):
    return f"{d[0]:02d}{d[1]:02d}{d[2]:02d}"


def caso(rng):
    pool_ap = APE if rng.random() < 0.6 else APE + APE_RAROS * 2
    pool_no = NOM if rng.random() < 0.6 else NOM + NOM_RAROS * 2
    ap = " ".join(rng.sample(pool_ap, rng.choice([1, 2])))
    no = " ".join(rng.sample(pool_no, rng.choice([1, 2])))
    ap = " ".join(dict.fromkeys(ap.split())); no = " ".join(dict.fromkeys(no.split()))
    letra = rng.choice(LETRAS)
    numero = letra + "".join(str(rng.randint(0, 9)) for _ in range(rng.choice([7, 8])))
    if rng.random() < 0.10:  # pasaportes con letras dentro del número (poco comunes)
        numero = "".join(rng.choice(LETRAS + "0123456789") for _ in range(9))
    nac = (rng.randint(55, 105) % 100, rng.randint(1, 12), rng.randint(1, 28))
    ven = (rng.randint(27, 36), rng.randint(1, 12), rng.randint(1, 28))
    pais = rng.choice(PAISES)
    sexo = rng.choice("MF")
    l1, l2 = linea_mrz(ap, no, numero, pais, _f(nac), sexo, _f(ven), pais)
    esperado = {"apellidos": ap, "nombres": no, "numero": numero.rstrip("<"), "nacionalidad": pais,
                "sexo": sexo, "nacimiento": _f(nac), "vencimiento": _f(ven)}
    return l1, l2, esperado


def dibujar(rng, l1, l2):
    ruta = rng.choice(FUENTES)
    tam = rng.choice([30, 34, 38])
    fuente = ImageFont.truetype(ruta, tam)
    peq = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 24)
    W, H = 1400, 1000
    fondo = rng.choice([(232, 236, 228), (240, 232, 214), (222, 230, 238), (250, 250, 250)])
    pag = Image.new("RGB", (W, H), fondo)
    d = ImageDraw.Draw(pag)
    # textura de seguridad detrás del MRZ (ruido de guilloché simplificado)
    if rng.random() < 0.6:
        capa = Image.new("RGB", (W, H), fondo)
        dc = ImageDraw.Draw(capa)
        for i in range(0, W, 14):
            dc.line([(i, 780), (i + 220, H)], fill=(fondo[0] - 28, fondo[1] - 14, fondo[2] - 22), width=3)
        pag = Image.blend(pag, capa, 0.8)
        d = ImageDraw.Draw(pag)
    for y, t in ((60, "REPUBLICA   PASAPORTE / PASSPORT"), (150, "Apellidos / Surname"), (200, "Fecha de nacimiento"),
                 (250, "Fecha de emision / Date of issue"), (300, "Fecha de vencimiento / Date of expiry")):
        d.text((60, y), t, font=peq, fill=(50, 50, 50))
    ink = rng.choice([(20, 20, 20), (35, 35, 40), (10, 10, 10)])
    x = rng.randint(30, 60)
    d.text((x, 840), l1, font=fuente, fill=ink)
    d.text((x, 840 + int(tam * 1.7)), l2, font=fuente, fill=ink)
    return pag


def degradar(rng, pag):
    a = np.array(pag).astype(np.float32)
    nivel = rng.choice(["limpio", "suave", "medio", "extremo"], ) if False else rng.choices(["limpio", "suave", "medio", "extremo"], [1, 3, 4, 2])[0]
    h, w = a.shape[:2]
    if nivel != "limpio":
        # iluminación desigual (sombra de celular)
        gx = np.linspace(rng.uniform(0.75, 1.0), rng.uniform(0.85, 1.05), w)[None, :, None]
        gy = np.linspace(rng.uniform(0.8, 1.0), rng.uniform(0.9, 1.05), h)[:, None, None]
        a = a * gx * gy
    # rotación y perspectiva
    ang = {"limpio": 0, "suave": rng.uniform(-1.5, 1.5), "medio": rng.uniform(-4, 4), "extremo": rng.uniform(-7, 7)}[nivel]
    if nivel in ("medio", "extremo"):
        p = 18 if nivel == "medio" else 38
        src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
        dst = src + np.float32([[rng.uniform(0, p), rng.uniform(0, p)], [-rng.uniform(0, p), rng.uniform(0, p)],
                                [-rng.uniform(0, p), -rng.uniform(0, p)], [rng.uniform(0, p), -rng.uniform(0, p)]])
        a = cv2.warpPerspective(a, cv2.getPerspectiveTransform(src, dst), (w, h), borderValue=(200, 200, 200))
    if ang:
        M = cv2.getRotationMatrix2D((w / 2, h / 2), ang, 1.0)
        a = cv2.warpAffine(a, M, (w, h), borderValue=(200, 200, 200))
    # resolución baja (foto de WhatsApp)
    esc = {"limpio": 1.0, "suave": rng.uniform(0.8, 1.0), "medio": rng.uniform(0.55, 0.8), "extremo": rng.uniform(0.4, 0.6)}[nivel]
    if esc < 1:
        a = cv2.resize(a, (int(w * esc), int(h * esc)), interpolation=cv2.INTER_AREA)
    # desenfoque y ruido
    sig = {"limpio": 0, "suave": rng.uniform(0, 0.8), "medio": rng.uniform(0.6, 1.3), "extremo": rng.uniform(1.0, 1.8)}[nivel]
    if sig:
        a = cv2.GaussianBlur(a, (0, 0), sig)
    ruido = {"limpio": 0, "suave": 3, "medio": 7, "extremo": 12}[nivel]
    if ruido:
        a = a + np.random.default_rng(rng.randint(0, 10 ** 6)).normal(0, ruido, a.shape)
    # bajo contraste
    if nivel in ("medio", "extremo") and rng.random() < 0.5:
        a = 110 + (a - 110) * rng.uniform(0.55, 0.8)
    a = np.clip(a, 0, 255).astype(np.uint8)
    img = Image.fromarray(a)
    return img, nivel


def a_bytes(rng, img, nivel):
    formato = rng.choices(["jpg", "png", "pdf"], [6, 2, 2])[0]
    buf = io.BytesIO()
    if formato == "jpg":
        q = {"limpio": 92, "suave": rng.randint(70, 90), "medio": rng.randint(40, 75), "extremo": rng.randint(25, 55)}[nivel]
        img.save(buf, "JPEG", quality=q)
    elif formato == "png":
        img.save(buf, "PNG")
    else:  # PDF escaneado (imagen incrustada)
        img.save(buf, "PDF", resolution=150)
    return buf.getvalue(), formato


def correr(args):
    i, semilla = args
    rng = random.Random(semilla * 100003 + i)
    l1, l2, esp = caso(rng)
    img, nivel = degradar(rng, dibujar(rng, l1, l2))
    datos, fmt = a_bytes(rng, img, nivel)
    t0 = time.perf_counter()
    try:
        r = E.escanear(datos, "x." + fmt)
    except Exception as e:
        r = {"ok": False, "error": repr(e)}
    seg = time.perf_counter() - t0
    fallos = []
    if not r.get("ok"):
        fallos = ["sin_lectura"]
    else:
        for k, v in esp.items():
            if k == "apellidos":
                got = r["apellidos"]
            elif k == "nombres":
                got = r["nombres"]
            elif k == "nacionalidad":
                got = r["nacionalidad"]
            else:
                got = r[k]
            if k in ("nacimiento", "vencimiento"):
                # el escáner devuelve fecha formateada; comparar por componentes
                got = got.replace("-", "").replace("/", "")
                aa, mm, dd = int(v[:2]), int(v[2:4]), int(v[4:])
                ok = any(got.endswith(s) or got.startswith(s) for s in (f"{dd:02d}{mm:02d}{aa:02d}",)) or \
                     (f"{dd:02d}{mm:02d}" in got and f"{aa:02d}" in got[-4:])
                if not ok:
                    fallos.append(k)
            elif str(got).strip() != v:
                fallos.append(k)
    return {"i": i, "nivel": nivel, "fmt": fmt, "ok": not fallos, "fallos": fallos, "seg": seg,
            "confianza": r.get("confianza"), "esperado": esp, "leido": {k: r.get(k) for k in ("apellidos", "nombres", "numero", "nacionalidad", "sexo", "nacimiento", "vencimiento")}}


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 120
    semilla = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    t0 = time.perf_counter()
    with ProcessPoolExecutor(max_workers=min(8, os.cpu_count() or 2)) as ex:
        res = list(ex.map(correr, [(i, semilla) for i in range(n)]))
    total = time.perf_counter() - t0
    ok = sum(r["ok"] for r in res)
    print(f"\nCASOS {n} | ACIERTOS {ok} | PRECISIÓN {100 * ok / n:.1f}%  (tiempo total {total:.0f}s)")
    for clave in ("nivel", "fmt"):
        for v in sorted({r[clave] for r in res}):
            g = [r for r in res if r[clave] == v]
            print(f"  {clave}={v:7s} {sum(r['ok'] for r in g):3d}/{len(g):3d}  {100 * sum(r['ok'] for r in g) / len(g):5.1f}%  media {sum(r['seg'] for r in g) / len(g):.2f}s")
    real = [r for r in res if r["nivel"] != "extremo"]
    okr = sum(r["ok"] for r in real)
    print(f"  >> SIN el nivel extremo: {okr}/{len(real)} = {100 * okr / len(real):.1f}%   |  tiempo medio {sum(r['seg'] for r in real) / len(real):.2f}s, máx {max(r['seg'] for r in real):.1f}s")
    cont = {}
    for r in res:
        for f in r["fallos"]:
            cont[f] = cont.get(f, 0) + 1
    print("  fallos por campo:", cont)
    # aciertos que dicen "confianza alta" pero están mal (el peor caso: error silencioso)
    silenciosos = [r for r in res if not r["ok"] and r["fallos"] != ["sin_lectura"] and r["confianza"] == "alta"]
    print(f"  errores silenciosos (confianza alta pero datos mal): {len(silenciosos)}")
    with open("/tmp/banco_resultado.json", "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
