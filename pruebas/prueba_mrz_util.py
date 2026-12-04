import io, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import escaner as E
from PIL import Image, ImageDraw, ImageFont, ImageFilter

def linea_mrz(apellidos, nombres, numero, nac, nacim, sexo, venc, pais="GTM"):
    l1 = ("P<" + pais + apellidos.replace(" ", "<") + "<<" + nombres.replace(" ", "<")).ljust(44, "<")[:44]
    doc = numero.ljust(9, "<")
    cuerpo = doc + str(E.digito_control(doc)) + nac + nacim + str(E.digito_control(nacim)) + sexo + venc + str(E.digito_control(venc))
    l2 = cuerpo + "<" * 14 + "0"
    l2 = l2[:43] + str(E.digito_control(l2[0:10] + l2[13:20] + l2[21:43]))
    return l1, l2

def pagina_sintetica():
    """Foto sintética de la página de datos (datos inventados)."""
    fuente = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 34)
    pequena = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 26)
    pagina = Image.new("RGB", (1400, 1000), (232, 236, 228)); d = ImageDraw.Draw(pagina)
    for y, t in ((60, "REPUBLICA DE GUATEMALA   PASAPORTE"), (140, "Apellidos / Surname: RAMIREZ LOPEZ"),
                 (190, "Fecha de nacimiento: 12 MAR/MAR 1995"), (240, "Fecha de emision: 16 ABR/APR 2025"),
                 (290, "Fecha de vencimiento: 15 ABR/APR 2030")):
        d.text((60, y), t, font=pequena, fill=(30, 30, 30))
    l1, l2 = linea_mrz("RAMIREZ LOPEZ", "KARLA PATRICIA", "A1234567", "GTM", "950312", "F", "300415")
    d.text((40, 840), l1, font=fuente, fill=(20, 20, 20)); d.text((40, 900), l2, font=fuente, fill=(20, 20, 20))
    pagina = pagina.filter(ImageFilter.GaussianBlur(0.7))
    buf = io.BytesIO(); pagina.save(buf, "JPEG", quality=80)
    return buf.getvalue()
