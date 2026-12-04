/* Lógica de fechas del control de pasaportes (sin dependencias del DOM).
   Regla: se necesitan MÁS de 185 días de vigencia a la fecha de REGRESO del viaje (no hay fecha de viaje). */
(function (raiz) {
  'use strict';

  var DIA = 86400000;
  var MINIMO_DIAS = 185;
  var NOMBRES_MES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto',
    'septiembre', 'octubre', 'noviembre', 'diciembre'];
  var MESES_TEXTO = { ene: 1, jan: 1, feb: 2, mar: 3, abr: 4, apr: 4, may: 5, jun: 6, jul: 7,
    ago: 8, aug: 8, sep: 9, set: 9, oct: 10, nov: 11, dic: 12, dec: 12 };

  function pad(n, l) { n = String(n); while (n.length < (l || 2)) n = '0' + n; return n; }
  function diasEnMes(a, m) { return new Date(Date.UTC(a, m, 0)).getUTCDate(); }
  function hacerFecha(a, m, d) { return { a: a, m: m, d: d, t: Date.UTC(a, m - 1, d) }; }
  function aTexto(f) { return f ? pad(f.d) + '/' + pad(f.m) + '/' + pad(f.a, 4) : ''; }
  function desdeTiempo(t) { var x = new Date(t); return hacerFecha(x.getUTCFullYear(), x.getUTCMonth() + 1, x.getUTCDate()); }
  function hoyLocal(ahora) { var x = ahora || new Date(); return hacerFecha(x.getFullYear(), x.getMonth() + 1, x.getDate()); }
  function sumarDias(f, n) { return desdeTiempo(f.t + n * DIA); }
  function diferenciaDias(desde, hasta) { return Math.round((hasta.t - desde.t) / DIA); }
  function sumarMeses(f, n) {
    var idx = f.a * 12 + (f.m - 1) + n, a = Math.floor(idx / 12), m = (idx % 12) + 1;
    return hacerFecha(a, m, Math.min(f.d, diasEnMes(a, m)));
  }

  /* Año de dos dígitos -> cuatro dígitos según el campo */
  function expandirAnio(yy, campo, hoy) {
    var actual = (hoy || hoyLocal()).a % 100;
    if (campo === 'emision') return yy <= actual ? 2000 + yy : 1900 + yy;
    return 2000 + yy;
  }

  /* Validación estricta de "dd/mm/aaaa" con mensajes específicos */
  function validarTexto(texto) {
    texto = (texto || '').trim();
    if (!texto) return { estado: 'vacio' };
    if (texto.length < 10) return { estado: 'parcial' };
    var m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(texto);
    if (!m) return { estado: 'error', mensaje: 'Use el formato dd/mm/aaaa' };
    var d = +m[1], mes = +m[2], a = +m[3];
    if (mes < 1 || mes > 12) return { estado: 'error', mensaje: 'El mes debe estar entre 01 y 12' };
    if (d < 1) return { estado: 'error', mensaje: 'El día no puede ser 00' };
    var max = diasEnMes(a, mes);
    if (d > max) {
      return { estado: 'error', mensaje: NOMBRES_MES[mes - 1].replace(/^./, function (c) { return c.toUpperCase(); }) +
        ' de ' + a + ' solo tiene ' + max + ' días' };
    }
    if (a < 1900 || a > 2100) return { estado: 'error', mensaje: 'El año debe estar entre 1900 y 2100' };
    return { estado: 'ok', fecha: hacerFecha(a, mes, d) };
  }

  /* Mientras se escribe: solo dígitos, con las diagonales puestas solas */
  function formatearMientras(valor) {
    var s = String(valor).replace(/\D/g, '').slice(0, 8), r = s.slice(0, 2);
    if (s.length > 2) r += '/' + s.slice(2, 4);
    if (s.length > 4) r += '/' + s.slice(4);
    return r;
  }

  /* Acepta pegar: 2026-03-15, 15-3-26, 15.03.2026, 15 mar 2026, 15032026... */
  function normalizar(texto, campo, hoy) {
    var t = String(texto || '').trim().toLowerCase();
    if (!t) return null;
    var a, m, d, r;
    if ((r = /^(\d{4})[\/\-\.\s](\d{1,2})[\/\-\.\s](\d{1,2})$/.exec(t))) { a = +r[1]; m = +r[2]; d = +r[3]; }
    else if ((r = /^(\d{1,2})[\/\-\.\s]+([a-záé]{3,})[a-z\.]*[\/\-\.\s]*(\d{2,4})$/.exec(t))) {
      m = MESES_TEXTO[r[2].slice(0, 3)]; if (!m) return null; d = +r[1]; a = +r[3];
    }
    else if ((r = /^(\d{1,2})[\/\-\.\s]+(\d{1,2})[\/\-\.\s]+(\d{2}|\d{4})$/.exec(t))) { d = +r[1]; m = +r[2]; a = +r[3]; }
    else if ((r = /^(\d{2})(\d{2})(\d{4})$/.exec(t))) { d = +r[1]; m = +r[2]; a = +r[3]; }
    else if ((r = /^(\d{2})(\d{2})(\d{2})$/.exec(t))) { d = +r[1]; m = +r[2]; a = +r[3]; }
    else return null;
    if (a < 100) a = expandirAnio(a, campo, hoy);
    return pad(d) + '/' + pad(m) + '/' + pad(a, 4);
  }

  /* Diferencia en años/meses/días entre dos fechas (desde <= hasta).
     Se suman meses completos a "desde" (ajustando fin de mes) y lo que sobra son días. */
  function desglose(desde, hasta) {
    var meses = (hasta.a - desde.a) * 12 + (hasta.m - desde.m);
    if (sumarMeses(desde, meses).t > hasta.t) meses--;
    var dias = diferenciaDias(sumarMeses(desde, meses), hasta);
    return { anios: Math.floor(meses / 12), meses: meses % 12, dias: dias };
  }
  function textoDesglose(x) {
    var p = [];
    if (x.anios) p.push(x.anios + (x.anios === 1 ? ' año' : ' años'));
    if (x.meses) p.push(x.meses + (x.meses === 1 ? ' mes' : ' meses'));
    if (x.dias || !p.length) p.push(x.dias + (x.dias === 1 ? ' día' : ' días'));
    return p.length > 1 ? p.slice(0, -1).join(', ') + ' y ' + p[p.length - 1] : p[0];
  }
  function textoDias(n) { return n === 1 ? '1 día vigente' : n + ' días vigentes'; }
  function fmtMiles(n) { return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ','); }

  var ETIQUETA = { emision: 'EMISIÓN', vencimiento: 'VENCIMIENTO', regreso: 'REGRESO' };
  var ORDEN = ['emision', 'vencimiento', 'regreso'];

  function dias(n) { return n + (n === 1 ? ' día' : ' días'); }

  /* Evaluación completa. entrada: {emision, vencimiento, regreso} en texto dd/mm/aaaa.
     Regla: el pasaporte debe tener MÁS de 185 días de vigencia a la fecha de REGRESO del viaje. */
  function evaluar(entrada, hoy) {
    hoy = hoy || hoyLocal();
    var campos = {}, avisos = [], k;
    ORDEN.forEach(function (c) { campos[c] = validarTexto(entrada[c]); });
    var E = campos.emision.fecha, V = campos.vencimiento.fecha, R = campos.regreso.fecha;
    var res = { campos: campos, avisos: avisos, hoy: hoy, minimoDias: MINIMO_DIAS,
      diasVigentes: null, diasRegreso: null, diasRef: null,
      estado: { codigo: 'neutro', tipo: 'neutro', titulo: '' } };

    // La vigencia total se calcula siempre que emisión y vencimiento sean válidos
    if (E && V && V.t > E.t) { res.diasVigentes = diferenciaDias(E, V); res.desgloseVigencia = desglose(E, V); }

    // 1) Fechas mal escritas
    var malo = ORDEN.filter(function (c) { return campos[c].estado === 'error'; })[0];
    if (malo) {
      var malEV = campos.emision.estado === 'error' || campos.vencimiento.estado === 'error';
      res.estado = { codigo: 'invalida', tipo: 'error', titulo: 'VERIFIQUE LA FECHA DE ' + ETIQUETA[malo] };
      res.diasVigentesTexto = malEV ? 'FECHA INVÁLIDA' : null;
      res.diasRefTexto = 'FECHA INVÁLIDA';
      for (k in campos) if (campos[k].estado === 'error') avisos.push({ tipo: 'error', texto: campos[k].mensaje, campo: k });
      return res;
    }

    // 2) Coherencia entre fechas (se revisa aunque falten otras)
    function inconsistente(titulo, texto, campo) {
      res.estado = { codigo: 'inconsistente', tipo: 'error', titulo: titulo };
      res.diasVigentesTexto = res.diasVigentes == null ? '0 días vigentes' : null;
      res.diasRefTexto = 'FECHAS INCONSISTENTES';
      avisos.push({ tipo: 'error', texto: texto, campo: campo });
      return res;
    }
    if (E && V) {
      if (V.t === E.t) { res.diasVigentesTexto = '0 días vigentes'; return inconsistente('EL VENCIMIENTO ES IGUAL A LA EMISIÓN', 'La fecha de vencimiento no puede ser igual a la de emisión.', 'vencimiento'); }
      if (V.t < E.t) { res.diasVigentesTexto = '0 días vigentes'; return inconsistente('EL VENCIMIENTO ES ANTERIOR A LA EMISIÓN', 'El pasaporte vence antes de su emisión: revise ambas fechas.', 'vencimiento'); }
      var tope = sumarMeses(E, 12 * 10); // 10 años, más 8 días de tolerancia
      if (res.diasVigentes < 360) avisos.push({ tipo: 'warn', campo: 'vencimiento', texto: 'Vigencia total de solo ' + res.diasVigentes + ' días: es poco común, verifique emisión y vencimiento.' });
      else if (V.t > tope.t + 8 * DIA) avisos.push({ tipo: 'warn', campo: 'vencimiento', texto: 'Vigencia total de ' + textoDesglose(res.desgloseVigencia) + ': supera los 10 años, verifique las fechas.' });
    }
    if (E && R && R.t < E.t) return inconsistente('EL REGRESO ES ANTERIOR A LA EMISIÓN', 'La fecha de regreso es anterior a la emisión del pasaporte.', 'regreso');

    // 3) Avisos que no bloquean
    if (E && E.t > hoy.t) avisos.push({ tipo: 'warn', campo: 'emision', texto: 'La fecha de emisión es posterior a hoy (en ' + dias(diferenciaDias(hoy, E)) + ').' });
    if (R) {
      if (R.t < hoy.t) avisos.push({ tipo: 'warn', campo: 'regreso', texto: 'La fecha de regreso ya pasó (hace ' + dias(diferenciaDias(R, hoy)) + ').' });
      else if (R.t === hoy.t) avisos.push({ tipo: 'info', campo: 'regreso', texto: 'El regreso es hoy.' });
    }
    if (V) {
      var restoHoy = diferenciaDias(hoy, V);
      res.vigenciaHoy = restoHoy;
      if (restoHoy < 0) avisos.push({ tipo: 'error', campo: 'vencimiento', texto: 'El pasaporte ya está vencido (venció hace ' + dias(-restoHoy) + ').' });
      else if (restoHoy === 0) avisos.push({ tipo: 'error', campo: 'vencimiento', texto: 'El pasaporte vence hoy.' });
      else if (restoHoy <= MINIMO_DIAS && !R) avisos.push({ tipo: 'warn', campo: 'vencimiento', texto: 'Le quedan ' + restoHoy + ' días de vigencia: menos de ' + (MINIMO_DIAS + 1) + ' días.' });
    }

    // 4) Resultado principal: se mide contra la fecha de REGRESO
    if (V && R) {
      res.limiteRegreso = sumarDias(R, MINIMO_DIAS + 1); // vencimiento mínimo requerido
      if (R.t > V.t) {
        res.diasRef = 0; res.diasRegreso = 0; res.diasRefTexto = '0 días vigentes';
        res.estado = { codigo: 'vencido_regreso', tipo: 'error', titulo: 'PASAPORTE VENCE ANTES DEL REGRESO' };
        avisos.unshift({ tipo: 'error', campo: 'regreso', texto: 'Vence el ' + aTexto(V) + ', ' + dias(diferenciaDias(V, R)) + ' antes del regreso.' });
      } else {
        res.diasRef = diferenciaDias(R, V);
        res.diasRegreso = res.diasRef;
        res.desgloseRef = desglose(R, V);
        if (res.diasRef <= MINIMO_DIAS) {
          res.estado = { codigo: 'renovacion', tipo: 'error', titulo: 'PASAPORTE NECESITA RENOVACIÓN' };
          avisos.unshift({ tipo: 'error', campo: 'regreso', texto: 'Al regresar le quedarían ' + res.diasRef + ' días; se requieren más de ' + MINIMO_DIAS + '. Debe vencer el ' + aTexto(res.limiteRegreso) + ' o después.' });
        } else {
          res.estado = { codigo: 'vigente', tipo: 'ok', titulo: 'PASAPORTE VIGENTE' };
          avisos.unshift({ tipo: 'ok', campo: 'regreso', texto: 'Al regresar le quedarían ' + textoDesglose(res.desgloseRef) + ' (' + res.diasRef + ' días).' });
        }
      }
    } else if (V) {
      res.estado = { codigo: 'falta_regreso', tipo: 'neutro', titulo: 'INGRESE LA FECHA DE REGRESO' };
    }
    return res;
  }

  var API = { MINIMO_DIAS: MINIMO_DIAS, DIA: DIA, pad: pad, diasEnMes: diasEnMes, hacerFecha: hacerFecha,
    aTexto: aTexto, desdeTiempo: desdeTiempo, hoyLocal: hoyLocal, sumarDias: sumarDias, sumarMeses: sumarMeses,
    diferenciaDias: diferenciaDias, expandirAnio: expandirAnio, validarTexto: validarTexto,
    formatearMientras: formatearMientras, normalizar: normalizar, desglose: desglose, textoDesglose: textoDesglose,
    textoDias: textoDias, fmtMiles: fmtMiles, evaluar: evaluar, NOMBRES_MES: NOMBRES_MES };
  if (typeof module !== 'undefined' && module.exports) module.exports = API; else raiz.Fechas = API;
})(typeof window !== 'undefined' ? window : globalThis);
