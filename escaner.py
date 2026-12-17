"""
Escáner de pasaportes (zona MRZ) para la app Dream & Travel - Pasaportes.

Flujo rápido:
  1. Se recorta la franja inferior de la imagen (donde vive la MRZ) y se lee con OCR.
  2. Se reparan errores típicos del OCR usando los dígitos de control del pasaporte.
  3. En segundo plano se busca la fecha de emisión en el resto de la página
     (la MRZ no la trae; solo está en la parte visual del documento).

Motores de OCR (se usa el primero que esté disponible):
  - Tesseract (carpeta "tesseract" junto a la app, variable TESSERACT_CMD o PATH)
  - OCR integrado de Windows 10/11 (paquetes winrt, sin instalar programas)
"""
import asyncio
import datetime as dt
import io
import itertools
import os
import re
import shutil
import tempfile
import sys
import time

from PIL import Image, ImageFilter, ImageOps

try:
    import numpy as np
except ImportError:  # sin numpy se usa el modo básico (más lento y menos preciso)
    np = None

# --------------------------------------------------------------------------
# Utilidades de MRZ (ICAO 9303)
# --------------------------------------------------------------------------
_VALORES = {c: i for i, c in enumerate("0123456789")}
_VALORES.update({c: 10 + i for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ")})
_VALORES["<"] = 0
_PESOS = (7, 3, 1)

# Letras que el OCR suele confundir con números y viceversa
_A_NUM = {"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "Z": "2",
          "S": "5", "G": "6", "B": "8", "T": "7"}
_A_LETRA = {"0": "O", "1": "I", "2": "Z", "5": "S", "6": "G", "8": "B"}
# Alternativas por carácter para el número de pasaporte (alfanumérico)
_ALTERNAS = {"O": "0D", "0": "OD", "D": "0O", "Q": "0", "I": "1", "1": "I",
             "L": "1", "Z": "2", "2": "Z", "S": "5", "5": "S", "G": "6",
             "6": "G", "B": "8", "8": "B", "T": "7", "7": "T"}
_PARECIDOS_A_MENOR = "«‹〈＜≺⟨<"

PAISES = {
    "GTM": "Guatemala", "MEX": "México", "SLV": "El Salvador", "HND": "Honduras",
    "NIC": "Nicaragua", "CRI": "Costa Rica", "PAN": "Panamá", "COL": "Colombia",
    "VEN": "Venezuela", "ECU": "Ecuador", "PER": "Perú", "BOL": "Bolivia",
    "CHL": "Chile", "ARG": "Argentina", "URY": "Uruguay", "PRY": "Paraguay",
    "BRA": "Brasil", "DOM": "República Dominicana", "CUB": "Cuba",
    "USA": "Estados Unidos", "CAN": "Canadá", "ESP": "España", "FRA": "Francia",
    "DEU": "Alemania", "ITA": "Italia", "GBR": "Reino Unido", "PRT": "Portugal",
    "CHN": "China", "JPN": "Japón", "KOR": "Corea del Sur", "IND": "India",
    "BLZ": "Belice", "HTI": "Haití", "PRI": "Puerto Rico",
}

MESES = {"ENE": 1, "JAN": 1, "FEB": 2, "MAR": 3, "ABR": 4, "APR": 4, "MAY": 5,
         "JUN": 6, "JUL": 7, "AGO": 8, "AUG": 8, "SEP": 9, "SET": 9, "OCT": 10,
         "NOV": 11, "DIC": 12, "DEC": 12}


def digito_control(texto):
    total = 0
    for i, c in enumerate(texto):
        if c not in _VALORES:
            return None
        total += _VALORES[c] * _PESOS[i % 3]
    return total % 10


def _fecha_mrz(aaammdd, tipo):
    """Convierte AAMMDD de la MRZ a date. tipo: 'venc' (siglo 20xx) o 'nac'."""
    if not re.fullmatch(r"\d{6}", aaammdd or ""):
        return None
    aa, mm, dd = int(aaammdd[:2]), int(aaammdd[2:4]), int(aaammdd[4:])
    hoy = dt.date.today()
    if tipo == "venc":
        anio = 2000 + aa
    else:
        anio = 2000 + aa if aa <= hoy.year % 100 else 1900 + aa
    try:
        return dt.date(anio, mm, dd)
    except ValueError:
        return None


def _fmt(fecha):
    return fecha.strftime("%d/%m/%Y") if fecha else ""


def _limpiar_linea(linea):
    linea = linea.upper()
    for c in _PARECIDOS_A_MENOR:
        linea = linea.replace(c, "<")
    linea = re.sub(r"\s+", "", linea)
    return re.sub(r"[^A-Z0-9<]", "", linea)


def _forzar_digitos(texto):
    return "".join(_A_NUM.get(c, c) for c in texto)


def _forzar_letras(texto):
    return "".join(_A_LETRA.get(c, c) for c in texto)


_DIG_PARECIDOS = {"0": "68", "1": "47", "2": "7", "3": "85", "4": "19", "5": "683", "6": "058",
                  "7": "12", "8": "03569", "9": "48"}


def _alternativas_documento(doc, objetivo):
    """Busca la variante del nº de pasaporte cuyo dígito de control coincide.

    - Número casi todo dígitos (lo normal): solo se prueba UN cambio: letra->dígito parecido o
      dígito->dígito parecido (1/4, 5/6, 3/8...). Dígito->letra solo en la primera posición.
    - Número con muchas letras: hasta 2 cambios, solo si el resultado es único.
    Si hay dudas se deja tal cual leído y la app lo marca para revisar.
    """
    # Si el número "parece" letra + dígitos (R0001279) y la parte numérica trae letras parecidas a
    # dígitos (O, I, S...), se prefiere la versión con dígitos cuando también cuadra el control:
    # el dígito de control puede cuadrar por casualidad con la versión equivocada.
    cuerpo = doc.rstrip("<")
    if len(cuerpo) >= 7 and cuerpo[0].isalpha() and all(c.isdigit() or c in _A_NUM for c in cuerpo[1:]):
        forzado = cuerpo[0] + _forzar_digitos(cuerpo[1:]) + "<" * (len(doc) - len(cuerpo))
        if forzado != doc and digito_control(forzado) == objetivo:
            return forzado
    if digito_control(doc) == objetivo:
        return doc
    # Formato habitual: 0-2 letras de prefijo y el resto dígitos (R0001279, M7003600, 413701980).
    # Las letras que aparecen dentro de la parte numérica son dígitos mal leídos (O->0, I->1...).
    relleno = len(doc) - len(doc.rstrip("<"))
    base = doc.rstrip("<")
    for n_prefijo in (1, 0, 2):
        if len(base) - n_prefijo >= 6:
            cand = base[:n_prefijo] + _forzar_digitos(base[n_prefijo:]) + "<" * relleno
            if cand.isascii() and not any(c.isalpha() for c in cand[n_prefijo:len(base)]) and digito_control(cand) == objetivo:
                return cand
    if sum(c.isdigit() for c in doc) >= 7:
        aciertos = []
        for i, c in enumerate(doc):
            opciones = {x for x in _ALTERNAS.get(c, "") if x.isdigit()}
            if c.isdigit():
                opciones |= set(_DIG_PARECIDOS.get(c, ""))
                if i == 0:  # prefijo de letra leído como dígito (T->7, S->5...)
                    opciones |= {L for L, ds in _ALTERNAS.items() if L.isalpha() and c in ds}
            for o in opciones:
                cand = doc[:i] + o + doc[i + 1:]
                if digito_control(cand) == objetivo:
                    aciertos.append(cand)
        aciertos = list(dict.fromkeys(aciertos))
        return aciertos[0] if len(aciertos) == 1 else None
    idx = [i for i, c in enumerate(doc) if c in _ALTERNAS]
    for n in (1, 2):
        aciertos = []
        for pos in itertools.combinations(idx, n):
            opciones = [list(_ALTERNAS[doc[i]]) for i in pos]
            for combo in itertools.product(*opciones):
                cand = list(doc)
                for i, c in zip(pos, combo):
                    cand[i] = c
                cand = "".join(cand)
                if digito_control(cand) == objetivo:
                    aciertos.append(cand)
        aciertos = list(dict.fromkeys(aciertos))
        if len(aciertos) == 1:
            return aciertos[0]
        if len(aciertos) > 1:
            mas_numeros = max(sum(c.isdigit() for c in a) for a in aciertos)
            top = [a for a in aciertos if sum(c.isdigit() for c in a) == mas_numeros]
            if len(top) == 1:
                return top[0]
            return None
    return None


_SE_PARECEN = {"0": "689", "1": "7", "2": "7", "3": "8", "4": "9", "5": "68",
               "6": "058", "7": "12", "8": "03569", "9": "048"}


def _plausible(fecha, tipo):
    hoy = dt.date.today()
    if tipo == "venc":
        return hoy.year - 3 <= fecha.year <= hoy.year + 12
    return 1900 <= fecha.year <= hoy.year


def _corregir_fecha(seis, objetivo, tipo):
    """Corrige 1 dígito mal leído de una fecha (solo cambios entre dígitos parecidos)."""
    f = _fecha_mrz(seis, tipo)
    if digito_control(seis) == objetivo and f:
        return seis, False
    candidatos = []
    for i in range(6):
        for d in _SE_PARECEN.get(seis[i], ""):
            cand = seis[:i] + d + seis[i + 1:]
            fc = _fecha_mrz(cand, tipo)
            if digito_control(cand) == objetivo and fc and _plausible(fc, tipo):
                candidatos.append(cand)
    return (candidatos[0], True) if len(candidatos) == 1 else (None, False)


def _puntos_l2(l2):
    """Cuántos dígitos de control (de 4) cuadran en una línea 2 de 36/44 caracteres."""
    if len(l2) not in (36, 44):
        return -1
    pts = 0
    c1 = _forzar_digitos(l2[9])
    doc = l2[0:9]
    if c1.isdigit() and "?" not in doc:
        # estricto: sin "adivinar" el número (solo O->0), para que una línea desalineada no puntúe por suerte
        for cand in (doc, doc.replace("O", "0")):
            if digito_control(cand) == int(c1):
                pts += 1
                doc = cand
                break
    campos = []
    for ini, fin in ((13, 19), (21, 27)):
        txt, ctl = _forzar_digitos(l2[ini:fin]), _forzar_digitos(l2[fin])
        campos.append(txt + ctl)
        if txt.isdigit() and ctl.isdigit() and digito_control(txt) == int(ctl):
            pts += 1
    if len(l2) == 44:
        arma = doc + c1 + l2[10:13] + campos[0] + l2[20] + campos[1] + l2[28:42] + _forzar_digitos(l2[42:44])
        if _control_final_ok(arma):
            pts += 1
    return pts


def _calidad_l2(l2):
    """(controles OK, país conocido, sexo válido): sirve para desempatar reparaciones."""
    return (_puntos_l2(l2), l2[10:13] in PAISES, l2[20:21] in ("M", "F"))


def _reparar_un_caracter(l2, largo):
    """El OCR a veces inserta o pierde UN carácter. Prueba borrar/insertar y deja lo que cuadre."""
    base = _puntos_l2((l2 + "<" * largo)[:largo]) if len(l2) < largo else _puntos_l2(l2[:largo])
    if base >= 3:
        return None
    candidatos = []
    if len(l2) == largo + 1:
        candidatos = [l2[:i] + l2[i + 1:] for i in range(len(l2))]
    elif len(l2) == largo - 1:
        for i in range(0, largo):
            for ch in "<0O":
                candidatos.append(l2[:i] + ch + l2[i:])
    puntuados = {}
    for c in dict.fromkeys(candidatos):
        puntuados[c] = _calidad_l2(c)
    if not puntuados:
        return None
    top = max(puntuados.values())
    ganadores = [c for c, q in puntuados.items() if q == top]
    # se acepta con >=3 controles OK; si hay varios iguales, solo si coinciden en todo lo que se valida
    if top[0] >= 3 and top[0] > base and len(ganadores) <= 2:
        return ganadores[0]
    return None


def _alinear_izquierda(l1, l2, largo):
    """Línea cortada por la IZQUIERDA (recorte, brillo, dedo): se rellena con '?' al inicio.

    Solo se acepta si así cuadran los controles de las fechas y el país/sexo son válidos, y mejor
    que rellenando por la derecha. Devuelve (l1, l2) o None.
    """
    k = largo - len(l2)
    if not (1 <= k <= 8) or len(l2) < 28:
        return None
    izq = "?" * k + l2
    der = (l2 + "<" * k)[:largo]
    qi, qd = _calidad_l2(izq), _calidad_l2(der)
    if qi[0] < 2 or not qi[1] or not qi[2] or qi <= qd:
        return None
    k1 = largo - len(l1)
    if 1 <= k1 <= 5:
        l1 = "P<" + izq[10:13] + ("?" * k1 + l1)[5:]
    return l1, izq


_RE_ANCLA = re.compile(r"(?=(\d{6})(\d)([MF<])(\d{6})(\d))")


def _anclar_por_fechas(l2, largo):
    """Alinea la línea 2 usando los dos bloques de fechas con su dígito de control (nac + sexo + venc).

    Si el OCR metió basura al inicio o la línea está cortada por la izquierda, el bloque de fechas
    es la referencia: debe empezar en la posición 13. Devuelve la línea de `largo` o None."""
    mejor = None
    for m in _RE_ANCLA.finditer(l2):
        nac, c2, _sx, exp, c3 = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
        if digito_control(nac) == int(c2) and digito_control(exp) == int(c3):
            mejor = m.start()
            break
    if mejor is None:
        return None
    p = mejor
    cola = l2[p:]
    previo = l2[max(0, p - 13):p]
    previo = "?" * (13 - len(previo)) + previo
    linea = previo + cola
    return (linea + "<" * largo)[:largo]


def _alinear_l1(l1, pais, largo):
    """La línea 1 empieza con P<PAÍS. Si el inicio se perdió o se leyó mal (reflejo, recorte: 'TMLOPEZ...'),
    se detecta por la cola de la cabecera y se recoloca para que los nombres empiecen en la posición 5."""
    if len(pais) != 3 or pais not in PAISES:
        return l1
    cab = "P<" + pais
    if l1[:5] == cab:
        return l1
    for k in range(4, 0, -1):               # ¿empieza con la cola de la cabecera? ("M", "TM", "GTM", "<GTM")
        if l1.startswith(cab[-k:]) and len(l1) > k + 2:
            return (cab + l1[k:] + "<" * largo)[:largo]
    if sum(a == b for a, b in zip(l1[:5], cab)) >= 3:
        return cab + l1[5:]
    return l1


def _ajustar_largo(l1, l2, largo):
    """Iguala el largo de las líneas (el OCR suele perder o inventar caracteres)."""
    if len(l2) < largo:
        izq = _alinear_izquierda(l1, l2, largo)
        if izq:
            l1, l2 = izq
    l1 = (l1 + "<" * largo)[:largo] if len(l1) < largo else l1[:largo]
    if len(l2) == largo:
        return l1, l2
    fix = _reparar_un_caracter(l2, largo)
    if fix:
        return l1, fix
    # Anclaje por las fechas (después de probar el arreglo de 1 carácter, que es más fiable)
    base2 = (l2 + "<" * largo)[:largo] if len(l2) <= largo else l2[:largo]
    if _puntos_l2(base2) < 3:
        anc = _anclar_por_fechas(l2, largo)
        if anc and _calidad_l2(anc) > _calidad_l2(base2):
            if len(l1) < largo and 1 <= largo - len(l1) <= 5 and "?" in anc[:13]:
                l1 = "P<" + anc[10:13] + ("?" * (largo - len(l1)) + l1)[5:]
            return l1, anc
    if len(l2) > largo:
        exceso = len(l2) - largo
        zona = list(range(28, len(l2)))
        l2 = list(l2)
        for i in reversed(zona):
            if exceso and l2[i] == "<":
                del l2[i]
                exceso -= 1
        l2 = "".join(l2)[:largo]
        return l1, l2
    falta = largo - len(l2)
    for pos in range(28, largo - 1):
        cand = l2[:pos] + "<" * falta + l2[pos:]
        if _control_final_ok(cand):
            return l1, cand
    pos = l2.find("<", 28)
    pos = pos if pos != -1 else min(28, len(l2))
    return l1, l2[:pos] + "<" * falta + l2[pos:]


def _control_final_ok(l2):
    if len(l2) not in (36, 44) or "?" in l2:
        return False
    fin = int(l2[-1]) if l2[-1].isdigit() else None
    cuerpo = l2[0:10] + l2[13:20] + l2[21:-1]
    return fin is not None and digito_control(cuerpo) == fin


try:
    from nombres_comunes import NOMBRES as _NOMBRES, APELLIDOS as _APELLIDOS
except ImportError:  # el módulo es opcional
    _NOMBRES, _APELLIDOS = set(), set()


def _un_cambio(a, b):
    """True si a y b difieren en una sola letra (sustitución, inserción o borrado)."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    corto, largo = (a, b) if len(a) < len(b) else (b, a)
    return any(largo[:i] + largo[i + 1:] == corto for i in range(len(largo)))


def _corregir_token(token, lista, otras):
    """Corrige un nombre con 1 letra mal leída si hay UN solo nombre conocido parecido."""
    if len(token) < 4 or token in lista or token in otras:
        return token, False
    cercanos = {n for n in lista if _un_cambio(token, n)}
    return (cercanos.pop(), True) if len(cercanos) == 1 else (token, False)


def _separar_pegados(tokens):
    """El '<' que separa dos nombres a veces se lee como C/K/L/E/G: ANACISABEL -> ANA, ISABEL."""
    conocidos = _NOMBRES | _APELLIDOS
    salida = []
    for t in tokens:
        if len(t) >= 6 and t not in conocidos:
            for i in range(2, len(t) - 2):
                if t[i] in "CKLEGS" and t[:i] in conocidos and t[i + 1:] in conocidos:
                    salida.extend([t[:i], t[i + 1:]])
                    break
            else:
                salida.append(t)
        else:
            salida.append(t)
    return salida


_RELLENO = set("KCLGSEXZ<4I1OBQ0")


def _quitar_relleno(tokens):
    """El relleno '<<<<' suele leerse como K, C, L, G, S, E... al final del nombre."""
    while tokens:
        t = tokens[-1]
        solo_relleno = all(c in _RELLENO for c in t) or bool(re.search(r"([KCLGSEXZ4I1BQ])\1\1", t))
        if (solo_relleno and len(t) >= 3) or (len(t) <= 2 and all(c in "KCLGSEXZ" for c in t) and len(tokens) > 1):
            tokens.pop()
        else:
            break
    return tokens


def _limpiar_nombres(bruto):
    bruto = _forzar_letras(bruto)
    bruto = bruto.rstrip("<")
    bruto = re.sub(r"[<KCL]{4,}$", "", bruto).rstrip("<")
    if "<<" in bruto:
        apellidos, _, nombres = bruto.partition("<<")
    else:
        apellidos, nombres = bruto, ""
    ap = re.sub(r"<+", " ", apellidos).strip().split()
    no = _quitar_relleno(re.sub(r"<+", " ", nombres).strip().split())
    if not no and ap:  # sin nombres: el relleno cayó en los apellidos
        ap = _quitar_relleno(ap)
    # relleno pegado al final del último nombre (SOFIACK -> SOFIA)
    for lista_tokens in (no, ap):
        if lista_tokens:
            m = re.match(r"^(.{3,}?)(?:[KCL]{1,3})$", lista_tokens[-1])
            if m and lista_tokens[-1] not in _NOMBRES and lista_tokens[-1] not in _APELLIDOS \
                    and (m.group(1) in _NOMBRES or m.group(1) in _APELLIDOS):
                lista_tokens[-1] = m.group(1)
    # un '<' suelto entre dos palabras se lee a veces como K: "ABNERK ABIMAEL" -> "ABNER ABIMAEL"
    for lista_tokens in (no, ap):
        for i in range(len(lista_tokens) - 1):
            t = lista_tokens[i]
            if t.endswith("K") and len(t) >= 4 and t not in _NOMBRES and t not in _APELLIDOS and t[:-1] not in ("ISAA",):
                lista_tokens[i] = t[:-1]
    no = _separar_pegados(no)
    ap = _separar_pegados(ap)
    no = [_corregir_token(t, _NOMBRES, _APELLIDOS)[0] for t in no]
    ap = [_corregir_token(t, _APELLIDOS, _NOMBRES)[0] for t in ap]
    return " ".join(ap), " ".join(no)


def _distancia(a, b):
    return sum(x != y for x, y in zip(a, b)) + abs(len(a) - len(b))


def _corregir_pais(codigo, otro):
    """Si el código de país no existe, lo cambia por el parecido (1 letra de diferencia)."""
    if codigo in PAISES or len(codigo) != 3:
        return codigo
    cercanos = [c for c in PAISES if _distancia(c, codigo) == 1]
    if len(cercanos) == 1:
        return cercanos[0]
    if otro in cercanos:  # país emisor y nacionalidad casi siempre coinciden
        return otro
    return codigo


def interpretar_mrz(l1, l2):
    """Interpreta dos líneas MRZ (pasaporte TD3 de 44 o TD2 de 36). Devuelve dict o None."""
    mayor = max(len(l1), len(l2))
    if mayor > 40:
        return _interpretar(l1, l2, 44)
    if mayor <= 36 or len(l2) < 28:
        return _interpretar(l1, l2, 36)
    # 37-40 caracteres: puede ser un TD3 cortado por la izquierda o un TD2 con ruido: gana el que mejor cuadre
    a, b = _interpretar(l1, l2, 44), _interpretar(l1, l2, 36)
    if a and b:
        return a if a["puntaje"] > b["puntaje"] else b
    return a or b


def _interpretar(l1, l2, largo):
    exacto = len(l1) == largo and len(l2) == largo
    l1, l2 = _ajustar_largo(l1, l2, largo)
    if "?" in l1:  # inicio de la línea 1 perdido: se rellena con "<" (los nombres empiezan en la posición 5)
        l1 = l1.replace("?", "<")
    l1 = _alinear_l1(l1, _forzar_letras(l2[10:13]), largo)
    if len(l2) == 44:
        l2 = l2[:42] + _forzar_digitos(l2[42:])
    if l1[0] != "P" and l1[0] != "V":
        l1 = "P" + l1[1:]

    linea1_alineada, linea2_alineada = l1, l2
    pais_emisor = _forzar_letras(l1[2:5])
    apellidos, nombres = _limpiar_nombres(l1[5:])

    nac = _corregir_pais(_forzar_letras(l2[10:13]), pais_emisor)
    pais_emisor = _corregir_pais(pais_emisor, nac)
    c1 = _forzar_digitos(l2[9])
    c2 = _forzar_digitos(l2[19])
    c3 = _forzar_digitos(l2[27])
    nac_txt = _forzar_digitos(l2[13:19])
    exp_txt = _forzar_digitos(l2[21:27])
    sexo = l2[20] if l2[20] in "MF<" else {"H": "M", "N": "M", "W": "M", "E": "F", "P": "F", "T": "F"}.get(l2[20], "<")
    doc = l2[0:9]

    verif = {"numero": False, "nacimiento": False, "vencimiento": False, "compuesto": False}
    corregidos = []

    obj1 = int(c1) if c1.isdigit() else None
    doc_parcial = doc if "?" in doc else ""
    if obj1 is not None and not doc_parcial:
        mejor = _alternativas_documento(doc, obj1)
        if mejor is not None:
            if mejor != doc:
                corregidos.append("numero")
            doc, verif["numero"] = mejor, True
    obj2 = int(c2) if c2.isdigit() else None
    if obj2 is not None:
        fix, cambio = _corregir_fecha(nac_txt, obj2, "nac")
        if fix:
            nac_txt, verif["nacimiento"] = fix, True
            if cambio:
                corregidos.append("nacimiento")
    obj3 = int(c3) if c3.isdigit() else None
    if obj3 is not None:
        fix, cambio = _corregir_fecha(exp_txt, obj3, "venc")
        if fix:
            exp_txt, verif["vencimiento"] = fix, True
            if cambio:
                corregidos.append("vencimiento")

    cabeza = doc + c1 + nac + nac_txt + c2 + sexo + exp_txt + c3
    l2_corr = cabeza + l2[28:]
    verif["compuesto"] = _control_final_ok(l2_corr)
    if not verif["compuesto"] and len(l2) == 44:
        # el OCR confunde el relleno "<" con K, C, L, S...: se prueba dejando solo el nº personal inicial
        resto = l2[28:42]
        i = resto.find("<")
        if i != -1:
            prueba = cabeza + resto[:i] + "<" * (len(resto) - i) + l2[42:]
            if _control_final_ok(prueba):
                l2_corr, verif["compuesto"] = prueba, True

    venc = _fecha_mrz(exp_txt, "venc")
    nacim = _fecha_mrz(nac_txt, "nac")
    numero = "" if doc_parcial else doc.replace("<", "")
    if not venc and not (apellidos or nombres):
        return None

    puntaje = sum(1 for v in verif.values() if v)
    return {
        "apellidos": apellidos,
        "nombres": nombres,
        "nombre_completo": " ".join(p for p in (nombres, apellidos) if p),
        "numero": numero,
        "tipo": l1[0],
        "pais_emisor": pais_emisor,
        "nacionalidad": nac,
        "nacionalidad_nombre": PAISES.get(nac, ""),
        "nacimiento": _fmt(nacim),
        "sexo": sexo if sexo != "<" else "",
        "vencimiento": _fmt(venc),
        "verificacion": verif,
        "corregidos": corregidos,
        "puntaje": puntaje,
        "exacto": exacto,
        "_l1": linea1_alineada,
        "_l2": linea2_alineada,
        "_doc_parcial": doc_parcial,
        "_c1": c1,
        "_c3": c3,
        "_l2_corr": l2_corr,
    }


def encontrar_mrz(texto):
    """Busca las dos líneas MRZ dentro del texto reconocido por el OCR."""
    lineas = [_limpiar_linea(l) for l in texto.splitlines()]
    cand = []
    for l in lineas:
        if len(l) >= 10 and (l.count("<") >= 2 or l.startswith("P")):
            # Línea doble pegada por el OCR
            if 80 <= len(l) <= 92:
                mitad = 44 if len(l) >= 86 else 36
                cand.extend([l[:mitad], l[mitad:]])
            else:
                cand.append(l)
    mejor = None
    for i in range(len(cand) - 1):
        a, b = cand[i], cand[i + 1]
        if (a.startswith("P") or a.startswith("V") or "<<" in a) and len(b) >= 26:
            if b.count("<") >= 1 or sum(c.isdigit() for c in b) >= 10:
                res = interpretar_mrz(a, b)
                if res and (mejor is None or (res["puntaje"], res.get("exacto", False)) >= (mejor["puntaje"], mejor.get("exacto", False))):
                    mejor = res
    return mejor


# --------------------------------------------------------------------------
# Fecha de emisión (zona visual del pasaporte)
# --------------------------------------------------------------------------
_RE_TEXTO = re.compile(
    r"(\d{1,2})\s*[\/\-\.]?\s*([A-ZÁÉ]{3,4})(?:\s*\/\s*[A-Z]{3,4})?\s*[\/\-\.]?\s*(\d{4})", re.I)
_RE_TEXTO2 = re.compile(r"(\d{1,2})\s*([A-ZÁÉ]{3,4})\s*/\s*[A-ZÁÉ]{3,4}\s*(\d{2})(?!\d)", re.I)
_RE_NUM = re.compile(r"(\d{1,2})\s*[\/\-\.]\s*(\d{1,2})\s*[\/\-\.]\s*(\d{4})")
_RE_NUM_ESP = re.compile(r"(?<!\d)(\d{2}) ([0-9OQ]{2}) (\d{4})(?!\d)")   # pasaporte español: "17 07 2019"


_TODOS_MESES = list(MESES)


def _mes_de(token):
    """Mes por su abreviatura; tolera UNA letra mal leída (JUT -> JUL) si solo hay un mes posible."""
    t = token.upper()[:3]
    if t in MESES:
        return MESES[t]
    if len(t) == 3:
        cerca = {MESES[m] for m in _TODOS_MESES if len(m) == 3 and sum(a != b for a, b in zip(m, t)) == 1}
        if len(cerca) == 1:
            return cerca.pop()
    return None


def _fechas_en_texto(texto):
    fechas = set()
    for d, m, a in _RE_TEXTO.findall(texto):
        mes = _mes_de(m)
        if mes:
            try:
                fechas.add(dt.date(int(a), mes, int(d)))
            except ValueError:
                pass
    for d, m, a in _RE_TEXTO2.findall(texto):  # formato bilingüe: 10 JUN / JUN 24
        mes = _mes_de(m)
        if mes:
            aa = int(a)
            anio = 2000 + aa if aa <= (dt.date.today().year % 100) + 12 else 1900 + aa
            try:
                fechas.add(dt.date(anio, mes, int(d)))
            except ValueError:
                pass
    for d, m, a in _RE_NUM.findall(texto):
        try:
            fechas.add(dt.date(int(a), int(m), int(d)))
        except ValueError:
            pass
    for d, m, a in _RE_NUM_ESP.findall(texto):
        try:
            fechas.add(dt.date(int(a), int(m.replace("O", "0").replace("Q", "0")), int(d)))
        except ValueError:
            pass
    return fechas


def _a_fecha(txt):
    try:
        return dt.datetime.strptime(txt, "%d/%m/%Y").date()
    except (ValueError, TypeError):
        return None


def buscar_emision(texto, vencimiento_txt, nacimiento_txt):
    """Elige la fecha de emisión entre las fechas legibles de la página.

    Un pasaporte vigente se emite 5 o 10 años antes del vencimiento (con pocos días
    de diferencia). Solo se devuelve una fecha si encaja en ese patrón; si no, se
    deja vacía para que se escriba a mano (no se inventa ningún dato).
    """
    venc, nac = _a_fecha(vencimiento_txt), _a_fecha(nacimiento_txt)
    if not venc:
        return None
    mejor, mejor_dif = None, None
    for f in _fechas_en_texto(texto):
        if f == venc or f == nac or f >= venc:
            continue
        for anios in (5, 10, 6):
            try:
                objetivo = venc.replace(year=venc.year - anios)
            except ValueError:
                objetivo = venc.replace(year=venc.year - anios, day=28)
            dif = abs((f - objetivo).days)
            if dif <= 4 and (mejor_dif is None or dif < mejor_dif):
                mejor, mejor_dif = f, dif
    return _fmt(mejor) if mejor else None



# --------------------------------------------------------------------------
# Zona visual (los datos impresos arriba): número, nombres completos, fechas
# --------------------------------------------------------------------------
_PARTICULAS = {"DE", "DEL", "LA", "LAS", "LOS", "Y", "DA", "DI", "DO", "EL", "LE", "AL", "VAN", "VON", "MC", "SAN"}
_GENTILICIOS = {"GUATEMALTECA": "Guatemala", "GUATEMALTECO": "Guatemala", "SALVADOREÑA": "El Salvador",
                "HONDUREÑA": "Honduras", "MEXICANA": "México", "COSTARRICENSE": "Costa Rica",
                "NICARAGÜENSE": "Nicaragua", "PANAMEÑA": "Panamá", "COLOMBIANA": "Colombia",
                "ESTADOUNIDENSE": "Estados Unidos", "ESPAÑOLA": "España"}


def _tokens_nombre(linea, pistas=()):
    """Palabras en mayúsculas al inicio de la línea; se corta en la primera basura (minúsculas, símbolos).
    `pistas`: palabras leídas en la MRZ; permiten aceptar 'Lopez' (mayúsculas mal leídas) si coinciden con una."""
    toks = []
    for t in linea.replace("|", " ").split():
        t2 = t.strip(".,;:_-'\"")
        # "CiD": letras con una sola minúscula por error del OCR se aceptan en mayúsculas
        if re.fullmatch(r"[A-Za-zÁÉÍÓÚÑÜáéíóúñü]{3,}", t2) and sum(c.islower() for c in t2) <= 1 and t2[0].isupper() and not t2.islower():
            t2 = t2.upper()
        if (re.fullmatch(r"[A-Za-zÁÉÍÓÚÑÜáéíóúñü]{3,}", t2) and not t2.isupper() and t2[0].isupper()
                and any(_parecidos(t2.upper(), q) for q in pistas)):
            t2 = t2.upper()
        if t2 in _PARTICULAS or re.fullmatch(r"[A-ZÁÉÍÓÚÑÜ]{2,}", t2):
            toks.append(t2)
        else:
            break
    while toks and len(toks[-1]) <= 2 and toks[-1] not in _PARTICULAS:
        toks.pop()
    while toks and toks[-1] in _PARTICULAS:
        toks.pop()
    return toks if any(len(t) >= 3 for t in toks) else []


def _numeros_posibles(texto):
    cands = []
    for m in re.finditer(r"(?<!\d)(\d{9})(?!\d)", texto):
        cands.append(m.group(1))
    for m in re.finditer(r"(?<!\d)(\d{9})\d{4}(?!\d)", texto):
        cands.append(m.group(1))
    return list(dict.fromkeys(cands))


def _largos_posibles(texto):
    """Número impreso de 15 dígitos (pasaporte nuevo): 6 de prefijo + los 9 de la MRZ; el OCR suele partirlo con un espacio."""
    out = []
    for m in re.finditer(r"(?<!\d)(\d(?: ?\d){5}) ?(\d{9})(?!\d)", texto):
        out.append(m.group(1).replace(" ", "") + m.group(2))
    return out


def _cui_posibles(texto):
    return [m.group(1) for m in re.finditer(r"(?<!\d)(\d{13})(?!\d)", texto)]


_PASADAS_VISUALES = ((0.28, 2, "bloque"), (0.20, 3, "bloque"), (0.28, 2, "columnas"))


def _binaria_local(zona):
    """Blanco/negro con umbral local (sombras y reflejos): el texto oscuro sobre fondo desigual se lee mejor."""
    if np is None:
        return zona
    a = np.asarray(zona, dtype=np.float32)
    fondo = np.asarray(zona.filter(ImageFilter.GaussianBlur(max(8, zona.width // 40))), dtype=np.float32)
    return Image.fromarray(np.where(a > fondo - 14, 255, 0).astype(np.uint8))


def _zona_visual_textos(img, pasadas=_PASADAS_VISUALES, variante="normal", limite=None):
    """OCR de la zona de datos (sin la MRZ), ampliada y en varias pasadas: lo que una no lee, otra sí."""
    g = ImageOps.grayscale(img)
    textos = []
    for x0, esc, modo in pasadas:
        if limite is not None and time.perf_counter() > limite:
            break   # segundo plano con tope de tiempo: mejor lo que ya se leyó que hacer esperar
        zona = g.crop((int(g.width * x0), int(g.height * 0.04), g.width, int(g.height * 0.66)))
        esc = max(1, min(esc, int(3200 / max(zona.width, 1))))
        zona = zona.resize((zona.width * esc, zona.height * esc), Image.LANCZOS)
        if variante == "agudo":
            zona = ImageOps.autocontrast(zona.filter(ImageFilter.UnsharpMask(2, 220, 2)), cutoff=1)
        elif variante == "binaria":
            zona = _binaria_local(ImageOps.autocontrast(zona, cutoff=1))
        else:
            zona = ImageOps.autocontrast(zona, cutoff=1)
        try:
            t = leer_texto(zona, modo)
        except Exception:
            t = ""
        if t.strip():
            textos.append(t)
    return textos


def _nombres_de_texto(texto, pistas=(), pistas_ap=(), pistas_no=()):
    lineas = [re.sub(r"\s+", " ", l).strip() for l in texto.splitlines()]
    lineas = [l for l in lineas if l]
    prohibido = ("REPUBLICA", "GUATEMALA", "PASAPORTE", "PASSPORT", "NACIONALIDAD", "DIRECTOR", "MIGRACION")

    def toks(j):
        t = _tokens_nombre(lineas[j], pistas)
        pegado = lineas[j].upper().replace(" ", "")
        if not t or any(w in prohibido or w in _GENTILICIOS for w in t) or any(w in pegado for w in ("REPUBLICA", "GUATEMALA", "PASSPORT", "MIGRACION")):
            return []
        return t
    i_ap = i_no = None
    for i, l in enumerate(lineas):
        low = l.lower()
        if i_ap is None and re.search(r"surn|urname|llidos|lidos|pellid|hiidos", low):
            i_ap = i
        elif i_no is None and re.search(r"nombres|nombre|given|grven|gi ?ven|ven names", low):
            i_no = i
    ap, no, j_ap = [], [], None
    if i_ap is not None:
        tope = min(i_ap + 3, len(lineas))
        if i_no is not None and i_no > i_ap:
            tope = min(tope, i_no)   # pasada la etiqueta "Nombres" ya no son apellidos
        for j in range(i_ap + 1, tope):
            if toks(j):
                ap, j_ap = toks(j), j
                break
        # los apellidos pueden venir en la misma línea que la etiqueta ("DEL Cit / Surname")
        if not ap:
            ap = toks(i_ap)
            j_ap = i_ap if ap else None
    if j_ap is not None or i_no is not None:
        ini = (i_no if i_no is not None else j_ap)
        for j in range(ini + 1, min(ini + 3, len(lineas))):
            if toks(j) and j != j_ap:
                no = toks(j)
                break
    if not ap and i_no is not None:   # etiqueta de apellidos no leída: línea justo antes de "Nombres"
        for j in range(i_no - 1, max(-1, i_no - 3), -1):
            if toks(j):
                ap = toks(j)
                break
    if not (ap and no):
        # sin etiquetas legibles (letra pequeña): apellidos y nombres son las dos líneas de texto que
        # van justo antes de la nacionalidad (GUATEMALTECA...) y después del encabezado
        for k, l in enumerate(lineas):
            if any(g in l.upper() for g in _GENTILICIOS) and k >= 2:
                cand = []
                for j in range(k - 1, max(-1, k - 5), -1):
                    t = toks(j)
                    if t and not re.search(r"\d{5,}", lineas[j]):
                        cand.append(t)
                    if len(cand) == 2:
                        break
                if len(cand) == 2:
                    if not no:
                        no = cand[0]
                    if not ap:
                        ap = cand[1]
                elif len(cand) == 1 and not no and ap:
                    no = cand[0]
                elif len(cand) == 1 and not ap and not no:
                    # una sola línea legible: ¿apellidos o nombres? se decide por las palabras de la MRZ
                    a_ap = sum(1 for t in cand[0] if any(_parecidos(t, q) for q in pistas_ap))
                    a_no = sum(1 for t in cand[0] if any(_parecidos(t, q) for q in pistas_no))
                    if a_no > a_ap:
                        no = cand[0]
                    else:
                        ap = cand[0]

                break
    return ap, no


def leer_zona_visual(img, textos=None, pistas=(), pistas_ap=(), pistas_no=()):
    """Datos impresos: {numeros, apellidos, nombres, nacionalidad, fechas, textos}. Todo opcional."""
    from collections import Counter
    limite = time.perf_counter() + _PRESUPUESTO_VISUAL_SEG
    if textos is None:
        textos = _zona_visual_textos(img, limite=limite)
        # fotos malas: si falta algo importante se repite con la imagen realzada / en blanco y negro local
        for variante, pas in (("agudo", ((0.28, 3, "bloque"),)), ("binaria", ((0.28, 2, "bloque"), (0.22, 3, "columnas")))):
            ap0, no0 = zip(*[_nombres_de_texto(t, pistas) for t in textos]) if textos else ((), ())
            falta = (not any(_numeros_posibles(t) for t in textos) or not any(ap0) or not any(no0)
                     or len(set().union(*[_fechas_en_texto(t) for t in textos])) < 3)
            if not falta:
                break
            textos += _zona_visual_textos(img, pas, variante, limite=limite)
    elif isinstance(textos, str):
        textos = [textos]
    numeros, fechas, nac = Counter(), set(), ""
    largos, cuis, alfa = Counter(), Counter(), Counter()
    votos_ap, votos_no = Counter(), Counter()
    for t in textos:
        for n in _largos_posibles(t):
            largos[n] += 1
        for m in re.finditer(r"(?<![A-Z0-9])([A-Z0-9]{9})(?![A-Z0-9])", t.upper()):
            tk = m.group(1)
            if sum(c.isalpha() for c in tk) >= 1 and sum(c.isdigit() for c in tk) >= 2:
                alfa[tk] += 1
        for c in _cui_posibles(re.sub(r"(?<=\d) (?=\d)", "", t)):
            cuis[c] += 1
        for n in _numeros_posibles(t):
            numeros[n] += 1
        fechas |= _fechas_en_texto(t)
        ap, no = _nombres_de_texto(t, pistas, pistas_ap, pistas_no)
        if ap:
            votos_ap[" ".join(ap)] += 1
        if no:
            votos_no[" ".join(no)] += 1
        for pal in re.findall(r"[A-ZÁÉÍÓÚÑÜ]{6,}", t):
            if pal in _GENTILICIOS:
                nac = _GENTILICIOS[pal]
    # entre lecturas distintas gana la más votada y, a igualdad, la más larga (la MRZ y el OCR suelen recortar)
    mejor = lambda c: max(c, key=lambda k: (c[k], len(k))) if c else ""
    return {"numeros": [n for n, _ in numeros.most_common()], "numeros_n": dict(numeros),
            "largos": dict(largos), "cuis": dict(cuis), "alfa": dict(alfa), "apellidos": mejor(votos_ap), "nombres": mejor(votos_no),
            "nacionalidad": nac, "fechas": fechas, "textos": textos}


_RE_MES_ANIO = re.compile(r"(?<![A-Za-z])([A-Za-z]{3})[\s'\"°.]{0,2}(\d{2})(?!\d)")


def emision_desde_visual(vis, vencimiento_txt, nacimiento_txt):
    """Emisión desde la zona visual: fecha completa si el OCR la leyó; si el día salió ilegible
    ("? DIC / DEC 22"), se deduce con la regla de Guatemala (vence 5 o 10 años después, un día antes)."""
    venc = _a_fecha(vencimiento_txt)
    if not venc:
        return None
    for t in vis["textos"]:
        e = buscar_emision(t, vencimiento_txt, nacimiento_txt)
        if e:
            return e
    e = buscar_emision(" ".join(_fmt(f) for f in vis["fechas"]), vencimiento_txt, nacimiento_txt)
    if e:
        return e
    for anios in (5, 10):
        try:
            base = venc.replace(year=venc.year - anios) + dt.timedelta(days=1)
        except ValueError:
            base = venc.replace(year=venc.year - anios, day=28) + dt.timedelta(days=1)
        nombres_mes = [k for k, m in MESES.items() if m == base.month and len(k) == 3]
        for t in vis["textos"]:
            for mes_txt, aa in _RE_MES_ANIO.findall(t):
                if int(aa) == base.year % 100 and any(sum(x != y for x, y in zip(mes_txt.upper(), n)) <= 1 for n in nombres_mes):
                    return _fmt(base)
    return None


def emision_deducida(vencimiento_txt):
    """Último recurso cuando la emisión impresa no se pudo leer: el pasaporte vigente de Guatemala dura 5 años
    y vence un día antes del aniversario de la emisión. Siempre se avisa a la persona para que lo verifique."""
    venc = _a_fecha(vencimiento_txt)
    if not venc:
        return None
    try:
        base = venc.replace(year=venc.year - 5) + dt.timedelta(days=1)
    except ValueError:
        base = venc.replace(year=venc.year - 5, day=28) + dt.timedelta(days=1)
    return _fmt(base)


def _lev(a, b):
    """Distancia de edición (inserciones, borrados y cambios)."""
    ant = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        act = [i]
        for j, y in enumerate(b, 1):
            act.append(min(ant[j] + 1, act[j - 1] + 1, ant[j - 1] + (x != y)))
        ant = act
    return ant[-1]


def _parecidos(a, b):
    if a == b:
        return True
    if len(a) < 4 or len(b) < 4:
        return False
    return _lev(a, b) <= (2 if min(len(a), len(b)) >= 7 else 1)


def _nombre_coincide(mrz_tokens, vis_tokens):
    """Fracción de las palabras de la MRZ que aparecen (±1 letra) en la zona visual."""
    if not mrz_tokens:
        return 0.0
    ok = sum(1 for t in mrz_tokens if any(_parecidos(t, v) for v in vis_tokens))
    return ok / len(mrz_tokens)


def _token_bueno(t):
    return t in _PARTICULAS or (len(t) >= 3 and re.search(r"[AEIOUY]", t) is not None)


def _fusionar_campo(m, v, textos=()):
    """Combina las palabras de la MRZ (m) y de la zona visual (v) para un mismo campo (apellidos o nombres).

    La MRZ recorta nombres largos y no trae el apellido de casada; el OCR visual a veces se come palabras.
    Si una lectura contiene a la otra (±1 letra por palabra) gana la más completa; si chocan, la visual."""
    if not v:
        return list(m)
    if not m:
        return list(v)
    busca = lambda t, lista: next((x for x in lista if _parecidos(t, x)), None)
    v_en_m = all(busca(t, m) for t in v)
    m_en_v = all(busca(t, v) for t in m)
    if v_en_m and (len(m) >= len(v) or not m_en_v):
        base, otra = list(m), v
    elif m_en_v:
        base, otra = list(v), m
    else:
        # chocan: la impresa solo gana si es al menos tan completa como la MRZ (si no, el OCR se comió letras: LES por MORALES)
        confirmadas = sum(1 for t in m if busca(t, v))
        if sum(map(len, v)) >= sum(map(len, m)) and all(_token_bueno(t) for t in v) and confirmadas >= len(m) / 2.0:
            return list(v)
        return list(m)
    # palabra por palabra: la más larga (el OCR pierde letras con más frecuencia de las que inventa)
    def votos(palabra):
        return sum(1 for tx in textos if re.search(r"(?<![A-ZÁÉÍÓÚÑ])" + re.escape(palabra) + r"(?![A-ZÁÉÍÓÚÑ])", tx))
    out = []
    for t in base:
        x = busca(t, otra)
        if x and len(x) > len(t) and _token_bueno(x):
            out.append(x)
        elif x and x != t and len(x) == len(t) and _token_bueno(x) and votos(x) >= 3 and votos(t) == 0:
            out.append(x)   # la MRZ confundió una letra (X/J, B/8...) y el texto impreso lo repite en varias lecturas
        else:
            out.append(t)
    return out


def mejorar_con_zona_visual(res, vis, ctx=None):
    """Completa/confirma `res` con la zona visual. Devuelve dict solo con lo que cambia (para la app)."""
    ctx = ctx or {}
    cambios = {}
    # --- número de pasaporte: cada candidato impreso recibe un voto por cada lectura de la MRZ con la que es
    #     compatible (dígito de control y caracteres que sí se leyeron)
    c1 = ctx.get("c1", "")
    verificado = res.get("verificacion", {}).get("numero")
    dudoso = (not verificado) or ("numero" in res.get("corregidos", []))
    if res.get("numero") in vis["numeros"] and verificado:
        cambios["numero_verificado"] = True   # coincide con lo impreso: confirmado por dos vías
    elif dudoso or (vis["numeros"] and sum(vis.get("numeros_n", {}).get(c, 1) for c in vis["numeros"]) >= 2):
        # (el control del número lo pasa un número falso 1 de cada 10 veces: si lo impreso, repetido, dice otra cosa
        #  y cumple el mismo control, manda lo impreso)
        docs = list(ctx.get("docs") or []) or [(ctx.get("doc_parcial") or res.get("numero", ""), c1)]
        puntos = {}
        for c in vis["numeros"]:
            sup = 0
            for d, c1_r in docs:
                if not c1_r.isdigit() or digito_control(c) != int(c1_r):
                    continue
                d9 = (d + "?" * 9)[:9]
                conocidos = [(a, b) for a, b in zip(d9, c) if a != "?"]
                if sum(1 for a, b in conocidos if a == b) >= min(3, len(conocidos)):
                    sup += 1
            if sup and (dudoso or vis.get("numeros_n", {}).get(c, 1) >= 2):
                puntos[c] = (sup, vis.get("numeros_n", {}).get(c, 1))
        if puntos:
            orden = sorted(puntos.items(), key=lambda kv: kv[1], reverse=True)
            if len(orden) == 1 or orden[0][1] > orden[1][1]:
                cambios["numero"] = orden[0][0]
                cambios["numero_verificado"] = True
    # --- número con letras (p. ej. XDD381123): el dígito de control lo pasa un número falso 1 de cada 10 veces y el
    #     OCR confunde D/O, 1/I, 8/S...; si el número impreso (repetido en varias pasadas) también cumple el
    #     dígito de control y se parece a lo que se leyó en la MRZ, es el bueno.
    actual = cambios.get("numero") or res.get("numero", "")
    if c1.isdigit() and vis.get("alfa"):
        docs_mrz = [d for d, _ in (ctx.get("docs") or [])] + [actual]
        buenos = []
        for tk, n in vis["alfa"].items():
            if n < 3 or tk == actual or digito_control(tk) != int(c1):
                continue
            sim = max((sum(a == b for a, b in zip(tk, (d + "<" * 9)[:9])) for d in docs_mrz), default=0)
            if sim >= 2:
                buenos.append((n, sim, tk))
        if buenos:
            cambios["numero"] = max(buenos)[2]
            cambios["numero_verificado"] = True
            cambios["numero_corregido_visual"] = True
    # --- pasaporte nuevo: el número impreso tiene 15 dígitos = "11" + 4 últimos del DPI + los 9 de la MRZ.
    # El OCR suele errar justo en esos 6 dígitos, así que se validan contra el DPI impreso (cuyos 9 primeros dígitos
    # son el número de la MRZ) y, si hace falta, se arman con él.
    final = cambios.get("numero") or res.get("numero", "")
    if final and (cambios.get("numero_verificado") or verificado) and len(final) == 9:
        def parecido(c):  # DPI leído con a lo sumo 1 dígito dudoso en sus 9 primeros
            return sum(x != y for x, y in zip(c[:9], final)) <= 1
        cuis = vis.get("cuis", {})
        fiables = sorted((c for c in cuis if parecido(c)), key=lambda c: (-cuis[c], c[:9] != final))
        cuatro = [c[9:13] for c in fiables]
        cands = {l: n for l, n in vis.get("largos", {}).items() if l.endswith(final)}
        elegido, nota = None, ""
        buenos = [l for l in cands if l[2:6] in cuatro and l.startswith("11")]
        if buenos:
            elegido = max(buenos, key=lambda l: cands[l])
        elif cuatro:
            elegido, nota = "11" + cuatro[0] + final, "Prefijo armado con el DPI: verifique"
        elif cands:
            propio = [l for l in cands if l.startswith("11")]
            if propio:
                elegido = max(propio, key=lambda l: cands[l])
            else:  # los dos primeros dígitos son siempre "11" en los pasaportes vistos: se corrige el que el OCR confundió
                mejor = max(cands, key=lambda l: cands[l])
                elegido = "11" + mejor[2:]
            nota = "Prefijo sin comprobar: verifique"
        if elegido:
            cambios["numero_mrz"] = final
            cambios["numero"] = elegido
            cambios["numero_verificado"] = not nota
            if nota:
                cambios["numero_nota"] = nota
    # --- nombres: la zona visual trae el nombre legal completo (la MRZ lo recorta o lo lee mal)
    mrz_ap, mrz_no = res.get("apellidos", "").split(), res.get("nombres", "").split()
    mrz_tokens = mrz_ap + mrz_no
    vis_ap, vis_no = vis["apellidos"].split(), vis["nombres"].split()
    if vis_ap and vis_no and not mrz_no and len(mrz_ap) > len(vis_ap):
        # el separador << se leyó mal y los nombres quedaron pegados a los apellidos: se parte según lo impreso
        cola = [t for t in mrz_ap[len(vis_ap):] if len(t) > 1]
        mrz_ap, mrz_no = mrz_ap[:len(vis_ap)], cola
        mrz_tokens = mrz_ap + mrz_no
    if vis_ap or vis_no:
        todo = vis_ap + vis_no
        if not mrz_tokens or _nombre_coincide(mrz_tokens, todo) >= 0.5 or not (mrz_ap and mrz_no):
            ap_f, no_f = _fusionar_campo(mrz_ap, vis_ap, vis.get('textos', ())), _fusionar_campo(mrz_no, vis_no, vis.get('textos', ()))
            nuevo = " ".join(no_f + ap_f)
            if nuevo and nuevo != res.get("nombre_completo"):
                cambios["apellidos"], cambios["nombres"] = " ".join(ap_f), " ".join(no_f)
                cambios["nombre_completo"] = nuevo
    # --- vencimiento: si la fecha de la MRZ no aparece impresa pero otra fecha impresa SÍ cuadra con el
    #     dígito de control, esa es la buena (el OCR confunde 8/6/0 en las fechas)
    c3 = ctx.get("c3", "")
    venc_mrz = _a_fecha(res.get("vencimiento", ""))
    if c3.isdigit() and venc_mrz and venc_mrz not in vis["fechas"]:
        buenas = [f for f in vis["fechas"] if f > dt.date.today() - dt.timedelta(days=3650)
                  and digito_control(f"{f.year % 100:02d}{f.month:02d}{f.day:02d}") == int(c3)
                  and sum(a != b for a, b in zip(f.strftime("%y%m%d"), venc_mrz.strftime("%y%m%d"))) <= 2]
        if len(buenas) == 1:
            cambios["vencimiento"] = _fmt(buenas[0])
    # --- nacionalidad
    if vis["nacionalidad"] and not res.get("nacionalidad_nombre"):
        cambios["nacionalidad_nombre"] = vis["nacionalidad"]
    return cambios


# --------------------------------------------------------------------------
# Motores de OCR
# --------------------------------------------------------------------------
def _carpeta_app():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def _buscar_tesseract():
    candidatos = [os.environ.get("TESSERACT_CMD", "")]
    base = _carpeta_app()
    candidatos.append(os.path.join(base, "tesseract", "tesseract.exe"))
    candidatos.append(os.path.join(getattr(sys, "_MEIPASS", base), "tesseract", "tesseract.exe"))
    candidatos.append(shutil.which("tesseract") or "")
    candidatos += [r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                   r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"]
    # instalación "solo para mi usuario" (la que hace el instalador sin permisos de administrador)
    for var in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
        raiz = os.environ.get(var)
        if raiz:
            candidatos.append(os.path.join(raiz, "Tesseract-OCR", "tesseract.exe"))
            candidatos.append(os.path.join(raiz, "Programs", "Tesseract-OCR", "tesseract.exe"))
    for c in candidatos:
        if c and os.path.isfile(c):
            return c
    return None


def _es_ascii(ruta):
    try:
        str(ruta).encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


_ASCII = {"carpeta": False}


def _carpeta_ascii():
    """Carpeta de trabajo sin tildes ni eñes. Tesseract para Windows falla con "filesystem error: Cannot convert
    character sequence" si alguna ruta que toca (temporales, datos de idioma) tiene caracteres no ASCII, como
    pasa con usuarios de Windows llamados "Ramírez" o "Muñoz"."""
    if _ASCII["carpeta"] is not False:
        return _ASCII["carpeta"]
    candidatos = []
    if os.name == "nt":
        for var in ("PUBLIC", "ProgramData", "SystemDrive"):
            base = os.environ.get(var)
            if base:
                candidatos.append(os.path.join(base + ("\\" if var == "SystemDrive" else ""), "DreamTravelPasaportes", "ocr"))
    candidatos.append(os.path.join(tempfile.gettempdir(), "DreamTravelPasaportes_ocr"))
    elegida = None
    for c in candidatos:
        if not _es_ascii(c):
            continue
        try:
            os.makedirs(c, exist_ok=True)
            prueba = os.path.join(c, "_prueba.tmp")
            with open(prueba, "w") as f:
                f.write("x")
            os.remove(prueba)
            elegida = c
            break
        except OSError:
            continue
    if elegida is None and os.name == "nt":  # último recurso: nombre corto 8.3 de la carpeta temporal
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(520)
            if ctypes.windll.kernel32.GetShortPathNameW(tempfile.gettempdir(), buf, 520) and _es_ascii(buf.value):
                elegida = buf.value
        except Exception:
            pass
    _ASCII["carpeta"] = elegida
    return elegida


def _tessdata_ascii(carpeta_datos):
    """Ruta de tessdata sin caracteres raros: si la original los tiene, se copia el idioma a la carpeta ASCII."""
    if _es_ascii(carpeta_datos):
        return carpeta_datos
    base = _carpeta_ascii()
    if not base:
        return carpeta_datos
    destino = os.path.join(base, "tessdata")
    try:
        os.makedirs(destino, exist_ok=True)
        for nombre in ("eng.traineddata",):
            origen = os.path.join(carpeta_datos, nombre)
            copia = os.path.join(destino, nombre)
            if os.path.isfile(origen) and (not os.path.isfile(copia) or os.path.getsize(copia) != os.path.getsize(origen)):
                shutil.copyfile(origen, copia)
        if os.path.isfile(os.path.join(destino, "eng.traineddata")):
            return destino
    except OSError:
        pass
    return carpeta_datos


def _ocr_tesseract(img, modo):
    import pytesseract
    pytesseract.pytesseract.tesseract_cmd = _buscar_tesseract()
    trabajo = _carpeta_ascii()
    if trabajo:  # los archivos temporales que crea pytesseract van a una carpeta sin tildes
        tempfile.tempdir = trabajo
        os.environ["TMP"] = os.environ["TEMP"] = trabajo
    carpeta_datos = os.path.join(os.path.dirname(pytesseract.pytesseract.tesseract_cmd), "tessdata")
    if os.path.isdir(carpeta_datos):
        carpeta_datos = _tessdata_ascii(carpeta_datos)
        # Por variable de entorno y no con --tessdata-dir: pytesseract en Windows no quita las comillas
        # de la ruta y fallaba con carpetas con espacios (p. ej. "ALEJANDRO CARRILLO").
        os.environ["TESSDATA_PREFIX"] = carpeta_datos
    if modo in ("mrz", "linea1", "linea2"):
        # Sin diccionarios: la MRZ no son palabras y el corrector de Tesseract la "arregla" mal.
        letras = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        lista = letras + "<" if modo == "linea1" else letras + "0123456789<"
        psm = 6 if modo == "mrz" else 7
        cfg = (f"--oem 1 --psm {psm} -c tessedit_char_whitelist={lista} "
               "-c load_system_dawg=0 -c load_freq_dawg=0 -c preserve_interword_spaces=0")
    elif modo == "bloque":
        cfg = "--oem 1 --psm 6"
    elif modo == "columnas":
        cfg = "--oem 1 --psm 4"
    else:
        cfg = "--psm 11"
    return pytesseract.image_to_string(img, lang="eng", config=cfg)


def _unir_palabras(palabras):
    """Agrupa palabras (cy, x, alto, texto) en filas de arriba abajo y, dentro de cada fila, de izquierda a derecha.
    El OCR de Windows parte una línea de la MRZ en varios fragmentos: aquí se vuelven a pegar."""
    filas = []
    for cy, x, alto, texto in sorted(palabras):
        if filas and abs(cy - filas[-1]["cy"]) <= max(alto, filas[-1]["alto"]) * 0.6:
            filas[-1]["p"].append((x, texto))
        else:
            filas.append({"cy": cy, "alto": alto, "p": [(x, texto)]})
    return "\n".join(" ".join(t for _, t in sorted(f["p"])) for f in filas)


def _ocr_windows(img, modo):
    from winrt.windows.globalization import Language
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG")

    async def correr():
        flujo = InMemoryRandomAccessStream()
        escritor = DataWriter(flujo)
        escritor.write_bytes(buf.getvalue())
        await escritor.store_async()
        await escritor.flush_async()
        escritor.detach_stream()
        flujo.seek(0)
        decodificador = await BitmapDecoder.create_async(flujo)
        mapa = await decodificador.get_software_bitmap_async()
        motor = OcrEngine.try_create_from_user_profile_languages()
        if motor is None:
            motor = OcrEngine.try_create_from_language(Language("en-US"))
        if motor is None:
            raise RuntimeError("Windows no tiene un idioma de OCR instalado")
        resultado = await motor.recognize_async(mapa)
        palabras = []
        try:
            for linea in resultado.lines:
                for p in linea.words:
                    r = p.bounding_rect
                    palabras.append((r.y + r.height / 2.0, r.x, r.height, p.text))
        except Exception:
            palabras = []
        if palabras:
            return _unir_palabras(palabras)
        return "\n".join(linea.text for linea in resultado.lines)

    return asyncio.run(correr())


def estado_motor():
    """Dice qué motor de OCR hay disponible (se muestra en la app)."""
    aviso = ""
    if _buscar_tesseract():
        try:
            import pytesseract  # noqa: F401
            return {"disponible": True, "motor": "tesseract",
                    "detalle": "Tesseract"}
        except ImportError:
            aviso = " (Tesseract está instalado pero falta el paquete de Python: ejecute  pip install pytesseract)"
    if sys.platform == "win32":
        try:
            import winrt.windows.media.ocr  # noqa: F401
            import winrt.windows.graphics.imaging  # noqa: F401
            import winrt.windows.storage.streams  # noqa: F401
            return {"disponible": True, "motor": "windows", "detalle": "OCR de Windows" + aviso}
        except ImportError:
            pass
    return {"disponible": False, "motor": None,
            "detalle": "No hay motor de OCR. Instale los paquetes winrt (ver LEEME.txt) "
                       "o coloque Tesseract en la carpeta \"tesseract\"."}


def leer_texto(img, modo):
    est = estado_motor()
    if est["motor"] != "tesseract" and modo in ("linea1", "linea2"):
        modo = "mrz"
    if est["motor"] == "tesseract":
        return _ocr_tesseract(img, modo)
    if est["motor"] == "windows":
        return _ocr_windows(img, modo)
    raise RuntimeError(est["detalle"])


# --------------------------------------------------------------------------
# Carga de imágenes / PDF
# --------------------------------------------------------------------------
def cargar_paginas(datos, nombre=""):
    """Devuelve una lista de imágenes PIL (una por página si es PDF)."""
    es_pdf = datos[:5] == b"%PDF-" or nombre.lower().endswith(".pdf")
    if es_pdf:
        import pypdfium2 as pdfium
        pdf = pdfium.PdfDocument(datos)
        paginas = []
        for i in range(min(len(pdf), 6)):
            paginas.append(pdf[i].render(scale=2.4).to_pil().convert("RGB"))
        return paginas
    img = Image.open(io.BytesIO(datos))
    img = ImageOps.exif_transpose(img)
    return [img.convert("RGB")]


def _preparar(img, ancho):
    """Modo básico (sin numpy): gris + autocontraste + tamaño fijo."""
    g = ImageOps.autocontrast(ImageOps.grayscale(img), cutoff=1)
    esc = ancho / g.width
    return g.resize((ancho, max(1, int(g.height * esc))), Image.LANCZOS)


# --------------------------------------------------------------------------
# Preprocesado avanzado (numpy + PIL)
# --------------------------------------------------------------------------
def _fondo_plano(g, radio):
    """Quita sombras/iluminación desigual dividiendo por el fondo difuminado."""
    a = np.asarray(g, dtype=np.float32)
    fondo = np.asarray(g.filter(ImageFilter.GaussianBlur(radio)), dtype=np.float32) + 1.0
    return np.clip(a / fondo * 235.0, 0, 255), fondo


def _angulo_texto(g):
    """Estima la inclinación (grados) del texto por el perfil de proyección horizontal.
    Solo mira la mitad inferior (donde está la MRZ) y solo propone girar si la mejora es clara."""
    g = g.crop((0, int(g.height * 0.45), g.width, g.height))
    ancho = 700
    p = g.resize((ancho, max(1, int(g.height * ancho / g.width))), Image.BILINEAR)
    plano, _ = _fondo_plano(p, 18)
    mediana, oscuro = float(np.median(plano)), float(np.percentile(plano, 1.0))
    if mediana - oscuro < 25:
        return 0.0
    tinta = Image.fromarray((plano < mediana - 0.45 * (mediana - oscuro)).astype(np.uint8) * 255)

    def nitidez(ang):
        r = tinta.rotate(ang, resample=Image.BILINEAR, fillcolor=0)
        perfil = np.asarray(r, dtype=np.float32).sum(axis=1)
        d = np.diff(perfil)
        return float((d * d).sum())

    base = nitidez(0.0)
    mejor, ang_mejor = base, 0.0
    for ang in np.arange(-7.5, 7.51, 1.5):
        v = nitidez(float(ang))
        if v > mejor:
            mejor, ang_mejor = v, float(ang)
    if base > 0 and mejor < base * 1.12:
        # fotos muy inclinadas (hasta ~35°): barrido grueso; se exige una mejora mayor para no inventar giros
        for ang in np.arange(-36.0, 36.1, 3.0):
            v = nitidez(float(ang))
            if v > mejor * 1.08:
                mejor, ang_mejor = v, float(ang)
        if abs(ang_mejor) > 8.5 and mejor < base * 1.3:
            return 0.0
    paso = 1.25 if abs(ang_mejor) <= 8.5 else 2.5
    for ang in np.arange(ang_mejor - paso, ang_mejor + paso + 0.01, 0.25 if paso < 2 else 0.5):
        v = nitidez(float(ang))
        if v > mejor:
            mejor, ang_mejor = v, float(ang)
    if base <= 0 or mejor < base * 1.12 or abs(ang_mejor) < 0.4 or abs(ang_mejor) > 38:
        return 0.0
    return ang_mejor


def _enderezar(g):
    ang = _angulo_texto(g)
    if ang:
        g = g.rotate(ang, resample=Image.BICUBIC, expand=False, fillcolor=int(np.median(np.asarray(g))))
    return g


def _localizar_mrz(g):
    """Mejor candidata de las dos líneas MRZ: (arriba, abajo, izquierda, derecha, corte) en fracción, o None."""
    todas = _localizar_mrz_todas(g)
    return todas[0] if todas else None


def _localizar_mrz_todas(g, maximo=3):
    """Busca las dos líneas MRZ por su densidad de tinta y devuelve varias candidatas, de la más probable a la menos.
    Las fotos de pasaportes suelen traer bordes oscuros (mesa, pliegue, sombra) por debajo de la MRZ que parecen
    una línea de texto: por eso no basta con quedarse con la última franja."""
    ancho = 900
    p = g.resize((ancho, max(1, int(g.height * ancho / g.width))), Image.BILINEAR)
    plano, _ = _fondo_plano(p, 22)
    h, w = plano.shape
    zona = plano[int(h * 0.4):]
    mediana, oscuro = float(np.median(zona)), float(np.percentile(zona, 1.0))
    if mediana - oscuro < 25:  # sin contraste suficiente
        return []
    tinta = plano < (mediana - 0.45 * (mediana - oscuro))
    k = 9
    cs = np.cumsum(tinta, axis=1, dtype=np.int32)
    ventana = (cs[:, k:] - cs[:, :-k]) > 0
    dens = ventana.mean(axis=1)
    dens = np.convolve(dens, np.ones(3) / 3, mode="same")
    if not (dens > 0.05).any():
        return []
    umbral = max(0.18, 0.5 * float(np.percentile(dens[dens > 0.05], 95)))
    filas = dens >= umbral
    runs, ini, hueco = [], None, 0
    for i, v in enumerate(filas):
        if v:
            if ini is None:
                ini = i
            hueco = 0
        elif ini is not None:
            hueco += 1
            if hueco > 3:
                runs.append((ini, i - hueco))
                ini, hueco = None, 0
    if ini is not None:
        runs.append((ini, h - 1))
    runs = [r for r in runs if (r[1] - r[0]) >= max(5, h * 0.005)]
    if not runs:
        return []

    def construir(j, emparejar):
        ultimo = runs[j]
        alto_linea = ultimo[1] - ultimo[0] + 1
        inicio, corte = ultimo[0], None
        if emparejar and j >= 1 and (ultimo[0] - runs[j - 1][1]) < alto_linea * 2.2:
            inicio = runs[j - 1][0]
            corte = (runs[j - 1][1] + ultimo[0]) / 2.0
        margen = int(alto_linea * 0.9) + 4
        arriba, abajo = max(0, inicio - margen), min(h, ultimo[1] + margen)
        if abajo - arriba < 12:
            return None
        corte_rel = None if corte is None else (corte - arriba) / float(abajo - arriba)
        columnas = np.where(tinta[inicio:ultimo[1] + 1].any(axis=0))[0]
        if len(columnas) < 20:
            return None
        ancho_tinta = (columnas[-1] - columnas[0]) / float(w)
        pad = int(alto_linea * 1.5)
        izq, der = max(0, columnas[0] - pad), min(w, columnas[-1] + pad)
        # puntaje: dos líneas parejas y anchas son MRZ; una franja pegada al borde inferior suele ser un borde oscuro
        pegada = ultimo[1] >= h - 3
        puntaje = (2.0 if corte is not None else 0.0) + ancho_tinta - (1.5 if pegada else 0.0)
        # dos líneas MRZ ocupan ~0.1–0.2 del ancho de la foto; un bloque mucho más alto es la zona impresa, no la MRZ
        if (abajo - arriba) / float(w) > 0.28:
            puntaje -= 1.6
        if corte is not None:
            a1 = runs[j - 1][1] - runs[j - 1][0] + 1
            if max(a1, alto_linea) > 1.8 * min(a1, alto_linea):
                puntaje -= 1.0
        return puntaje, (arriba / h, abajo / h, izq / w, der / w, corte_rel)

    candidatas = []
    for j in range(len(runs) - 1, max(-1, len(runs) - 5), -1):
        c = construir(j, True)
        if c:
            candidatas.append(c)
    candidatas.sort(key=lambda c: -c[0])
    salida = []
    for _, loc in candidatas:  # sin repetir zonas casi iguales
        if all(abs(loc[0] - o[0]) > 0.03 or abs(loc[1] - o[1]) > 0.03 for o in salida):
            salida.append(loc)
        if len(salida) >= maximo:
            break
    return salida


def _variantes(g, ancho):
    """Genera versiones de la imagen pensadas para OCR (de la más probable a la menos)."""
    esc = ancho / g.width
    g = g.resize((ancho, max(1, int(g.height * esc))), Image.LANCZOS)
    plano, _ = _fondo_plano(g, max(12, ancho // 40))
    base = ImageOps.autocontrast(Image.fromarray(plano.astype(np.uint8)), cutoff=1)
    yield "plano", base
    a = np.asarray(base, dtype=np.float32)
    umbral_local = np.asarray(base.filter(ImageFilter.GaussianBlur(max(10, ancho // 60))), dtype=np.float32) * 0.82
    yield "binaria", Image.fromarray(np.where(a < umbral_local, 0, 255).astype(np.uint8))
    yield "nitida", base.filter(ImageFilter.UnsharpMask(radius=3, percent=180, threshold=2))
    grande = base.resize((int(base.width * 1.5), int(base.height * 1.5)), Image.LANCZOS)
    yield "grande", ImageOps.autocontrast(grande.filter(ImageFilter.MedianFilter(3)), cutoff=1)
    yield "oscura", ImageOps.autocontrast(Image.fromarray(np.clip((a - 30) * 1.25 + (a < 110) * -25, 0, 255).astype(np.uint8)), cutoff=2)


def _lineas_candidatas(texto):
    """Líneas con pinta de MRZ extraídas del texto de un OCR."""
    lineas = [_limpiar_linea(l) for l in texto.splitlines()]
    return [l for l in lineas if len(l) >= 28]


def _consenso(lineas, largo):
    """Voto carácter a carácter entre varias lecturas de la misma línea."""
    from collections import Counter
    utiles = [l for l in lineas if len(l) == largo]
    if len(utiles) < 3:
        return None
    return "".join(Counter(l[i] for l in utiles).most_common(1)[0][0] for i in range(largo))


def _mejor_resultado(resultados):
    """Elige entre varias lecturas: más dígitos de control OK y, a igualdad, el consenso (con peso
    doble para las lecturas cuyas líneas midieron justo 44/36 caracteres)."""
    from collections import Counter
    if not resultados:
        return None
    top = max(r["puntaje"] for r in resultados)
    mejores = [r for r in resultados if r["puntaje"] == top]
    # una lectura que cuadra los controles SIN tocar nada es mucho más fiable que una "corregida"
    limpias = [r for r in mejores if not r["corregidos"]]
    if limpias:
        mejores = limpias
    peso = lambda r: (2 if r.get("exacto") else 1) + (0 if r["corregidos"] else 2)
    clave = lambda r: (r["numero"], r["nacimiento"], r["vencimiento"])
    votos = Counter()
    for r in mejores:
        votos[clave(r)] += peso(r)
    ganador = votos.most_common(1)[0][0]
    grupo = [r for r in mejores if clave(r) == ganador]
    nv = Counter()
    for r in grupo:
        nv[(r["apellidos"], r["nombres"])] += peso(r) + (1 if _nombre_plausible(r) else 0)
    nombres = nv.most_common(1)[0][0]
    elegido = dict(next(r for r in grupo if (r["apellidos"], r["nombres"]) == nombres))
    elegido["lecturas"] = len(resultados)
    elegido["_docs"] = [(r.get("_doc_parcial") or r.get("numero", ""), r.get("_c1", "")) for r in resultados]
    elegido.pop("_l1", None); elegido.pop("_l2", None)
    elegido["coinciden"] = sum(1 for r in grupo if (r["apellidos"], r["nombres"]) == nombres)
    _consenso_documento(elegido)
    ver = elegido.get("verificacion") or {}
    if ver.get("numero") and sum(bool(ver.get(k)) for k in ("nacimiento", "vencimiento", "compuesto")) < 2:
        # el control del número lo pasa un número falso 1 de cada 10 veces: sin apoyo de las demás líneas no se da por bueno
        ver["numero"] = False
        elegido["numero_aislado"] = True
    elif ver.get("numero") and sum(c in "OISZBTGDLQ" for c in elegido.get("numero", "")) >= 4:
        # un número casi todo de letras que parecen dígitos (XOOISTIZI) es una lectura de dígitos confundidos con letras
        ver["numero"] = False
        elegido["numero_aislado"] = True
    return elegido


def _consenso_documento(elegido):
    """Una lectura 'cuadrada' por casualidad (1 de cada 10 pasa el control) no debe ganarle a un número que la
    mayoría de lecturas repite y cuyo propio dígito de control es válido."""
    from collections import Counter
    pares = Counter((d, c) for d, c in elegido.get("_docs", [])
                    if len(d) == 9 and len(c) == 1 and str(digito_control(d)) == c)
    if not pares:
        return
    (doc, c), n = pares.most_common(1)[0]
    propio = pares.get((elegido["numero"], elegido.get("_c1", "")), 0)
    if doc != elegido["numero"] and n >= 3 and n >= 2 * propio + 1:
        elegido["numero"], elegido["_c1"] = doc, c
        elegido["_doc_parcial"] = ""


def _acuerdo(resultados):
    """True si hay lecturas suficientes y coherentes entre sí para dar el resultado por bueno.

    - 2 lecturas limpias (sin correcciones) con todos los controles OK y los mismos datos, o
    - 3 lecturas con correcciones iguales, siempre que ninguna lectura limpia las contradiga
      (una corrección es una adivinanza: 1 de cada 10 pasa el dígito de control por casualidad).
    """
    from collections import Counter
    buenas = [r for r in resultados if r["puntaje"] >= 4 and _nombre_plausible(r)]
    datos = lambda r: (r["numero"], r["nacimiento"], r["vencimiento"])
    c = Counter((datos(r), r["apellidos"], r["nombres"], bool(r["corregidos"])) for r in buenas)
    limpias = {datos(r) for r in buenas if not r["corregidos"]}
    for (d, ap, no, corregida), n in c.items():
        if not corregida and n >= 2:
            return True
        if corregida and n >= 3 and not (limpias - {d}):
            return True
    return False


_PRESUPUESTO_SEG = 7.0
_PRESUPUESTO_VISUAL_SEG = 12.0   # tope de la lectura en segundo plano (zona visual)
LOG_RUTA = None   # la app lo fija a %APPDATA%\\DreamTravelPasaportes\\escaner.log
_DIAG = {"errores": [], "texto": []}


def _ocr_seguro(img, modo):
    """Llama al OCR sin que un fallo suelto tumbe todo; guarda lo que pasó para poder diagnosticar."""
    try:
        texto = leer_texto(img, modo)
    except Exception as e:
        msg = f"{e.__class__.__name__}: {e}"
        if msg not in _DIAG["errores"]:
            _DIAG["errores"].append(msg)
        if len(_DIAG["errores"]) >= 3 and not _DIAG["texto"]:
            raise RuntimeError("El motor de OCR falla: " + " | ".join(_DIAG["errores"]))
        return ""
    if texto.strip() and len(_DIAG["texto"]) < 10:
        _DIAG["texto"].append(f"[{modo}] " + " / ".join(t.strip() for t in texto.splitlines() if t.strip())[:160])
    return texto


def _con_borde(img, borde=24):
    """Margen blanco alrededor: los OCR leen mejor líneas que no tocan el borde."""
    fondo = 255 if img.mode == "L" else (255, 255, 255)
    lienzo = Image.new(img.mode, (img.width + 2 * borde, img.height + 2 * borde), fondo)
    lienzo.paste(img, (borde, borde))
    return lienzo


def _escribir_log(nombre, detalle):
    if not LOG_RUTA:
        return
    try:
        os.makedirs(os.path.dirname(LOG_RUTA), exist_ok=True)
        with open(LOG_RUTA, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} | {nombre} | {detalle}\n")
    except OSError:
        pass


def _leer_basico(img):
    """Modo sin numpy (el de la versión anterior)."""
    mejor = None
    for desde, ancho in ((0.66, 1800), (0.45, 2000), (0.0, 2400)):
        recorte = img.crop((0, int(img.height * desde), img.width, img.height))
        res = encontrar_mrz(leer_texto(_preparar(recorte, ancho), "mrz"))
        if res:
            if mejor is None or res["puntaje"] > mejor["puntaje"]:
                mejor = res
            if res["puntaje"] >= 3:
                break
    return mejor


def _pegar(fragmentos):
    """Una línea de MRZ completa mide ~44. Si el OCR la entregó partida, se pegan los fragmentos en orden."""
    fragmentos = [f for f in fragmentos if f]
    if not fragmentos:
        return ""
    mayor = max(fragmentos, key=len)
    return mayor if len(mayor) >= 36 else "".join(fragmentos)


def _leer_por_lineas(var, corte):
    """Lee cada línea de la MRZ por separado. Devuelve (linea1, linea2)."""
    y = int(var.height * corte)
    arriba, abajo = var.crop((0, 0, var.width, y)), var.crop((0, y, var.width, var.height))
    l1 = [_limpiar_linea(t) for t in _ocr_seguro(_con_borde(arriba), "linea1").splitlines()]
    l2 = [_limpiar_linea(t) for t in _ocr_seguro(_con_borde(abajo), "linea2").splitlines()]
    return _pegar(l1), _pegar(l2)


def leer_mrz_pagina(img, presupuesto=None):
    """Lee la MRZ: endereza, localiza las líneas, lee cada una con varias versiones de la imagen y vota."""
    if np is None:
        return _leer_basico(img)
    t0 = time.perf_counter()
    limite_seg = presupuesto or _PRESUPUESTO_SEG
    _DIAG["errores"], _DIAG["texto"] = [], []
    g = ImageOps.grayscale(img)
    if g.width > 3200:  # fotos enormes: reducir acelera sin perder lectura
        g = g.resize((3200, int(g.height * 3200 / g.width)), Image.LANCZOS)
    g = _enderezar(g)

    zonas = []
    locs = _localizar_mrz_todas(g)
    # el OCR de Windows lee mejor con letras más pequeñas; Tesseract con más grandes
    anchos = (1100, 700, 1800) if estado_motor()["motor"] == "windows" else (1800, 1100, 700)
    for n, loc in enumerate(locs):
        for ancho_z in (anchos if n == 0 else anchos[:1]):
            zonas.append((loc[0], loc[1], ancho_z, loc[2], loc[3], loc[4]))
    zonas += [(0.60, 1.0, 1800, 0.0, 1.0, None), (0.35, 1.0, 2000, 0.0, 1.0, None), (0.0, 1.0, 2400, 0.0, 1.0, None)]

    resultados, lineas1, lineas2 = [], [], []
    for arriba, abajo, ancho, izq, der, corte in zonas:
        recorte = g.crop((int(g.width * izq), int(g.height * arriba), int(g.width * der), int(g.height * abajo)))
        for nombre, var in _variantes(recorte, ancho):
            if time.perf_counter() - t0 > limite_seg:
                break
            if corte:
                l1, l2 = _leer_por_lineas(var, corte)
                res = interpretar_mrz(l1, l2) if (len(l1) >= 10 and len(l2) >= 26) else None
                if not res:  # alternativa: las dos líneas juntas como un bloque de texto
                    res = encontrar_mrz(_ocr_seguro(var, "mrz"))
            else:
                res = encontrar_mrz(_ocr_seguro(var, "mrz"))
            if res:
                resultados.append(res)
                lineas1.append(res["_l1"]); lineas2.append(res["_l2"])
                if _acuerdo(resultados):
                    return _mejor_resultado(resultados)
            if time.perf_counter() - t0 > limite_seg:
                break
        if resultados and max(r["puntaje"] for r in resultados) >= 3 and len(resultados) >= 3:
            break
        if time.perf_counter() - t0 > limite_seg:
            break

    # voto carácter a carácter entre todas las lecturas (rescata errores en posiciones distintas)
    for largo in (44, 36):
        c1, c2 = _consenso(lineas1, largo), _consenso(lineas2, largo)
        if c1 and c2:
            r = interpretar_mrz(c1, c2)
            if r:
                resultados.append(r)
    return _mejor_resultado(resultados)


def resultado_solo_visual(img):
    """Último recurso (MRZ ilegible: brillo, recorte...): se arma el resultado con los datos impresos."""
    vis = leer_zona_visual(img)
    fechas = sorted(vis["fechas"])
    hoy = dt.date.today()
    venc = max((f for f in fechas if f > hoy - dt.timedelta(days=3650)), default=None)
    if not (vis["numeros"] and (vis["apellidos"] or vis["nombres"]) and venc):
        return None
    emi = None
    for anios in (5, 10):
        for f in fechas:
            try:
                obj = venc.replace(year=venc.year - anios) + dt.timedelta(days=1)
            except ValueError:
                continue
            if abs((f - obj).days) <= 4:
                emi = f
    nac = min((f for f in fechas if f < venc and f != emi), default=None)
    nombre = " ".join(x for x in (vis["nombres"], vis["apellidos"]) if x)
    return {"apellidos": vis["apellidos"], "nombres": vis["nombres"], "nombre_completo": nombre,
            "numero": vis["numeros"][0], "pais_emisor": "", "nacionalidad": "",
            "nacionalidad_nombre": vis["nacionalidad"], "nacimiento": _fmt(nac), "sexo": "",
            "vencimiento": _fmt(venc), "emision_visual": _fmt(emi),
            "verificacion": {"numero": False, "nacimiento": False, "vencimiento": False, "compuesto": False},
            "corregidos": [], "puntaje": 0, "exacto": False, "lecturas": 0, "coinciden": 0,
            "_c1": "", "_doc_parcial": "", "solo_visual": True}


def _nombre_plausible(res):
    """True si ningún nombre/apellido parece basura de relleno (sin vocales o de 1-2 letras raras)."""
    for t in (res["apellidos"] + " " + res["nombres"]).split():
        if len(t) >= 3 and not re.search(r"[AEIOUY]", t):
            return False
        if len(t) <= 2 and t not in ("DE", "LA", "DA", "DI", "DO", "EL", "LE", "AL", "MC", "NG", "LI", "WU", "XU", "YU", "HO", "LO", "BA", "JO", "AN", "ZE", "SO"):
            return False
    return bool(res["apellidos"] or res["nombres"])


def cui_valido(c):
    """Dígito verificador del CUI guatemalteco: los 8 primeros dígitos con pesos 2..9, módulo 11 = noveno dígito."""
    if len(c) < 9 or not c[:9].isdigit():
        return False
    return sum(int(d) * (i + 2) for i, d in enumerate(c[:8])) % 11 == int(c[8])


def _reparar_numero_gtm(res):
    """Número de pasaporte guatemalteco (= 9 primeros dígitos del CUI) mal leído: se busca el único cambio de un dígito
    que cumple a la vez el control de la MRZ y el del CUI."""
    num, c1 = res.get("numero", ""), res.get("_c1", "")
    if "GTM" not in (res.get("pais_emisor"), res.get("nacionalidad")) or len(num) != 9 or not num.isdigit() or not c1.isdigit():
        return
    if cui_valido(num):
        return
    cands = []
    for i in range(9):
        for d in "0123456789":
            if d == num[i]:
                continue
            n2 = num[:i] + d + num[i + 1:]
            if cui_valido(n2) and digito_control(n2) == int(c1):
                cands.append(n2)
    if len(cands) == 1:
        res["numero"] = cands[0]
        res.setdefault("corregidos", [])
        if "numero" not in res["corregidos"]:
            res["corregidos"].append("numero")
        res.setdefault("verificacion", {})["numero"] = True


def _lado_probable(g):
    """True si el texto parece ir en vertical (foto de lado): el perfil de filas del 'texto' es más marcado al girar 90°."""
    p = g.resize((600, max(1, int(g.height * 600 / g.width))), Image.BILINEAR)
    plano, _ = _fondo_plano(p, 16)
    med, osc = float(np.median(plano)), float(np.percentile(plano, 1.0))
    if med - osc < 25:
        return False
    tinta = (plano < med - 0.45 * (med - osc)).astype(np.float32)

    def nit(m):
        d = np.diff(m.sum(axis=1))
        return float((d * d).sum()) / max(1.0, float(m.sum()) ** 1.0)
    return nit(tinta.T) > 1.25 * nit(tinta)


def escanear(datos, nombre="", al_parcial=None):
    """Escanea un archivo. Devuelve el resultado; llama a al_parcial() con la emisión al final."""
    t0 = time.perf_counter()
    est = estado_motor()
    if not est["disponible"]:
        return {"ok": False, "error": est["detalle"], "sin_motor": True}
    try:
        paginas = cargar_paginas(datos, nombre)
    except Exception as e:  # archivo dañado o formato no soportado
        return {"ok": False, "error": f"No se pudo abrir el archivo ({e.__class__.__name__})."}

    try:   # ¿es un DPI? (frente o reverso): se lee con su propio método
        if _parece_dpi(paginas[0]):
            dpi = escanear_dpi(paginas, est["detalle"], t0)
            if dpi:
                _escribir_log(nombre, "DPI leído")
                return dpi
    except Exception as e:
        _escribir_log(nombre, f"DPI error {e!r}")
    resultado, pagina_ok = None, None
    try:
        de_lado = np is not None and _lado_probable(ImageOps.grayscale(paginas[0]))
    except Exception:
        de_lado = False
    if de_lado:
        for rot in (270, 90):
            try:
                pr = paginas[0].rotate(rot, expand=True)
                res = leer_mrz_pagina(pr, presupuesto=4.0)
            except Exception:
                res = None
            if res and res["puntaje"] >= 3:
                resultado, pagina_ok = res, pr
                break
    for pag in ([] if resultado else paginas):
        try:
            res = leer_mrz_pagina(pag)
        except RuntimeError as e:
            _escribir_log(nombre, f"{est['detalle']} | {e}")
            return {"ok": False, "motor": est["detalle"], "error": f"{e}. Motor: {est['detalle']}."}
        if res and (resultado is None or res["puntaje"] > resultado["puntaje"]):
            resultado, pagina_ok = res, pag
        if resultado and resultado["puntaje"] >= 3:
            break
    if not resultado or resultado["puntaje"] < 3:
        # foto de lado o al revés: se prueba girar la imagen (solo si en esa orientación se ve una franja MRZ)
        for pag in paginas[:2]:
            for rot in ((180,) if de_lado else (180, 90, 270)):
                try:
                    pr = pag.rotate(rot, expand=True)
                    if not _localizar_mrz_todas(ImageOps.grayscale(pr).resize((900, max(1, int(pr.height * 900 / pr.width))))):
                        continue
                    res = leer_mrz_pagina(pr, presupuesto=4.0)
                except Exception:
                    res = None
                if res and res["puntaje"] >= 3 and (resultado is None or res["puntaje"] > resultado["puntaje"]):
                    resultado, pagina_ok = res, pr
                    break
            if resultado and resultado["puntaje"] >= 3:
                break
    if resultado and (resultado["puntaje"] == 0 or re.search(r"\d", resultado.get("nombre_completo", ""))):
        resultado = None   # ningún control cuadró (o el nombre trae números): es ruido del OCR, no un pasaporte leído
        try:
            dpi = escanear_dpi(paginas, est["detalle"], t0)
            if dpi and (dpi.get("numero") or dpi.get("nombre_completo")):
                return dpi
        except Exception:
            pass
    if not resultado:
        try:
            resultado = resultado_solo_visual(pagina_ok or paginas[0])
        except Exception:
            resultado = None
    if not resultado:
        try:
            dpi = escanear_dpi(paginas, est["detalle"], t0)
            if dpi and (dpi.get("numero") or dpi.get("nombre_completo")):
                return dpi
        except Exception:
            pass
    if not resultado:
        visto = " || ".join(_DIAG["texto"]) or "(el OCR no devolvió texto)"
        _escribir_log(nombre, "TEXTO DEL OCR: " + visto)
        errores = " | ".join(_DIAG["errores"])
        _escribir_log(nombre, f"SIN LECTURA | motor={est['detalle']} | errores={errores} | visto={visto}")
        return {"ok": False, "motor": est["detalle"],
                "error": "No se encontró la zona de lectura (las dos líneas con <<<) en el documento. "
                         "Pruebe con una imagen más nítida donde se vea completa la parte inferior de la página de datos. "
                         f"[Motor: {est['detalle']}" + (f". Errores: {errores}" if errores else "") + f". El OCR vio: {visto[:300]}]"
                         + (" El OCR de Windows no lee bien la zona MRZ (las líneas con <<<): instale Tesseract (ver LEEME.txt) y la app lo usará sola."
                            if est["motor"] == "windows" else "")}

    if resultado.get("tipo") != "V" and not (resultado.get("verificacion") or {}).get("compuesto"):
        try:   # las visas traen MRZ pero sin dígito compuesto: se confirma por sus rótulos impresos
            base = pagina_ok or paginas[0]
            gv = ImageOps.grayscale(base)
            gv = gv.resize((1000, max(1, int(gv.height * 1000 / gv.width))), Image.LANCZOS)
            tv = leer_texto(gv.crop((0, int(gv.height * 0.40), gv.width, int(gv.height * 0.80))), "zona").upper()
            if re.search(r"\bVISA\b|VISAS?\b", tv) and re.search(r"ISSUING|CONTROL ?NUMBER|ENTRIES|ANNOTATION|UNITED ?STATES|SURNAM", tv):
                resultado["tipo"] = "V"
        except Exception:
            pass
    if resultado.get("tipo") == "V":
        return {"ok": False, "es_visa": True,
                "error": "Esta imagen es una visa, no la página de datos del pasaporte. "
                         "Escanee la página con la foto y las dos líneas de letras (<<<) del pasaporte."}

    try:
        _reparar_numero_gtm(resultado)
    except Exception:
        pass
    ctx = {"c1": resultado.get("_c1", ""), "doc_parcial": resultado.get("_doc_parcial", ""),
           "docs": resultado.get("_docs", []), "c3": resultado.get("_c3", "")}
    _escribir_log(nombre, f"OK | motor={est['detalle']} | puntaje={resultado['puntaje']} | lecturas={resultado.get('lecturas')}")
    resultado.update({"ok": True, "motor": est["detalle"],
                      "segundos": round(time.perf_counter() - t0, 2)})
    coincide = resultado.get("coinciden", 1)
    if resultado["puntaje"] >= 4 and _nombre_plausible(resultado) and (coincide >= 2 or resultado.get("exacto")):
        resultado["confianza"] = "alta"
    elif resultado["puntaje"] >= 3 and _nombre_plausible(resultado):
        resultado["confianza"] = "media"
    else:
        resultado["confianza"] = "baja"

    for k in [k for k in resultado if k.startswith("_")]:
        resultado.pop(k)

    if al_parcial:
        import threading

        def fase2():
            """Segundo plano: la zona visual confirma o completa número, nombres y emisión."""
            salida = {"emision": None}
            try:
                p_ap, p_no = tuple(resultado.get("apellidos", "").split()), tuple(resultado.get("nombres", "").split())
                vis = leer_zona_visual(pagina_ok, pistas=p_ap + p_no, pistas_ap=p_ap, pistas_no=p_no)
                salida.update(mejorar_con_zona_visual(resultado, vis, ctx))
                salida["emision"] = emision_desde_visual(vis, resultado["vencimiento"], resultado["nacimiento"])
                if not salida["emision"] and "GTM" in (resultado.get("pais_emisor"), resultado.get("nacionalidad")):
                    salida["emision"] = emision_deducida(resultado["vencimiento"])
                    if salida["emision"]:
                        salida["emision_nota"] = "Deducida (5 años): verifique"
            except Exception:
                pass
            al_parcial(salida)

        threading.Thread(target=fase2, daemon=True).start()
    return resultado


# --------------------------------------------------------------------------
# DPI guatemalteco (documento de identidad, 3 líneas MRZ de 30 caracteres — formato TD1)
# --------------------------------------------------------------------------
_MESES_ES = {"ENE": 1, "FEB": 2, "MAR": 3, "ABR": 4, "MAY": 5, "JUN": 6, "JUL": 7, "AGO": 8, "SEP": 9, "SET": 9,
             "OCT": 10, "NOV": 11, "DIC": 12}


def _sin_tildes(t):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")


def interpretar_td1(l1, l2, l3=""):
    """DPI / tarjeta de identidad (TD1): 3 líneas de 30. Devuelve dict (con 'puntaje' = controles OK) o None."""
    l1, l2 = (l1 + "<" * 30)[:30], (l2 + "<" * 30)[:30]
    if not l1.startswith("I") or len(l1.rstrip("<")) < 14:
        return None
    pais = _forzar_letras(l1[2:5])
    num9, c1 = _forzar_digitos(l1[5:14]), _forzar_digitos(l1[14])
    opcional = l1[15:30]
    nac_s, c_nac = _forzar_digitos(l2[0:6]), _forzar_digitos(l2[6])
    sexo = l2[7] if l2[7] in "MF<" else ("M" if l2[7] in "NH" else "<")
    ven_s, c_ven = _forzar_digitos(l2[8:14]), _forzar_digitos(l2[14])
    nac = _forzar_letras(l2[15:18])
    c_comp = _forzar_digitos(l2[29])
    ok = {"numero": num9.isdigit() and c1.isdigit() and digito_control(num9) == int(c1),
          "nacimiento": nac_s.isdigit() and c_nac.isdigit() and digito_control(nac_s) == int(c_nac),
          "vencimiento": ven_s.isdigit() and c_ven.isdigit() and digito_control(ven_s) == int(c_ven)}
    comp = l1[5:30] + l2[0:7] + l2[8:15] + l2[18:29]
    comp = _forzar_digitos(comp) if False else comp
    try:
        ok["compuesto"] = c_comp.isdigit() and digito_control(comp) == int(c_comp)
    except Exception:
        ok["compuesto"] = False
    nombre = re.sub(r"<+", " ", re.sub(r"[<KCL]{3,}$", "", l3.rstrip("<"))).strip()
    l3 = re.sub(r"[<K]{2,}", "<<", l3.rstrip("<")) if l3 else ""   # el relleno << se lee como K, <K<, KK...
    l3 = re.sub(r"(<<)+", "<<", l3)
    ap, no = _limpiar_nombres(l3) if l3 else ("", "")

    def fecha(s, futuro):
        if not s.isdigit() or len(s) != 6:
            return ""
        aa, mm, dd = int(s[:2]), int(s[2:4]), int(s[4:6])
        hoy = dt.date.today().year % 100
        anio = 2000 + aa if (futuro or aa <= hoy) else 1900 + aa
        try:
            return dt.date(anio, mm, dd).strftime("%d/%m/%Y")
        except ValueError:
            return ""
    cui = num9 + opcional[:4] if (opcional[:4].isdigit() and num9.isdigit()) else ""
    return {"tipo": "I", "pais_emisor": pais, "numero9": num9, "cui": cui, "opcional": opcional,
            "nacimiento": fecha(nac_s, False), "sexo": sexo if sexo != "<" else "", "vencimiento_dpi": fecha(ven_s, True),
            "nacionalidad": nac, "apellidos": ap, "nombres": no, "verificacion": ok,
            "puntaje": sum(bool(v) for v in ok.values())}


def _leer_td1(img):
    """Busca las 3 líneas de 30 caracteres en la mitad inferior del DPI (reverso)."""
    g = ImageOps.grayscale(img)
    mejor, t0 = None, time.perf_counter()
    for arriba in (0.45, 0.0):
        recorte = g.crop((0, int(g.height * arriba), g.width, g.height))
        for _, var in _variantes(recorte, 1800):
            if time.perf_counter() - t0 > 9:
                return mejor
            try:
                texto = leer_texto(var, "mrz")
            except Exception:
                continue
            lineas = [_limpiar_linea(l) for l in texto.splitlines()]
            lineas = [l for l in lineas if 22 <= len(l) <= 36]
            for i in range(len(lineas) - 1):
                if not lineas[i].startswith("I"):
                    continue
                r = interpretar_td1(lineas[i], lineas[i + 1], lineas[i + 2] if i + 2 < len(lineas) else "")
                if r and (mejor is None or r["puntaje"] > mejor["puntaje"]):
                    mejor = r
                if mejor and mejor["puntaje"] >= 4:
                    return mejor
        if mejor and mejor["puntaje"] >= 3:
            break
    return mejor


def _leer_frente_dpi(img):
    """Frente del DPI: CUI, nombres, apellidos y fecha de nacimiento impresos."""
    from collections import Counter
    g = ImageOps.grayscale(img)
    if g.height > g.width * 1.1:      # foto con frente y reverso apilados: el frente es la mitad de arriba
        g = g.crop((0, 0, g.width, int(g.height * 0.56)))
    g = g.resize((1800, max(1, int(g.height * 1800 / g.width))), Image.LANCZOS)
    textos = []
    for variante, modo in ((g, "zona"), (g, "mrz"), (ImageOps.autocontrast(g, cutoff=2), "zona")):
        try:
            textos.append(leer_texto(variante, modo))
        except Exception:
            pass
    out = {"cui": "", "nombres": "", "apellidos": "", "nacimiento": "", "sexo": "", "textos": textos}
    votos = Counter()
    for t in textos:
        for m in re.finditer(r"(?<!\d)(\d{4})\s?(\d{5})\s?(\d{4})(?!\d)", t):
            votos["".join(m.groups())] += 1
        for m in re.finditer(r"(?<!\d)(\d{13})(?!\d)", t):
            votos[m.group(1)] += 1
    if votos:
        validos = [c for c in votos if cui_valido(c)]
        if validos:
            out["cui"] = max(validos, key=lambda c: votos[c])
        else:   # un solo dígito mal leído: se acepta el único cambio que cumple el verificador del CUI
            base = votos.most_common(1)[0][0]
            reparados = [base[:i] + d + base[i + 1:] for i in range(9) for d in "0123456789" if d != base[i] and cui_valido(base[:i] + d + base[i + 1:])]
            out["cui"] = reparados[0] if len(reparados) == 1 else base
            out["cui_dudoso"] = len(reparados) != 1
    rotulos = ("NACIONALIDAD", "FECHA", "SEXO", "PAIS", "FIRMA", "CODIGO", "IDENTIFICACION", "REPUBLICA", "REGISTRO", "GTM")
    parseos = []
    fechas = []
    for t in textos:
        lineas = [re.sub(r"\s+", " ", _sin_tildes(l)).strip().upper() for l in t.splitlines()]
        lineas = [l for l in lineas if l]
        i_no = next((i for i, l in enumerate(lineas) if re.match(r"^NOMBRES?\b", l)), None)
        i_ap = next((i for i, l in enumerate(lineas) if re.match(r"^APELLIDOS?\b", l)), None)
        i_na = next((i for i, l in enumerate(lineas) if re.match(r"^NACIONALIDA", l)), None)

        def bloque(ini, fin):
            res = []
            for l in lineas[ini + 1:(fin if fin else ini + 8)]:
                if re.fullmatch(r"[A-Z]{2,}( [A-Z]{2,})*", l) and not any(p in l for p in rotulos):
                    tk = l.split()
                    conectores = {"DE", "LA", "DEL", "LOS", "LAS", "Y", "SAN", "SANTA", "MC", "VAN", "VON", "DA", "DI"}
                    # en el DPI cada nombre va en su propia línea: una línea de varias palabras desconocidas es ruido del OCR
                    if len(tk) == 1 and len(l) >= 3 or any(t in conectores for t in tk) or all(t in _NOMBRES or t in _APELLIDOS for t in tk):
                        res.append(l)
            return " ".join(res[:3])
        no = bloque(i_no, i_ap if i_ap and i_ap > i_no else None) if i_no is not None else ""
        ap = bloque(i_ap, i_na if i_na and i_na > i_ap else None) if i_ap is not None else ""
        parseos.append((ap, no))
        for m in re.finditer(r"(?<!\d)(\d{1,2})\s*(ENE|FEB|MAR|ABR|MAY|JUN|JUL|AGO|SEP|OCT|NOV|DIC)\s*(\d{4})", " ".join(lineas)):
            try:
                fechas.append(dt.date(int(m.group(3)), _MESES_ES[m.group(2)], int(m.group(1))))
            except ValueError:
                pass
        todo = " ".join(lineas)
        if not out["sexo"]:
            out["sexo"] = "M" if "MASCULINO" in todo else ("F" if "FEMENINO" in todo else "")

    def puntuar(tokens):
        return sum(1 for t in tokens if t in _NOMBRES or t in _APELLIDOS) * 2 + sum(len(t) >= 3 for t in tokens)
    def reparar(tokens):
        return ["J" + t if (t not in _NOMBRES and t not in _APELLIDOS and ("J" + t) in _NOMBRES) else t for t in tokens]
    # lectura sin depender de los rótulos (a menudo ilegibles): las líneas de solo letras que quedan se reparten
    # en nombres (antes del rótulo de apellidos) y apellidos (después)
    claves = ("REPUBLICA", "GUATEMALA", "CENTROAMERICA", "REGISTRO", "NACIONAL", "DOCUMENTO", "PERSONAL", "IDENTIFICACION", "DPI",
              "CODIGO", "UNICO", "NOMBRE", "NAMES", "GIVEN", "SURNAME", "NACIONALIDAD", "NATIONALITY", "COUNTRY", "BIRTH", "SEXO",
              "GENDER", "MASCULINO", "FEMENINO", "FECHA", "DATE", "FIRMA", "HOLDER", "SIGNATURE", "RENAP", "PAIS", "NAC", "OF", "DE LAS")
    for t in textos:
        lineas = [re.sub(r"\s+", " ", _sin_tildes(l)).strip().upper() for l in t.splitlines()]
        i_ap = next((i for i, l in enumerate(lineas) if re.search(r"APELL|PELLID|SURNAM|URNAM", l)), None)
        i_na = next((i for i, l in enumerate(lineas) if re.search(r"NACIONALID|NATIONALIT", l)), None)
        if i_ap is None:
            continue
        def limpias(rango):
            res = []
            for l in rango:
                tk = [x for x in l.split() if len(x) >= 2]
                if tk and re.fullmatch(r"[A-Z ]{3,}", " ".join(tk)) and not any(c in " ".join(tk) for c in claves):
                    res.append(" ".join(tk))
            return res
        antes = [l for l in lineas[:i_ap]]
        for j in range(len(antes) - 1, -1, -1):   # los nombres van después del rótulo NOMBRE/GIVEN
            if re.search(r"NOMBRE|GIVEN|WOMGRE|HOMBRE", antes[j]):
                antes = antes[j:]
                break
        else:
            antes = antes[-6:]
        no2 = " ".join(limpias(antes)[:3])
        ap2 = " ".join(limpias(lineas[i_ap + 1:(i_na if i_na and i_na > i_ap else i_ap + 6)])[:3])
        if no2 or ap2:
            parseos.append((ap2, no2))
    mejor_ap = max((reparar(p[0].split()) for p in parseos), key=puntuar, default=[])
    mejor_no = max((reparar(p[1].split()) for p in parseos), key=puntuar, default=[])
    out["apellidos"], out["nombres"] = " ".join(mejor_ap), " ".join(mejor_no)
    hoy = dt.date.today()
    nacs = sorted(f for f in fechas if f < hoy - dt.timedelta(days=365 * 3))
    if nacs:
        f = nacs[0]
        out["nacimiento"] = f.strftime("%d/%m/%Y")
    return out


def _parece_dpi(img):
    """True si la imagen es un DPI (frente o reverso): se mira el texto impreso y la MRZ de 3 líneas (IDGTM...)."""
    g = ImageOps.grayscale(img)
    cuerpo = g.resize((1100, max(1, int(g.height * 1100 / g.width))), Image.LANCZOS)

    def pista(t):
        t = _sin_tildes(t).upper().replace(" ", "")
        return bool(re.search(r"RENAP|DOCUMENTOPERSONALDEIDENT|CODIGOUNICODEIDENT|REGISTRONACIONALDELASPERSONAS|I?DGTM\d{6}", t))
    try:
        if pista(leer_texto(cuerpo, "zona")):
            return True
        # reverso: la MRZ de 3 líneas empieza por IDGTM; se busca en la mitad inferior con el OCR de MRZ
        inf = g.crop((0, int(g.height * 0.45), g.width, g.height))
        for _, var in _variantes(inf, 1400):
            if pista(leer_texto(var, "mrz")):
                return True
            break
    except Exception:
        pass
    return False


def escanear_dpi(paginas, motor_detalle, t0):
    """Lee un DPI (frente y/o reverso) y devuelve el mismo formato de resultado que el pasaporte, sin fechas del pasaporte."""
    pag = paginas[0]
    td1 = _leer_td1(pag)
    frente = _leer_frente_dpi(pag)
    cui = ""
    if td1 and td1["puntaje"] >= 2 and td1["cui"]:
        cui = td1["cui"]
        if frente["cui"] and frente["cui"][:9] == td1["numero9"] and frente["cui"] != cui and frente["cui"].endswith(td1["cui"][9:]):
            cui = frente["cui"]
    elif frente["cui"]:
        cui = frente["cui"]
    if td1 and frente["cui"] and td1["puntaje"] >= 2 and frente["cui"][:9] != td1["numero9"]:
        frente["cui"] = ""   # el CUI impreso no cuadra con la MRZ: se confía en la MRZ
    ap = frente["apellidos"] or (td1["apellidos"] if td1 else "")
    no = frente["nombres"] or (td1["nombres"] if td1 else "")
    if td1 and td1["puntaje"] >= 3:
        # la MRZ trae solo el primer apellido y el primer nombre: se usan para confirmar el impreso
        if ap and td1["apellidos"] and ap.split()[0] != td1["apellidos"].split()[0] and _distancia(ap.split()[0], td1["apellidos"].split()[0]) <= 2:
            ap = " ".join([td1["apellidos"].split()[0]] + ap.split()[1:])
        if no and td1["nombres"] and no.split()[0] != td1["nombres"].split()[0] and _distancia(no.split()[0], td1["nombres"].split()[0]) <= 2:
            no = " ".join([td1["nombres"].split()[0]] + no.split()[1:])
    # solo se aceptan palabras que la MRZ confirma, que están en los diccionarios o que el OCR repite en 2+ lecturas
    textos_f = [_sin_tildes(t).upper() for t in frente.get("textos", [])]

    def repetida(p):
        return sum(1 for tx in textos_f if re.search(r"(?<![A-Z])" + re.escape(p) + r"(?![A-Z])", tx)) >= 2

    def depurar(tokens, mrz_tokens):
        out = []
        for i, t in enumerate(tokens):
            if any(_parecidos(t, m) for m in mrz_tokens) or t in _NOMBRES or t in _APELLIDOS or t in _PARTICULAS or (repetida(t) and len(t) >= 3):
                out.append(t)
        if mrz_tokens and not any(_parecidos(out[0], mrz_tokens[0]) for _ in [0]) if out else False:
            out = []
        return out or list(mrz_tokens)
    if td1 and td1["puntaje"] >= 2:
        ap = " ".join(depurar(ap.split(), td1["apellidos"].split())) if (ap or td1["apellidos"]) else ""
        no = " ".join(depurar(no.split(), td1["nombres"].split())) if (no or td1["nombres"]) else ""
    else:
        ap = " ".join(t for t in ap.split() if t in _APELLIDOS or t in _PARTICULAS or repetida(t))
        no = " ".join(t for t in no.split() if t in _NOMBRES or repetida(t))
    if not (cui or ap or no):
        return None
    nac = (td1 or {}).get("nacimiento") or frente["nacimiento"]
    verif = dict((td1 or {}).get("verificacion") or {"numero": False, "nacimiento": False, "vencimiento": False, "compuesto": False})
    return {"ok": True, "es_dpi": True, "tipo": "I", "motor": motor_detalle, "segundos": round(time.perf_counter() - t0, 2),
            "apellidos": ap, "nombres": no, "nombre_completo": " ".join(p for p in (no, ap) if p),
            "numero": cui, "numero_nota": "" if ((td1 and td1["puntaje"] >= 3) or (cui and cui_valido(cui) and not frente.get("cui_dudoso"))) else "CUI sin comprobar: verifique",
            "pais_emisor": "GTM", "nacionalidad": "GTM", "nacionalidad_nombre": "Guatemala",
            "nacimiento": nac, "sexo": (td1 or {}).get("sexo") or frente["sexo"],
            "vencimiento": "", "vencimiento_dpi": (td1 or {}).get("vencimiento_dpi", ""),
            "verificacion": verif, "corregidos": [], "puntaje": (td1 or {}).get("puntaje", 0),
            "confianza": "alta" if (td1 and td1["puntaje"] >= 4) else ("media" if (td1 and td1["puntaje"] >= 3) or (cui and ap and no) else "baja"),
            "nombre_parcial": bool(td1 and td1["puntaje"] >= 2 and ap == td1["apellidos"] and no == td1["nombres"]),
            "aviso": "Es un DPI: no trae fecha de vencimiento del pasaporte; llénela a mano."}
