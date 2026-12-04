"""Pruebas del escáner con pasaportes SINTÉTICOS (datos inventados)."""
import io, os, random, sys, time, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import escaner as E
from PIL import Image, ImageDraw, ImageFont, ImageFilter

def linea_mrz(apellidos, nombres, numero, nac, nacim, sexo, venc, pais="GTM"):
    l1 = ("P<" + pais + apellidos.replace(" ", "<") + "<<" + nombres.replace(" ", "<")).ljust(44, "<")[:44]
    doc = numero.ljust(9, "<")
    cuerpo = doc + str(E.digito_control(doc)) + nac + nacim + str(E.digito_control(nacim)) + sexo + venc + str(E.digito_control(venc))
    opt = "<" * 14
    l2 = cuerpo + opt + "0"
    fin = E.digito_control(l2[0:10] + l2[13:20] + l2[21:43])
    l2 = l2[:43] + str(fin)
    assert len(l1) == len(l2) == 44, (len(l1), len(l2))
    return l1, l2

CASOS = [
    ("RAMIREZ LOPEZ", "KARLA PATRICIA", "A1234567", "GTM", "950312", "F", "300415"),
    ("DE LA CRUZ", "JOSE", "B7654321", "GTM", "880927", "M", "281102"),
    ("PEREZ", "ANA MARIA SOFIA", "C0O9I8Z7", "GTM", "010101", "F", "320630"),
]
ok = fallos = 0
def chk(cond, msg):
    global ok, fallos
    if cond: ok += 1
    else: fallos += 1; print("  FALLO:", msg)

print("== 1. MRZ limpia")
for ap, no, num, nac, nacim, sx, venc in CASOS:
    l1, l2 = linea_mrz(ap, no, num, nac, nacim, sx, venc)
    r = E.interpretar_mrz(l1, l2)
    chk(r["apellidos"] == ap and r["nombres"] == no, f"nombre {r['apellidos']}|{r['nombres']}")
    chk(r["numero"] == num, f"numero {r['numero']} != {num}")
    chk(r["vencimiento"] == f"{venc[4:]}/{venc[2:4]}/20{venc[:2]}", f"venc {r['vencimiento']}")
    chk(r["puntaje"] == 4, f"puntaje {r['puntaje']}")

print("== 2. Errores típicos del OCR")
l1, l2 = linea_mrz("RAMIREZ LOPEZ", "KARLA PATRICIA", "A1234567", "GTM", "950312", "F", "300415")
# '<' leído como K/C al final del nombre
r = E.interpretar_mrz(l1[:34] + "KKKKKKKKCKK", l2)
chk(r["nombres"] == "KARLA PATRICIA", f"relleno K: {r['nombres']!r}")
# letras en vez de números en fechas / dígitos de control
r = E.interpretar_mrz(l1, l2[:13] + "95O3I2" + l2[19:])
chk(r["nacimiento"] == "12/03/1995" or r["nacimiento"] == "12/03/1995" or r["nacimiento"].endswith("1995"), r["nacimiento"])
chk(r["vencimiento"] == "15/04/2030", r["vencimiento"])
# 1 dígito mal leído en el vencimiento (se corrige con el dígito de control)
mal = l2[:21] + "300415".replace("4", "9", 1) + l2[27:]
r = E.interpretar_mrz(l1, mal)
chk(r["vencimiento"] == "15/04/2030" and r["verificacion"]["vencimiento"], f"1 dígito: {r['vencimiento']}")
# O/0 en el número de pasaporte
l1b, l2b = linea_mrz("PEREZ", "ANA MARIA SOFIA", "C0O9I8Z7", "GTM", "010101", "F", "320630")
r = E.interpretar_mrz(l1b, l2b.replace("C0O9I8Z7", "COO9I8Z7"))   # 0 leído como O
chk(r["numero"] == "C0O9I8Z7" and r["verificacion"]["numero"], f"num 1 error {r['numero']}")
r = E.interpretar_mrz(l1b, l2b.replace("C0O9I8Z7", "COO9I827"))   # 2 errores: si se "corrige", debe quedar marcado
chk(r["numero"] == "C0O9I8Z7" or "numero" in r["corregidos"] or not r["verificacion"]["numero"], "2 errores sin marca")
chk(E.interpretar_mrz(l1b, l2b)["corregidos"] == [], "MRZ limpia no debe marcar correcciones")
# pierde '<' del relleno (43 caracteres)
r = E.interpretar_mrz(l1, l2[:30] + l2[31:])
chk(r["vencimiento"] == "15/04/2030" and r["verificacion"]["compuesto"], f"pierde <: {r['vencimiento']} {r['verificacion']}")
# agrega un '<' de más
r = E.interpretar_mrz(l1, l2[:30] + "<" + l2[30:])
chk(r["vencimiento"] == "15/04/2030", f"sobra <: {r['vencimiento']}")
# las dos líneas pegadas en una
r = E.encontrar_mrz("basura\n" + l1 + l2 + "\n")
chk(r and r["numero"] == "A1234567", "lineas pegadas")
# '<' como «
r = E.encontrar_mrz(l1.replace("<", "«") + "\n" + l2.replace("<", "«"))
chk(r and r["nombres"] == "KARLA PATRICIA", "« como <")

print("== 3. Fecha de emisión")
txt = "FECHA DE EMISION 16 ABR/APR 2025\nNACIMIENTO 12 MAR/MAR 1995\nVENCIMIENTO 15 ABR/APR 2030"
chk(E.buscar_emision(txt, "15/04/2030", "12/03/1995") == "16/04/2025", "emisión 5 años")
chk(E.buscar_emision("14/05/2010 y 22/09/2012", "15/04/2030", "12/03/1995") is None, "sin candidato -> None")
chk(E.buscar_emision("15 APR 2020", "15/04/2030", "01/01/1990") == "15/04/2020", "emisión 10 años")

print("== 4. Imagen completa con Tesseract (si hay)")
if E.estado_motor()["disponible"]:
    fuente = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 34)
    pequena = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 26)
    for variante in ("limpia", "ruido", "foto"):
        pagina = Image.new("RGB", (1400, 1000), (232, 236, 228))
        d = ImageDraw.Draw(pagina)
        d.text((60, 60), "REPUBLICA DE GUATEMALA   PASAPORTE", font=pequena, fill=(30, 30, 30))
        d.text((60, 140), "Apellidos / Surname: RAMIREZ LOPEZ", font=pequena, fill=(30, 30, 30))
        d.text((60, 190), "Fecha de nacimiento: 12 MAR/MAR 1995", font=pequena, fill=(30, 30, 30))
        d.text((60, 240), "Fecha de emision: 16 ABR/APR 2025", font=pequena, fill=(30, 30, 30))
        d.text((60, 290), "Fecha de vencimiento: 15 ABR/APR 2030", font=pequena, fill=(30, 30, 30))
        l1, l2 = linea_mrz("RAMIREZ LOPEZ", "KARLA PATRICIA", "A1234567", "GTM", "950312", "F", "300415")
        d.text((40, 840), l1, font=fuente, fill=(20, 20, 20))
        d.text((40, 900), l2, font=fuente, fill=(20, 20, 20))
        if variante == "ruido":
            pagina = pagina.filter(ImageFilter.GaussianBlur(0.9))
        if variante == "foto":
            pagina = pagina.rotate(1.5, expand=True, fillcolor=(120, 120, 120)).filter(ImageFilter.GaussianBlur(0.8))
            pagina = pagina.resize((1000, 760))
        buf = io.BytesIO(); pagina.save(buf, "JPEG", quality=70 if variante != "limpia" else 95)
        t = time.perf_counter()
        res = E.escanear(buf.getvalue(), "x.jpg", al_parcial=None)
        seg = time.perf_counter() - t
        if not res["ok"]:
            fallos += 1; print(f"  FALLO [{variante}]:", res["error"]); continue
        print(f"  [{variante}] {seg:.2f}s  {res['nombre_completo']} | {res['numero']} | venc {res['vencimiento']} | confianza {res['confianza']}")
        chk(res["nombre_completo"] == "KARLA PATRICIA RAMIREZ LOPEZ", f"nombre {res['nombre_completo']}")
        chk(res["vencimiento"] == "15/04/2030", f"venc {res['vencimiento']}")
        chk(res["numero"] == "A1234567", f"num {res['numero']}")
        if variante == "limpia":
            txt = E.leer_texto(E._preparar(pagina, 2000), "pagina")
            t = time.perf_counter()
            em = E.buscar_emision(txt, res["vencimiento"], res["nacimiento"])
            chk(em == "16/04/2025", f"emisión detectada {em}")
    print("  PDF:")
    pag = Image.open(io.BytesIO(buf.getvalue()))
    pdf = io.BytesIO(); Image.new("RGB", (10, 10)).save(pdf, "PDF")
    pagina = Image.new("RGB", (1400, 1000), "white"); dd = ImageDraw.Draw(pagina)
    dd.text((40, 840), l1, font=fuente, fill="black"); dd.text((40, 900), l2, font=fuente, fill="black")
    pdf = io.BytesIO(); pagina.save(pdf, "PDF", resolution=150)
    t = time.perf_counter(); res = E.escanear(pdf.getvalue(), "doc.pdf")
    chk(res["ok"] and res["numero"] == "A1234567", f"pdf {res}")
    print(f"  [pdf] {time.perf_counter()-t:.2f}s")
else:
    print("  (sin motor OCR, se omite)")

print(f"\nResultado: {ok} correctas, {fallos} con fallo")
sys.exit(1 if fallos else 0)
