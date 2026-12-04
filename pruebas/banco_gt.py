"""Banco de pruebas 2: pasaportes de Guatemala SINTÉTICOS en malas condiciones.

Uso:  python pruebas/banco_gt.py [cantidad] [semilla]

Dibuja la página de datos (foto, etiquetas, datos impresos, código de barras y MRZ) y la degrada como lo
haría una foto de celular: brillo/reflejo sobre el inicio de la MRZ, recorte por la izquierda, sombra,
rotación, perspectiva, baja resolución, desenfoque, ruido, JPEG/PDF.

Un caso cuenta como ACIERTO solo si los 5 datos que la app necesita salen bien, ya combinados con lo que
llega en segundo plano (zona visual): nombre completo, número, nacionalidad, emisión y vencimiento.
"""
import io, os, sys, random, time, json, datetime as dt, threading
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont, ImageFilter
import escaner as E
from prueba_mrz_util import linea_mrz
from banco_ocr import APE, APE_RAROS, NOM, NOM_RAROS, a_bytes

D = "/usr/share/fonts/truetype/dejavu/"
MESES_ES = ["ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC"]
MESES_EN = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
CASADA = ["DEL CID", "DE LEON", "DE PAZ", "DE LA CRUZ", "DE MORALES", "DE ARRIAGA"]


def _txt_fecha(f):
    return f"{f.day} {MESES_ES[f.month - 1]} / {MESES_EN[f.month - 1]} {f.year % 100:02d}"


def caso(rng):
    pool_ap = APE if rng.random() < 0.6 else APE + APE_RAROS * 2
    pool_no = NOM if rng.random() < 0.6 else NOM + NOM_RAROS * 2
    ap = " ".join(dict.fromkeys(rng.sample(pool_ap, rng.choice([1, 2])))).strip()
    no = " ".join(dict.fromkeys(rng.sample(pool_no, rng.choice([1, 2, 3])))).strip()
    ap_visual = ap + (" " + rng.choice(CASADA) if rng.random() < 0.2 else "")
    doc = "".join(str(rng.randint(0, 9)) for _ in range(9))
    sexo = rng.choice("MF")
    nac = dt.date(rng.randint(1950, 2012), rng.randint(1, 12), rng.randint(1, 28))
    emi = dt.date(rng.randint(2019, 2025), rng.randint(1, 12), rng.randint(2, 28))
    anios = rng.choice([5, 10])
    ven = emi.replace(year=emi.year + anios) - dt.timedelta(days=1)
    f = lambda d: f"{d.year % 100:02d}{d.month:02d}{d.day:02d}"
    l1, l2 = linea_mrz(ap, no, doc, "GTM", f(nac), sexo, f(ven), "GTM")
    esperado = {"nombre": (no + " " + ap_visual).strip(), "numero": "110101" + doc, "nacionalidad": "Guatemala",
                "emision": emi.strftime("%d/%m/%Y"), "vencimiento": ven.strftime("%d/%m/%Y")}
    visual = {"ap": ap_visual, "no": no, "doc": doc, "nac": nac, "emi": emi, "ven": ven, "sexo": sexo}
    return l1, l2, visual, esperado


def dibujar(rng, l1, l2, v):
    W, H = 1224, 850
    fondo = rng.choice([(226, 236, 222), (236, 240, 230), (232, 236, 240), (244, 244, 238)])
    pag = Image.new("RGB", (W, H), fondo)
    d = ImageDraw.Draw(pag)
    # hoja clara de datos
    d.rectangle([330, 60, 1140, 640], fill=(250, 251, 248))
    # foto
    d.rectangle([55, 160, 330, 540], fill=rng.choice([(150, 120, 110), (110, 120, 140), (170, 160, 150)]))
    d.ellipse([120, 200, 270, 380], fill=(200, 160, 140))
    # código de barras 2D
    r2 = random.Random(5)
    for x in range(400, 1080, 8):
        if r2.random() < 0.5:
            d.rectangle([x, 518, x + 6, 628], fill=(10, 10, 10))
    verde = (30, 110, 70)
    pe = ImageFont.truetype(D + "DejaVuSans.ttf", 14)
    gr = ImageFont.truetype(D + "DejaVuSans-Bold.ttf", 21)
    tt = ImageFont.truetype(D + "DejaVuSans-Bold.ttf", 33)
    d.text((405, 72), "REPUBLICA DE GUATEMALA", font=tt, fill=(20, 60, 40))
    d.text((60, 120), "PASAPORTE / PASSPORT", font=gr, fill=verde)
    campos = [
        (405, 112, "Tipo / Type", "P", 405, 130),
        (540, 112, "País Emisor / Country Code", "GTM", 545, 130),
        (840, 112, "Pasaporte N. / Passport No.", "110101 " + v["doc"], 760, 130),
        (405, 168, "Apellidos / Surname", v["ap"], 405, 185),
        (405, 218, "Nombres / Given names", v["no"], 405, 235),
        (405, 268, "Nacionalidad / Nationality", "GUATEMALTECA", 405, 285),
        (405, 318, "Fecha de nacimiento / Date of Birth", _txt_fecha(v["nac"]), 405, 335),
        (805, 318, "Identidad No. / ID No.", v["doc"] + "0101", 805, 335),
        (405, 368, "Sexo / Sex", v["sexo"], 405, 385),
        (560, 368, "Lugar de nacimiento / Place of birth", "GUATEMALA GUATEMALA", 560, 385),
        (405, 418, "Fecha de Emisión / Date of issue", _txt_fecha(v["emi"]), 405, 435),
        (805, 418, "Autoridad / Authority", "DIRECTOR MIGRACION", 805, 435),
        (405, 458, "Fecha de vencimiento / Date of expiry", _txt_fecha(v["ven"]), 405, 475),
        (805, 458, "No. de Libreta / Booklet No.", "F" + str(rng.randint(1000000, 9999999)), 805, 475),
    ]
    for x, y, etq, val, xv, yv in campos:
        d.text((x, y), etq, font=pe, fill=verde)
        d.text((xv, yv), val, font=gr, fill=(15, 15, 15))
    # MRZ
    tam = rng.choice([34, 36, 38])
    fm = ImageFont.truetype(D + "DejaVuSansMono-Bold.ttf" if rng.random() < 0.5 else D + "DejaVuSansMono.ttf", tam)
    x0 = rng.randint(120, 160)
    y0 = 745
    d.text((x0, y0), l1, font=fm, fill=(15, 15, 18))
    d.text((x0, y0 + int(tam * 1.5)), l2, font=fm, fill=(15, 15, 18))
    return pag, x0


def brillo(rng, a, x0, severidad):
    """Reflejo del flash/ventana: mancha clara que se come el inicio de las líneas MRZ y parte de la hoja."""
    h, w = a.shape[:2]
    cx = x0 + rng.randint(-20, 60)
    cy = int(h * rng.uniform(0.80, 0.95))
    rx = rng.uniform(60, 130) * severidad
    ry = rng.uniform(60, 120) * severidad
    yy, xx = np.mgrid[0:h, 0:w]
    m = np.clip(1 - (((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2), 0, 1) ** 0.6
    a = a * (1 - m[..., None] * 0.97) + 255 * m[..., None] * 0.97
    if rng.random() < 0.5:  # segundo reflejo sobre los datos
        cx2, cy2 = rng.randint(500, 1000), rng.randint(120, 520)
        rx2, ry2 = rng.uniform(30, 70) * severidad, rng.uniform(25, 60) * severidad
        m2 = np.clip(1 - (((xx - cx2) / rx2) ** 2 + ((yy - cy2) / ry2) ** 2), 0, 1) ** 0.7
        a = a * (1 - m2[..., None] * 0.9) + 255 * m2[..., None] * 0.9
    return a


def degradar(rng, pag, x0):
    a = np.array(pag).astype(np.float32)
    nivel = rng.choices(["limpio", "suave", "medio", "malo", "extremo"], [1, 3, 4, 3, 1])[0]
    h, w = a.shape[:2]
    if nivel in ("suave", "medio", "malo", "extremo"):
        gx = np.linspace(rng.uniform(0.7, 1.0), rng.uniform(0.85, 1.05), w)[None, :, None]
        gy = np.linspace(rng.uniform(0.8, 1.0), rng.uniform(0.9, 1.05), h)[:, None, None]
        a = a * gx * gy
    # recorte por la izquierda: la MRZ empieza fuera de la foto (pierde k caracteres)
    corte = 0
    if nivel in ("medio", "malo", "extremo") and rng.random() < 0.45:
        corte = rng.randint(2, 6)
        px = int(corte * 22.0 + (x0 - 120 if x0 > 120 else 0))
        a[:, : max(px, 1)] = np.array([rng.randint(150, 230)] * 3, dtype=np.float32)   # tapa lo de la izquierda
    if nivel in ("malo", "extremo") and rng.random() < 0.55:
        a = brillo(rng, a, x0, 1.0 if nivel == "malo" else 1.4)
    ang = {"limpio": 0, "suave": rng.uniform(-1.5, 1.5), "medio": rng.uniform(-4, 4), "malo": rng.uniform(-6, 6), "extremo": rng.uniform(-8, 8)}[nivel]
    if nivel in ("medio", "malo", "extremo"):
        p = {"medio": 16, "malo": 30, "extremo": 42}[nivel]
        src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
        dst = src + np.float32([[rng.uniform(0, p), rng.uniform(0, p)], [-rng.uniform(0, p), rng.uniform(0, p)],
                                [-rng.uniform(0, p), -rng.uniform(0, p)], [rng.uniform(0, p), -rng.uniform(0, p)]])
        a = cv2.warpPerspective(a, cv2.getPerspectiveTransform(src, dst), (w, h), borderValue=(190, 190, 190))
    if ang:
        M = cv2.getRotationMatrix2D((w / 2, h / 2), ang, 1.0)
        a = cv2.warpAffine(a, M, (w, h), borderValue=(190, 190, 190))
    esc = {"limpio": 1.0, "suave": rng.uniform(0.85, 1.0), "medio": rng.uniform(0.65, 0.85), "malo": rng.uniform(0.5, 0.7), "extremo": rng.uniform(0.4, 0.55)}[nivel]
    if esc < 1:
        a = cv2.resize(a, (int(w * esc), int(h * esc)), interpolation=cv2.INTER_AREA)
    sig = {"limpio": 0, "suave": rng.uniform(0, 0.7), "medio": rng.uniform(0.5, 1.1), "malo": rng.uniform(0.9, 1.5), "extremo": rng.uniform(1.2, 1.9)}[nivel]
    if sig:
        a = cv2.GaussianBlur(a, (0, 0), sig)
    ruido = {"limpio": 0, "suave": 3, "medio": 6, "malo": 10, "extremo": 14}[nivel]
    if ruido:
        a = a + np.random.default_rng(rng.randint(0, 10 ** 6)).normal(0, ruido, a.shape)
    if nivel in ("malo", "extremo") and rng.random() < 0.5:
        a = 110 + (a - 110) * rng.uniform(0.6, 0.85)
    a = np.clip(a, 0, 255).astype(np.uint8)
    return Image.fromarray(a), nivel, corte


def fusionar(r, parcial):
    """Réplica de lo que hace la interfaz al llegar el segundo plano (para medir el resultado final)."""
    out = {"nombre": r.get("nombre_completo", ""), "numero": r.get("numero", ""),
           "nacionalidad": r.get("nacionalidad_nombre", ""), "vencimiento": r.get("vencimiento", ""), "emision": ""}
    p = parcial or {}
    if p.get("numero"):
        out["numero"] = p["numero"]
    if p.get("nombre_completo"):
        out["nombre"] = p["nombre_completo"]
    if p.get("nacionalidad_nombre") and not out["nacionalidad"]:
        out["nacionalidad"] = p["nacionalidad_nombre"]
    out["emision"] = p.get("emision") or ""
    return out


def correr(args):
    i, semilla = args
    rng = random.Random(semilla * 100003 + i)
    l1, l2, vis, esp = caso(rng)
    pag, x0 = dibujar(rng, l1, l2, vis)
    img, nivel, corte = degradar(rng, pag, x0)
    datos, fmt = a_bytes(rng, img, "medio" if nivel in ("malo", "extremo") else nivel)
    ev, parcial = threading.Event(), {}

    def cb(x):
        parcial.update(x)
        ev.set()
    t0 = time.perf_counter()
    try:
        r = E.escanear(datos, "x." + fmt, al_parcial=cb)
        t_mrz = time.perf_counter() - t0
        ev.wait(25)
    except Exception as e:
        r, t_mrz = {"ok": False, "error": repr(e)}, 0
    seg = time.perf_counter() - t0
    fallos = []
    if not r.get("ok"):
        fallos = ["sin_lectura"]
        got = {}
    else:
        got = fusionar(r, parcial)
        for k, v in esp.items():
            if str(got.get(k, "")).strip() != v:
                fallos.append(k)
    return {"i": i, "nivel": nivel, "fmt": fmt, "corte": corte, "ok": not fallos, "fallos": fallos, "seg": seg, "seg_mrz": t_mrz,
            "confianza": r.get("confianza"), "esperado": esp, "leido": got}


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    semilla = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    t0 = time.perf_counter()
    with ProcessPoolExecutor(max_workers=min(8, os.cpu_count() or 2)) as ex:
        res = list(ex.map(correr, [(i, semilla) for i in range(n)]))
    total = time.perf_counter() - t0
    ok = sum(r["ok"] for r in res)
    print(f"\nCASOS {n} | ACIERTOS (5 datos bien) {ok} | PRECISIÓN {100 * ok / n:.1f}%  (tiempo total {total:.0f}s)")
    for clave in ("nivel", "fmt", "corte"):
        for v in sorted({r[clave] for r in res}):
            g = [r for r in res if r[clave] == v]
            print(f"  {clave}={str(v):8s} {sum(r['ok'] for r in g):3d}/{len(g):3d}  {100 * sum(r['ok'] for r in g) / len(g):5.1f}%  media {sum(r['seg'] for r in g) / len(g):.1f}s")
    cont = {}
    for r in res:
        for f in r["fallos"]:
            cont[f] = cont.get(f, 0) + 1
    print("  fallos por campo:", cont)
    sil = [r for r in res if not r["ok"] and r["fallos"] != ["sin_lectura"] and r["confianza"] == "alta"]
    print(f"  errores silenciosos (confianza alta pero datos mal): {len(sil)}")
    with open("/tmp/banco_gt_resultado.json", "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=1, default=str)
