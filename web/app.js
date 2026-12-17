/* Dream & Travel - Pasaportes: interfaz, calendario y escáner */
(function () {
  'use strict';
  var F = window.Fechas;
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };

  var FECHAS = ['emision', 'vencimiento', 'regreso'];
  var TEXTOS = ['nombre', 'numero', 'nacionalidad'];
  var valoresEscaneo = {};
  var el = {};
  TEXTOS.concat(FECHAS).forEach(function (id) { el[id] = document.getElementById(id); });
  var caja = function (id) { return $('.campo[data-campo="' + id + '"]'); };

  var ICONOS = {
    ok: '<svg viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>',
    error: '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>',
    warn: '<svg viewBox="0 0 24 24"><path d="M12 4l9 16H3L12 4zM12 10v4M12 17.5v.1"/></svg>',
    info: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8v.1"/></svg>',
    neutro: '<svg viewBox="0 0 100 100" style="fill:currentColor;stroke:none"><path d="M50 6C53 6 55 12 55 20L55 38L92 58L92 66L55 56L55 80L66 88L66 94L50 90L34 94L34 88L45 80L45 56L8 66L8 58L45 38L45 20C45 12 47 6 50 6Z"/></svg>'
  };

  /* ---------------- Utilidades ---------------- */
  function api() { return (window.pywebview && window.pywebview.api) || null; }

  function avisar(texto, opciones) {
    opciones = opciones || {};
    var caja_ = $('#avisos-flotantes'), n = document.createElement('div');
    n.className = 'flotante' + (opciones.error ? ' error' : '');
    var t = document.createElement('span'); t.textContent = texto; n.appendChild(t);
    if (opciones.accion) {
      var b = document.createElement('button'); b.type = 'button'; b.textContent = opciones.accion;
      b.onclick = function () { opciones.alAccion(); quitar(); };
      n.appendChild(b);
    }
    caja_.appendChild(n);
    var cerrado = false;
    function quitar() { if (cerrado) return; cerrado = true; n.classList.add('sale'); setTimeout(function () { n.remove(); }, 200); }
    setTimeout(quitar, opciones.duracion || 3200);
  }

  function animarNumero(nodo, destino) {
    var actual = Number(nodo.dataset.v || 0);
    nodo.dataset.v = destino;
    cancelAnimationFrame(nodo._raf);
    if (actual === destino) { nodo.textContent = F.fmtMiles(destino); return; }
    var t0 = performance.now(), dur = 380;
    (function paso(t) {
      var p = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - p, 3);
      nodo.textContent = F.fmtMiles(Math.round(actual + (destino - actual) * e));
      if (p < 1) nodo._raf = requestAnimationFrame(paso);
    })(t0);
  }

  function ponerInsignia(id, tipo, texto) {
    var b = $('.insignia', caja(id));
    if (!tipo) { b.hidden = true; return; }
    b.hidden = false; b.className = 'insignia ' + tipo; b.textContent = texto;
  }

  function destello(id) {
    var c = caja(id); c.classList.remove('destello'); void c.offsetWidth; c.classList.add('destello');
  }

  /* ---------------- Cálculo y pintado ---------------- */
  var ultimoCodigo = null;
  var lineaListo = false;

  function leer() { return { emision: el.emision.value, vencimiento: el.vencimiento.value, regreso: el.regreso.value }; }

  function recalcular() {
    var r = F.evaluar(leer());
    var E = r.campos.emision.fecha, V = r.campos.vencimiento.fecha, G = r.campos.regreso.fecha;
    if (!E && V && G && r.estado.tipo !== 'error') {
      r.avisos.push({ tipo: 'info', texto: 'Sin la fecha de emisión no se puede calcular la vigencia total, pero el regreso sí se evalúa.', campo: 'emision' });
    }
    pintarCampos(r);
    pintarEstado(r);
    pintarMetricas(r);
    pintarLinea(r, E, V, G);
    pintarAvisos(r, E, V, G);
    return r;
  }

  function pintarCampos(r) {
    FECHAS.forEach(function (id) {
      var c = caja(id), msg = $('.mensaje', c), v = r.campos[id], estado = '', texto = '';
      if (v.estado === 'error') { estado = 'error'; texto = v.mensaje; }
      else {
        var a = r.avisos.filter(function (x) { return x.campo === id && (x.tipo === 'error' || x.tipo === 'warn'); })[0];
        if (a) { estado = a.tipo === 'error' ? 'error' : 'aviso'; texto = a.texto; }
        else if (v.estado === 'ok') estado = 'ok';
      }
      if (estado) c.dataset.estado = estado; else delete c.dataset.estado;
      msg.textContent = texto;
    });
  }

  var DETALLE = {
    neutro: 'Ingrese emisión, vencimiento y regreso para ver el resultado.',
    falta_regreso: 'Falta la fecha de regreso: los ' + F.MINIMO_DIAS + ' días se cuentan hasta ese día.',
    renovacion: 'Se requieren más de ' + F.MINIMO_DIAS + ' días de vigencia a la fecha del regreso.',
    vencido_regreso: 'El pasaporte vence antes del regreso del viaje.',
    invalida: 'Corrija la fecha marcada en rojo.',
    inconsistente: 'Revise las fechas marcadas en rojo.'
  };

  function pintarEstado(r) {
    var nodo = $('#estado'), e = r.estado, tipo = e.tipo === 'neutro' ? 'neutro' : e.tipo;
    nodo.className = 'estado ' + tipo;
    $('#estado-icono').innerHTML = ICONOS[tipo === 'neutro' ? 'neutro' : (tipo === 'ok' ? 'ok' : 'error')];
    $('#estado-titulo').textContent = e.titulo || 'Complete los datos';
    var detalle = DETALLE[e.codigo] || '';
    if (e.codigo === 'vigente') {
      detalle = 'Más de ' + F.MINIMO_DIAS + ' días de vigencia al regreso: quedan ' + F.textoDesglose(r.desgloseRef) + '.';
    }
    $('#estado-detalle').textContent = detalle;
    if (e.codigo !== ultimoCodigo && nodo.animate) nodo.animate([{ transform: 'scale(.965)' }, { transform: 'scale(1.012)', offset: .6 }, { transform: 'none' }], { duration: 380, easing: 'cubic-bezier(.2,.8,.2,1)' });
    ultimoCodigo = e.codigo;
  }

  function unidad(n) { return n === 1 ? 'día vigente' : 'días vigentes'; }

  function pintarMetrica(sufijo, dias, textoEspecial, sub, mala) {
    var cont = $('#metrica-' + sufijo), b = $('#val-' + sufijo), u = $('#uni-' + sufijo);
    cont.classList.toggle('invalida', !!textoEspecial);
    cont.classList.toggle('mala', !!mala && !textoEspecial);
    if (textoEspecial) { cancelAnimationFrame(b._raf); b.dataset.v = 0; b.textContent = textoEspecial; }
    else { animarNumero(b, dias || 0); u.textContent = unidad(dias || 0); }
    $('#sub-' + sufijo).textContent = sub;
  }

  function pintarMetricas(r) {
    var subV = r.desgloseVigencia ? F.textoDesglose(r.desgloseVigencia) + ' en total' : 'Desde la emisión hasta el vencimiento';
    pintarMetrica('vigentes', r.diasVigentes, r.diasVigentesTexto && r.diasVigentesTexto !== '0 días vigentes' ? r.diasVigentesTexto : null, subV, false);
    var especial = r.diasRefTexto && r.diasRefTexto !== '0 días vigentes' ? r.diasRefTexto : null;
    $('#etq-ref').textContent = 'DÍAS VIGENTES A LA FECHA DEL REGRESO';
    var sub = 'Desde el regreso hasta el vencimiento';
    if (r.desgloseRef) sub = F.textoDesglose(r.desgloseRef) + ' al regresar';
    else if (r.estado.codigo === 'vencido_regreso') sub = 'Vence antes del regreso';
    pintarMetrica('ref', r.diasRef, especial, sub, r.estado.codigo === 'vencido_regreso');
  }

  /* ---- Línea de tiempo ---- */
  function asegurarLinea() {
    if (lineaListo) return;
    var l = $('#linea');
    l.innerHTML = '<div class="linea-pista"><div class="linea-pasado"></div><div class="linea-zona"></div></div>' +
      '<div class="marca-punto" data-k="emision" style="--c:var(--m-emision)"><b>EMISIÓN</b><i></i></div>' +
      '<div class="marca-punto" data-k="hoy" style="--c:var(--m-hoy)"><b style="top:30px">HOY</b><i></i></div>' +
      '<div class="marca-punto" data-k="regreso" style="--c:var(--m-regreso)"><b>REGRESO</b><i></i></div>' +
      '<div class="marca-punto" data-k="vencimiento" style="--c:var(--m-vence)"><b style="top:30px">VENCE</b><i></i></div>';
    lineaListo = true;
  }

  function pintarLinea(r, E, V, G) {
    var l = $('#linea'), ley = $('#leyenda');
    if (!(E && V && V.t > E.t)) {
      lineaListo = false;
      l.innerHTML = '<div class="linea-vacia">Aparecerá cuando haya emisión y vencimiento válidos.</div>';
      ley.innerHTML = ''; return;
    }
    asegurarLinea();
    var ini = E.t, fin = Math.max(V.t, G ? G.t : 0), total = fin - ini || 1, hoy = r.hoy;
    var pct = function (t) { return Math.max(0, Math.min(100, (t - ini) / total * 100)); };
    var enRango = hoy.t >= ini && hoy.t <= fin;
    var pos = { emision: 0, hoy: pct(hoy.t), regreso: G ? pct(G.t) : null, vencimiento: pct(V.t) };
    $$('.marca-punto', l).forEach(function (m) {
      var k = m.dataset.k, p = pos[k], visible = p !== null && (k !== 'hoy' || enRango);
      m.style.display = visible ? '' : 'none';
      if (visible) m.style.left = p + '%';
    });
    $('.linea-pasado', l).style.width = pct(Math.min(hoy.t, fin)) * (hoy.t >= ini ? 1 : 0) + '%';
    var zIni = Math.max(ini, V.t - F.MINIMO_DIAS * F.DIA);
    var zona = $('.linea-zona', l);
    zona.style.left = pct(zIni) + '%'; zona.style.width = (pct(V.t) - pct(zIni)) + '%'; zona.style.right = 'auto';

    var items = ['<li><i style="--c:var(--m-emision)"></i>Emisión <b>' + F.aTexto(E) + '</b></li>'];
    if (enRango) items.push('<li><i style="--c:var(--m-hoy)"></i>Hoy <b>' + F.aTexto(hoy) + '</b></li>');
    if (G) items.push('<li><i style="--c:var(--m-regreso)"></i>Regreso <b>' + F.aTexto(G) + '</b></li>');
    items.push('<li><i style="--c:var(--m-vence)"></i>Vencimiento <b>' + F.aTexto(V) + '</b></li>');
    items.push('<li><i class="zona"></i>Últimos ' + F.MINIMO_DIAS + ' días (zona de riesgo)</li>');
    ley.innerHTML = items.join('');
  }

  function pintarAvisos(r, E, V, G) {
    var ul = $('#avisos'), html = '', lista = r.avisos.filter(function (a) { return a.tipo !== 'ok'; });
    var orden = { error: 0, warn: 1, ok: 2, info: 3 };
    lista.sort(function (a, b) { return orden[a.tipo] - orden[b.tipo]; });
    if (!lista.length) {
      var algo = E || V || G;
      html = '<li class="vacio">' + (algo ? 'Sin avisos: los datos ingresados son coherentes.' : 'Ingrese las fechas para revisar el pasaporte.') + '</li>';
    }
    lista.forEach(function (a) {
      html += '<li class="' + a.tipo + '">' + ICONOS[a.tipo === 'ok' ? 'ok' : (a.tipo === 'warn' ? 'warn' : (a.tipo === 'error' ? 'error' : 'info'))] + '<span></span></li>';
    });
    ul.innerHTML = html;
    $$('li:not(.vacio) span', ul).forEach(function (s, i) { s.textContent = lista[i].texto; });
  }

  /* ---------------- Campos de fecha ---------------- */
  function colocarCursor(inp, digitos) {
    var cuenta = 0, pos = 0;
    while (pos < inp.value.length && cuenta < digitos) { if (/\d/.test(inp.value[pos])) cuenta++; pos++; }
    inp.setSelectionRange(pos, pos);
  }

  FECHAS.forEach(function (id) {
    var inp = el[id];
    inp.addEventListener('input', function () {
      ponerInsignia(id, null);
      var v = inp.value;
      if (/^[\d\/]*$/.test(v)) {
        var pos = inp.selectionStart, antes = v.slice(0, pos).replace(/\D/g, '').length;
        var f = F.formatearMientras(v);
        if (f !== v) { inp.value = f; if (pos < v.length) colocarCursor(inp, antes); }
      }
      recalcular();
    });
    inp.addEventListener('blur', function () {
      var n = F.normalizar(inp.value, id);
      if (n && n !== inp.value) { inp.value = n; recalcular(); }
    });
    inp.addEventListener('paste', function (e) {
      var texto = (e.clipboardData && e.clipboardData.getData('text')) || '';
      if (!texto) return; // imagen: la toma el escáner
      e.preventDefault(); ponerInsignia(id, null);
      inp.value = F.normalizar(texto, id) || F.formatearMientras(texto);
      recalcular();
    });
    inp.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') {
        e.preventDefault();
        var sig = FECHAS[FECHAS.indexOf(id) + 1];
        if (sig) el[sig].focus(); else inp.blur();
      } else if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
        e.preventDefault();
        var s = e.key === 'ArrowUp' ? 1 : -1, v = F.validarTexto(inp.value), hoy = F.hoyLocal(), nueva;
        if (v.estado !== 'ok') nueva = hoy;
        else if (e.ctrlKey) nueva = F.sumarMeses(v.fecha, 12 * s);
        else if (e.shiftKey) nueva = F.sumarMeses(v.fecha, s);
        else nueva = F.sumarDias(v.fecha, s);
        ponerInsignia(id, null); inp.value = F.aTexto(nueva); recalcular();
      } else if (e.key === 'F4' || (e.altKey && e.key === 'ArrowDown')) {
        e.preventDefault(); Cal.abrir(id);
      }
    });
  });
  TEXTOS.forEach(function (id) { el[id].addEventListener('input', function () { ponerInsignia(id, null); }); });
  $$('.btn-cal').forEach(function (b) { b.addEventListener('click', function () { Cal.abrir(b.dataset.para); }); });

  /* ---------------- Calendario ---------------- */
  var Cal = (function () {
    var nodo = $('#calendario'), idActual = null, vista = null, foco = null, abierto = false;
    var DIAS = ['L', 'M', 'M', 'J', 'V', 'S', 'D'];
    var FLECHA_IZQ = '<svg viewBox="0 0 24 24"><path d="M15 5l-7 7 7 7"/></svg>';
    var FLECHA_DER = '<svg viewBox="0 0 24 24"><path d="M9 5l7 7-7 7"/></svg>';

    function seleccionada() { var v = F.validarTexto(el[idActual].value); return v.estado === 'ok' ? v.fecha : null; }

    function armar() {
      var hoy = F.hoyLocal(), sel = seleccionada(), h = '';
      h += '<div class="cal-cab"><button type="button" data-d="-1" aria-label="Mes anterior">' + FLECHA_IZQ + '</button>';
      h += '<select data-s="m" aria-label="Mes">';
      F.NOMBRES_MES.forEach(function (n, i) { h += '<option value="' + (i + 1) + '"' + (i + 1 === vista.m ? ' selected' : '') + '>' + n.charAt(0).toUpperCase() + n.slice(1) + '</option>'; });
      h += '</select><select data-s="a" aria-label="Año">';
      var desde = Math.min(1950, vista.a), hasta = Math.max(2100, vista.a);
      for (var a = hasta; a >= desde; a--) h += '<option value="' + a + '"' + (a === vista.a ? ' selected' : '') + '>' + a + '</option>';
      h += '</select><button type="button" data-d="1" aria-label="Mes siguiente">' + FLECHA_DER + '</button></div>';
      h += '<div class="cal-semana">' + DIAS.map(function (d) { return '<span>' + d + '</span>'; }).join('') + '</div><div class="cal-dias">';
      var primero = new Date(Date.UTC(vista.a, vista.m - 1, 1)), offset = (primero.getUTCDay() + 6) % 7, t0 = primero.getTime() - offset * F.DIA;
      for (var i = 0; i < 42; i++) {
        var f = F.desdeTiempo(t0 + i * F.DIA), cls = 'cal-dia';
        if (f.m !== vista.m) cls += ' fuera';
        if (f.t === hoy.t) cls += ' hoy';
        if (sel && f.t === sel.t) cls += ' sel';
        if (foco && f.t === foco.t) cls += ' foco';
        h += '<button type="button" class="' + cls + '" data-t="' + f.t + '" tabindex="-1">' + f.d + '</button>';
      }
      h += '</div><div class="cal-pie"><button type="button" data-a="hoy">Hoy</button><button type="button" data-a="limpiar">Limpiar</button></div>';
      nodo.innerHTML = h;
    }

    function mover(meses) {
      var f = F.sumarMeses(F.hacerFecha(vista.a, vista.m, 1), meses); vista = { a: f.a, m: f.m }; armar();
    }

    function colocar(inpCaja) {
      var r = inpCaja.getBoundingClientRect(), ancho = 296, alto = 340, x = r.left, y = r.bottom + 6;
      if (x + ancho > window.innerWidth - 8) x = window.innerWidth - ancho - 8;
      if (x < 8) x = 8;
      var arriba = y + alto > window.innerHeight - 8 && r.top - alto - 6 > 8;
      if (arriba) y = r.top - alto - 6;
      nodo.style.left = x + 'px'; nodo.style.top = y + 'px';
      nodo.style.setProperty('--origen', (arriba ? 'bottom' : 'top') + ' left');
    }

    function abrir(id) {
      if (abierto && idActual === id) { cerrar(); return; }
      idActual = id;
      var base = seleccionada() || F.hoyLocal();
      vista = { a: base.a, m: base.m }; foco = base;
      armar();
      nodo.classList.remove('cerrando'); nodo.hidden = false; abierto = true;
      colocar($('.entrada-caja', caja(id)));
    }

    function cerrar(devolverFoco) {
      if (!abierto) return;
      abierto = false; nodo.classList.add('cerrando');
      setTimeout(function () { if (!abierto) { nodo.hidden = true; nodo.classList.remove('cerrando'); } }, 120);
      if (devolverFoco && idActual) el[idActual].focus();
    }

    function elegir(f) {
      ponerInsignia(idActual, null);
      el[idActual].value = F.aTexto(f); recalcular(); cerrar(true);
    }

    nodo.addEventListener('click', function (e) {
      var b = e.target.closest('button'); if (!b) return;
      if (b.dataset.d) mover(+b.dataset.d);
      else if (b.dataset.t) elegir(F.desdeTiempo(+b.dataset.t));
      else if (b.dataset.a === 'hoy') elegir(F.hoyLocal());
      else if (b.dataset.a === 'limpiar') { ponerInsignia(idActual, null); el[idActual].value = ''; recalcular(); cerrar(true); }
    });
    nodo.addEventListener('change', function (e) {
      var s = e.target.dataset.s; if (!s) return;
      if (s === 'm') vista.m = +e.target.value; else vista.a = +e.target.value;
      armar();
    });
    document.addEventListener('mousedown', function (e) {
      if (abierto && !nodo.contains(e.target) && !e.target.closest('.btn-cal')) cerrar();
    });
    document.addEventListener('keydown', function (e) {
      if (!abierto || e.target.tagName === 'SELECT') return;
      var paso = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[e.key];
      if (e.key === 'Escape') { e.preventDefault(); cerrar(true); }
      else if (paso) {
        e.preventDefault(); foco = F.sumarDias(foco, paso);
        vista = { a: foco.a, m: foco.m }; armar();
      } else if (e.key === 'PageUp' || e.key === 'PageDown') {
        e.preventDefault(); mover(e.key === 'PageUp' ? -1 : 1);
      } else if (e.key === 'Enter' && foco) { e.preventDefault(); elegir(foco); }
    });
    window.addEventListener('resize', function () { cerrar(); });
    return { abrir: abrir, cerrar: cerrar };
  })();

  /* ---------------- Escáner ---------------- */
  var escaneando = false, temporizadorEmision = null, emisionGuardada = null, escanerCaja = $('#escaner');

  function campoSet(id, valor, tipo, texto) {
    el[id].value = valor || '';
    ponerInsignia(id, valor ? tipo : null, texto);
    if (valor) destello(id);
  }

  function empezarEscaneo() {
    escaneando = true; emisionGuardada = null; escanerCaja.classList.add('escaneando');
    var r = $('#escaner-resultado'); r.hidden = true;
    ['nombre', 'numero', 'nacionalidad', 'vencimiento', 'emision'].forEach(function (id) { caja(id).classList.add('cargando'); });
  }
  function terminarEscaneo() {
    escaneando = false; escanerCaja.classList.remove('escaneando');
    ['nombre', 'numero', 'nacionalidad', 'vencimiento'].forEach(function (id) { caja(id).classList.remove('cargando'); });
  }
  function mostrarResultado(html, error) {
    var r = $('#escaner-resultado'); r.hidden = false; r.className = 'escaner-resultado' + (error ? ' error' : ''); r.innerHTML = html;
  }
  function chip(texto, tipo) { var s = document.createElement('span'); s.className = 'chip ' + (tipo || ''); s.textContent = texto; return s.outerHTML; }

  function mostrarError(texto) {
    terminarEscaneo(); caja('emision').classList.remove('cargando');
    mostrarResultado('<strong>No se pudo escanear.</strong> ' + escapar(texto), true);
    avisar('No se pudo escanear el documento', { error: true });
  }
  function escapar(s) { var d = document.createElement('div'); d.textContent = s; return d.innerHTML; }

  /* Cambia las etiquetas según el documento leído (pasaporte o DPI) con un fundido corto */
  var modoDocumento = 'pasaporte';
  function cambiarTexto(nodo, texto) {
    if (!nodo || nodo.textContent === texto) return;
    nodo.classList.add('etq-cambia');
    setTimeout(function () { nodo.textContent = texto; nodo.classList.remove('etq-cambia'); }, 110);
  }
  function modoDoc(tipo) {
    if (tipo === modoDocumento) return;
    modoDocumento = tipo;
    var dpi = tipo === 'dpi';
    document.body.classList.toggle('modo-dpi', dpi);
    cambiarTexto($('label[for="numero"]'), dpi ? 'NÚMERO DE DPI (CUI)' : 'NÚMERO DE PASAPORTE');
    cambiarTexto($('#estado .etq'), dpi ? 'DPI LEÍDO' : 'ESTADO DEL PASAPORTE');
    el.numero.placeholder = 'Opcional';
  }
  FECHAS.forEach(function (id) { el[id].addEventListener('input', function () { modoDoc('pasaporte'); }); });

  function aplicarDpi(r) {
    modoDoc('dpi');
    campoSet('nombre', r.nombre_completo, 'scan', 'Escaneado');
    campoSet('numero', r.numero, r.numero_nota ? 'revisar' : 'scan', r.numero_nota ? 'Revisar' : 'CUI del DPI');
    valoresEscaneo = { nombre: el.nombre.value, numero: el.numero.value, nacionalidad: '' };
    campoSet('nacionalidad', r.nacionalidad_nombre || r.nacionalidad, 'scan', 'Escaneado');
    valoresEscaneo.nacionalidad = el.nacionalidad.value;
    var chips = chip('DPI leído en ' + r.segundos + ' s', 'ok') + chip(r.motor || 'OCR');
    if (r.nacimiento) chips += chip('Nacimiento ' + r.nacimiento, 'ok');
    if (r.vencimiento_dpi) chips += chip('DPI vence ' + r.vencimiento_dpi);
    var parcial = r.nombre_parcial ? '<div style="margin-top:6px;color:var(--acento-ambar)">El nombre salió de la franja del DPI, que solo trae el primer nombre y el primer apellido: complete el resto.</div>' : '';
    var aviso = parcial + '<div style="margin-top:6px;color:var(--acento-ambar)">Es un DPI: se llenaron nombre, CUI y nacionalidad. Las fechas del pasaporte (emisión y vencimiento) no vienen en el DPI: escanee el pasaporte o escríbalas.</div>';
    mostrarResultado('<strong>DPI escaneado.</strong> Revise los datos.<div class="chips">' + chips + '</div>' + aviso);
    if (!el.regreso.value) el.regreso.focus();
  }

  function aplicarEscaneo(r) {
    terminarEscaneo();
    if (!r || !r.ok) { mostrarError((r && r.error) || 'Error desconocido.'); return; }
    if (r.es_dpi) { aplicarDpi(r); return; }
    modoDoc('pasaporte');
    var v = r.verificacion || {}, cor = r.corregidos || [];
    function estadoDe(clave) {
      if (cor.indexOf(clave) !== -1) return ['revisar', 'Corregido: revise'];
      return v[clave] ? ['ok', 'Verificado'] : ['revisar', 'Revisar'];
    }
    campoSet('nombre', r.nombre_completo, 'scan', 'Escaneado');
    var e = estadoDe('numero'); campoSet('numero', r.numero, e[0], e[1]);
    valoresEscaneo = { nombre: el.nombre.value, numero: el.numero.value, nacionalidad: '' };
    campoSet('nacionalidad', r.nacionalidad_nombre || r.nacionalidad, 'scan', 'Escaneado');
    valoresEscaneo.nacionalidad = el.nacionalidad.value;
    e = estadoDe('vencimiento'); campoSet('vencimiento', r.vencimiento, e[0], e[1]);
    // La emisión es de otro pasaporte: se limpia y se busca de nuevo (segunda fase)
    el.emision.value = ''; ponerInsignia('emision', null);
    clearTimeout(temporizadorEmision);
    temporizadorEmision = setTimeout(function () { App.alEmision({ emision: null }); }, 15000);
    recalcular();

    var chips = chip('Listo en ' + r.segundos + ' s', 'ok') + chip(r.motor || 'OCR');
    chips += chip('Número ' + (v.numero ? '✓' : '⚠'), v.numero ? 'ok' : 'warn');
    chips += chip('Vencimiento ' + (v.vencimiento ? '✓' : '⚠'), v.vencimiento ? 'ok' : 'warn');
    if (r.nacimiento) chips += chip('Nacimiento ' + r.nacimiento + (v.nacimiento ? ' ✓' : ' ⚠'), v.nacimiento ? 'ok' : 'warn');
    var aviso = r.solo_visual ? '<div style="margin-top:6px;color:var(--acento-ambar)">No se pudo leer la franja MRZ (brillo o recorte): los datos salen del texto impreso. Revise cada dato.</div>' : r.confianza === 'baja' ? '<div style="margin-top:6px;color:var(--acento-ambar)">Lectura con baja confianza: revise cada dato antes de usarlo.</div>' : '';
    mostrarResultado('<strong>Pasaporte escaneado.</strong> Puede corregir cualquier dato si hace falta.<div class="chips">' + chips + '</div>' + aviso);
    if (emisionGuardada) { var g = emisionGuardada; emisionGuardada = null; emisionDetectada(g); }
    else if (!el.regreso.value) el.regreso.focus();
  }

  // Segundo plano: la zona visual del pasaporte confirma o corrige número, nombre y nacionalidad.
  // Solo se toca un campo si la persona no lo ha editado desde el escaneo.
  function aplicarVisual(d) {
    var notas = [];
    function sinTocar(id) { return el[id].value === (valoresEscaneo[id] || '') || !el[id].value; }
    if (d.numero && sinTocar('numero')) {
      campoSet('numero', d.numero, d.numero_verificado ? 'ok' : 'revisar', d.numero_verificado ? 'Verificado con la zona visual' : (d.numero_nota || 'Revisar'));
      notas.push('Número ' + (d.numero_verificado ? '✓' : '⚠') + ' (zona visual)');
    } else if (d.numero_verificado) { notas.push('Número confirmado con la zona visual'); }
    if (d.nombre_completo && sinTocar('nombre')) {
      campoSet('nombre', d.nombre_completo, 'scan', 'Nombre completo (zona visual)'); notas.push('Nombre completo (zona visual)');
    }
    if (d.nacionalidad_nombre && sinTocar('nacionalidad')) campoSet('nacionalidad', d.nacionalidad_nombre, 'scan', 'Escaneado');
    var r = $('#escaner-resultado');
    if (notas.length && !r.hidden && !r.classList.contains('error')) {
      r.insertAdjacentHTML('beforeend', '<div class="chips">' + notas.map(function (n) { return chip(n, 'ok'); }).join('') + '</div>');
    }
  }

  function emisionDetectada(d) {
    if (escaneando) { emisionGuardada = d; return; }   // llegó antes que el resultado principal
    clearTimeout(temporizadorEmision);
    caja('emision').classList.remove('cargando');
    if (d && (d.numero || d.nombre_completo || d.nacionalidad_nombre || d.numero_verificado)) aplicarVisual(d);
    if (d && d.emision) {
      el.emision.value = d.emision; ponerInsignia('emision', 'revisar', d.emision_nota || 'Detectada: verifique'); destello('emision'); recalcular();
    } else if (!el.emision.value) {
      var r = $('#escaner-resultado');
      if (!r.hidden && !r.classList.contains('error')) {
        r.insertAdjacentHTML('beforeend', '<div class="chips">' + chip('La emisión no viene en la zona MRZ: escríbala', 'warn') + '</div>');
      }
      if (!el.vencimiento.value || el.regreso.value) el.emision.focus();
    }
  }

  function enlazado() { return !!api(); }
  function sinEnlace() { avisar('El escáner solo funciona dentro de la aplicación de escritorio.', { error: true }); }

  function leerBase64(archivo) {
    return new Promise(function (res, rej) {
      var fr = new FileReader();
      fr.onload = function () { res(String(fr.result).split(',')[1] || ''); };
      fr.onerror = function () { rej(fr.error); };
      fr.readAsDataURL(archivo);
    });
  }

  function escanearBlob(archivo, nombre) {
    if (!enlazado()) return sinEnlace();
    if (escaneando) return;
    var tipo = archivo.type || '', nom = nombre || archivo.name || 'imagen.png';
    if (!/^image\//.test(tipo) && !/pdf/.test(tipo) && !/\.(pdf|png|jpe?g|bmp|webp|tiff?)$/i.test(nom)) {
      avisar('Formato no compatible. Use una imagen o un PDF.', { error: true }); return;
    }
    if (archivo.size > 30 * 1024 * 1024) { avisar('El archivo pesa más de 30 MB.', { error: true }); return; }
    empezarEscaneo();
    leerBase64(archivo).then(function (b64) { return api().escanear_base64(b64, nom); })
      .then(aplicarEscaneo).catch(function (e) { mostrarError(String(e)); });
  }

  function cargarNativo() {
    if (!enlazado()) return sinEnlace();
    if (escaneando) return;
    // El cuadro de archivos se abre antes de mostrar el esqueleto
    api().escanear_archivo().then(function (r) {
      if (r && r.cancelado) return;
      aplicarEscaneo(r);
    }).catch(function (e) { mostrarError(String(e)); });
  }

  function pegarDesdeBoton() {
    if (!navigator.clipboard || !navigator.clipboard.read) { avisar('Presione Ctrl+V para pegar la imagen.'); return; }
    navigator.clipboard.read().then(function (items) {
      for (var i = 0; i < items.length; i++) {
        var t = items[i].types.filter(function (x) { return /^image\//.test(x) || x === 'application/pdf'; })[0];
        if (t) { return items[i].getType(t).then(function (b) { escanearBlob(b, 'portapapeles.png'); }); }
      }
      avisar('No hay una imagen en el portapapeles. Copie una captura y vuelva a intentar.');
    }).catch(function () { avisar('Presione Ctrl+V para pegar la imagen.'); });
  }

  $('#btn-pegar').addEventListener('click', function (e) { e.stopPropagation(); pegarDesdeBoton(); });
  $('#btn-cargar').addEventListener('click', function (e) { e.stopPropagation(); cargarNativo(); });
  $('#zona-soltar').addEventListener('click', cargarNativo);
  $('#zona-soltar').addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); cargarNativo(); } });

  // Ctrl+V con una imagen (o PDF) en el portapapeles
  document.addEventListener('paste', function (e) {
    var cd = e.clipboardData; if (!cd) return;
    var archivo = null;
    for (var i = 0; i < cd.items.length; i++) {
      if (cd.items[i].kind === 'file') { archivo = cd.items[i].getAsFile(); if (archivo) break; }
    }
    if (archivo) { e.preventDefault(); escanearBlob(archivo, archivo.name || 'portapapeles.png'); }
  });

  // Arrastrar y soltar en toda la ventana
  var contadorArrastre = 0, velo = $('#soltar-velo');
  function tieneArchivos(e) { return e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], 'Files') !== -1; }
  window.addEventListener('dragenter', function (e) { if (!tieneArchivos(e)) return; e.preventDefault(); contadorArrastre++; velo.classList.add('activo'); });
  window.addEventListener('dragover', function (e) { if (tieneArchivos(e)) e.preventDefault(); });
  window.addEventListener('dragleave', function (e) { if (!tieneArchivos(e)) return; contadorArrastre = Math.max(0, contadorArrastre - 1); if (!contadorArrastre) velo.classList.remove('activo'); });
  window.addEventListener('drop', function (e) {
    if (!tieneArchivos(e)) return;
    e.preventDefault(); contadorArrastre = 0; velo.classList.remove('activo');
    var f = e.dataTransfer.files[0]; if (f) escanearBlob(f);
  });

  document.addEventListener('keydown', function (e) {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'o') { e.preventDefault(); cargarNativo(); }
    if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === 's') { e.preventDefault(); capturarApp(); }
  });

  /* ---------------- Borrar, copiar, tema, pantalla, reloj ---------------- */
  function instantanea() {
    var s = {};
    TEXTOS.concat(FECHAS).forEach(function (id) { var b = $('.insignia', caja(id)); s[id] = { v: el[id].value, b: b.hidden ? null : [b.className, b.textContent] }; });
    return s;
  }
  function restaurar(s) {
    TEXTOS.concat(FECHAS).forEach(function (id) {
      el[id].value = s[id].v; var b = $('.insignia', caja(id));
      if (s[id].b) { b.hidden = false; b.className = s[id].b[0]; b.textContent = s[id].b[1]; } else b.hidden = true;
    });
    recalcular();
  }
  $('#btn-borrar').addEventListener('click', function () {
    var s = instantanea();
    if (!TEXTOS.concat(FECHAS).some(function (id) { return s[id].v; })) { avisar('No hay nada que limpiar.'); return; }
    TEXTOS.concat(FECHAS).forEach(function (id) { el[id].value = ''; ponerInsignia(id, null); caja(id).classList.remove('cargando'); });
    clearTimeout(temporizadorEmision);
    $('#escaner-resultado').hidden = true;
    modoDoc('pasaporte');
    recalcular(); el.nombre.focus();
    avisar('Todo limpiado', { accion: 'Deshacer', alAccion: function () { restaurar(s); }, duracion: 6000 });
  });

  function resumen() {
    var r = F.evaluar(leer()), L = [];
    function linea(t, v) { if (v) L.push(t + ': ' + v); }
    linea('Cliente', el.nombre.value.trim()); linea(modoDocumento === 'dpi' ? 'DPI (CUI)' : 'Pasaporte', el.numero.value.trim()); linea('Nacionalidad', el.nacionalidad.value.trim());
    linea('Emisión', el.emision.value); linea('Vencimiento', el.vencimiento.value); linea('Regreso', el.regreso.value);
    if (r.diasVigentes != null) linea('Días vigentes (emisión a vencimiento)', String(r.diasVigentes));
    if (r.diasRef != null) linea('Días vigentes a la fecha del regreso', String(r.diasRef));
    linea('Estado', r.estado.titulo);
    return L.join('\n');
  }
  $('#btn-copiar').addEventListener('click', function () {
    var t = resumen();
    if (!t) { avisar('No hay datos para copiar.'); return; }
    function listo() { avisar('Resultado copiado'); }
    function respaldo() {
      var a = document.createElement('textarea'); a.value = t; document.body.appendChild(a); a.select();
      try { document.execCommand('copy'); listo(); } catch (e) { avisar('No se pudo copiar.', { error: true }); }
      a.remove();
    }
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(t).then(listo, respaldo); else respaldo();
  });

  function aplicarTema(t, guardar) {
    document.documentElement.dataset.tema = t;
    if (guardar === false) return;
    if (api() && api().guardar_ajuste) api().guardar_ajuste('tema', t);
    try { localStorage.setItem('dt-tema', t); } catch (e) { /* sin almacenamiento */ }
  }
  $('#btn-tema').addEventListener('click', function () { aplicarTema(document.documentElement.dataset.tema === 'oscuro' ? 'claro' : 'oscuro'); });
  try { var guardado = localStorage.getItem('dt-tema'); if (guardado) aplicarTema(guardado); } catch (e) { /* nada */ }


  /* ---------------- Captura completa ----------------
     Se fotografía una copia de TODA la app (cabecera + contenido) sin recortes: incluye lo que queda fuera de
     la ventana por el scroll y muestra completos los textos largos de los campos. Se guarda y se copia. */
  function obtenerCSS() {
    var enlace = $('link[rel="stylesheet"]');
    return fetch(enlace.href).then(function (r) { if (!r.ok) throw new Error('css'); return r.text(); })
      .catch(function () {
        if (api() && api().leer_recurso) return api().leer_recurso('estilo.css');
        throw new Error('No se pudieron leer los estilos de la app.');
      });
  }

  function cssParaCaptura(css) {
    return css
      .replace(/html,\s*body\s*\{[^}]*\}/, '')
      .replace(/\bbody\s*\{/g, '.sin-uso {')
      .replace(/:root/g, '.cap-raiz')
      .replace(/\[data-tema="oscuro"\]/g, '.cap-raiz[data-tema="oscuro"]')
      .replace(/&/g, '&amp;').replace(/</g, '&lt;');
  }

  function prepararClon(ancho) {
    var raiz = document.createElement('div');
    raiz.className = 'cap-raiz';
    raiz.setAttribute('data-tema', document.documentElement.dataset.tema);
    raiz.style.width = ancho + 'px';
    raiz.appendChild($('.cabecera').cloneNode(true));
    raiz.appendChild($('#contenido').cloneNode(true));
    var originales = $$('#contenido input');
    $$('input', raiz).forEach(function (inp, i) {
      var d = document.createElement('div'), v = originales[i] ? originales[i].value : '';
      d.className = 'cap-valor' + (inp.classList.contains('fecha') ? ' fecha' : '');
      if (v) d.textContent = v; else { d.textContent = inp.getAttribute('placeholder') || ' '; d.classList.add('vacio'); }
      inp.parentNode.replaceChild(d, inp);
    });
    $$('.cargando', raiz).forEach(function (n) { n.classList.remove('cargando'); });
    $$('[id]', raiz).forEach(function (n) { n.removeAttribute('id'); });
    return raiz;
  }

  function dibujar(svg) {
    return new Promise(function (ok, fallo) {
      var img = new Image();
      img.onload = function () { ok(img); };
      img.onerror = function () { fallo(new Error('No se pudo dibujar la captura.')); };
      img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
    });
  }

  function generarCaptura() {
    var ancho = document.documentElement.clientWidth;
    return obtenerCSS().then(function (css) {
      var raiz = prepararClon(ancho);
      raiz.style.cssText += ';position:fixed;left:-100000px;top:0;visibility:hidden;pointer-events:none';
      document.body.appendChild(raiz);
      var alto = Math.ceil(raiz.getBoundingClientRect().height);
      raiz.style.cssText = 'width:' + ancho + 'px';
      var xml = new XMLSerializer().serializeToString(raiz);
      raiz.remove();
      var svg = '<svg xmlns="http://www.w3.org/2000/svg" width="' + ancho + '" height="' + alto + '"><foreignObject x="0" y="0" width="100%" height="100%">' +
        '<style xmlns="http://www.w3.org/1999/xhtml">' + cssParaCaptura(css) + '</style>' + xml + '</foreignObject></svg>';
      return dibujar(svg).then(function (img) {
        var esc = Math.min(2, 16000 / alto, 16000 / ancho);
        var lienzo = document.createElement('canvas');
        lienzo.width = Math.round(ancho * esc); lienzo.height = Math.round(alto * esc);
        lienzo.getContext('2d').drawImage(img, 0, 0, lienzo.width, lienzo.height);
        return new Promise(function (ok, fallo) {
          lienzo.toBlob(function (b) { b ? ok({ blob: b, ancho: lienzo.width, alto: lienzo.height }) : fallo(new Error('No se pudo crear la imagen.')); }, 'image/png');
        });
      });
    });
  }

  function nombreCaptura() {
    var d = new Date(), f = d.getFullYear() + '-' + F.pad(d.getMonth() + 1) + '-' + F.pad(d.getDate()) + '_' + F.pad(d.getHours()) + F.pad(d.getMinutes()) + F.pad(d.getSeconds());
    var n = el.nombre.value.trim().replace(/[^A-Za-z0-9ÁÉÍÓÚÑáéíóúñ]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 30);
    return 'Pasaporte' + (n ? '_' + n : '') + '_' + f + '.png';
  }

  var capturando = false;
  function capturarApp() {
    if (capturando) return;
    capturando = true;
    var boton = $('#btn-captura'); boton.classList.add('ocupado');
    Cal.cerrar();
    var nombre = nombreCaptura(), resultado;
    generarCaptura().then(function (r) {
      resultado = r;
      // Copiar al portapapeles (si el sistema lo permite)
      var copiada = false;
      var copiar = (navigator.clipboard && window.ClipboardItem)
        ? navigator.clipboard.write([new ClipboardItem({ 'image/png': r.blob })]).then(function () { copiada = true; }, function () { })
        : Promise.resolve();
      return copiar.then(function () {
        if (api() && api().guardar_captura) {
          return leerBase64(r.blob).then(function (b64) { return api().guardar_captura(b64, nombre); }).then(function (g) {
            if (!g || !g.ok) throw new Error((g && g.error) || 'No se pudo guardar la captura.');
            avisar('Captura guardada' + (copiada ? ' y copiada' : ''), { accion: 'Abrir carpeta', alAccion: function () { api().abrir_carpeta(g.ruta); }, duracion: 7000 });
          });
        }
        var url = URL.createObjectURL(r.blob), a = document.createElement('a');
        a.href = url; a.download = nombre; document.body.appendChild(a); a.click(); a.remove();
        setTimeout(function () { URL.revokeObjectURL(url); }, 4000);
        avisar('Captura descargada' + (copiada ? ' y copiada' : ''));
      });
    }).catch(function (e) {
      avisar('No se pudo hacer la captura: ' + (e && e.message ? e.message : e), { error: true, duracion: 6000 });
    }).then(function () { capturando = false; boton.classList.remove('ocupado'); });
  }
  $('#btn-captura').addEventListener('click', capturarApp);

  var ultimoDia = '';
  function reloj() {
    var d = new Date(), hoy = F.aTexto(F.hoyLocal(d));
    $('#fecha-actual').textContent = hoy;
    $('#hora-actual').textContent = F.pad(d.getHours()) + ':' + F.pad(d.getMinutes());
    if (hoy !== ultimoDia) { if (ultimoDia) recalcular(); ultimoDia = hoy; }
  }
  reloj(); setInterval(reloj, 1000);

  /* ---------------- Actualizaciones ---------------- */
  var infoApp = { version: '', puede_actualizar: false, actualizado: false };

  function dialogo(titulo, texto, botones, cuerpoExtra) {
    return new Promise(function (resolver) {
      var velo = document.createElement('div'); velo.className = 'velo';
      var d = document.createElement('div'); d.className = 'dialogo'; d.setAttribute('role', 'dialog');
      var h3 = document.createElement('h3'); h3.textContent = titulo; d.appendChild(h3);
      if (texto) { var p = document.createElement('p'); p.textContent = texto; d.appendChild(p); }
      if (cuerpoExtra) d.appendChild(cuerpoExtra);
      function cerrar(v) { velo.classList.add('sale'); setTimeout(function () { velo.remove(); }, 160); resolver(v); }
      velo.cerrar = cerrar;
      if (botones.length) {
        var fila = document.createElement('div'); fila.className = 'botones';
        botones.forEach(function (b) {
          var el = document.createElement('button'); el.type = 'button';
          el.className = 'btn' + (b.principal ? ' primario' : ''); el.textContent = b.texto;
          el.onclick = function () { cerrar(b.valor); };
          fila.appendChild(el);
        });
        d.appendChild(fila);
      }
      velo.appendChild(d); $('#modales').appendChild(velo);
    });
  }

  function buscarActualizacion(silencio) {
    if (!api() || !api().buscar_actualizacion) return Promise.resolve();
    var boton = $('#btn-act');
    if (!silencio) boton.classList.add('buscando');
    return api().buscar_actualizacion(!silencio).then(function (r) {
      boton.classList.remove('buscando');
      r = r || {};
      if (r.error && !silencio) { avisar(r.error, { error: true, duracion: 5000 }); return; }
      if (!r.hay) { if (!silencio) avisar('Ya tienes la última versión (v' + infoApp.version + ').'); return; }
      $('#punto-act').hidden = false;
      var texto = 'Hay una versión nueva (' + r.version + ').\nTu versión es la ' + r.actual + '.';
      if (!infoApp.puede_actualizar) {
        return dialogo('Actualización disponible', texto + '\n\nDescarga el instalador desde GitHub: la actualización automática solo funciona en la versión instalada.', [{ texto: 'Entendido', principal: true, valor: true }]);
      }
      return dialogo('Actualización disponible', texto + '\n\n¿Quieres actualizar ahora?', [{ texto: 'Más tarde', valor: false }, { texto: 'Actualizar', principal: true, valor: true }])
        .then(function (si) { if (si) descargarActualizacion(r); });
    }).catch(function () { boton.classList.remove('buscando'); });
  }

  function descargarActualizacion(info) {
    var relleno = document.createElement('div'); relleno.className = 'relleno';
    var barra = document.createElement('div'); barra.className = 'progreso'; barra.appendChild(relleno);
    var pct = document.createElement('div'); pct.className = 'porcentaje'; pct.textContent = '0 %';
    var cuerpo = document.createElement('div'); cuerpo.appendChild(barra); cuerpo.appendChild(pct);
    dialogo('Descargando la versión ' + info.version + '…', '', [], cuerpo);
    function velo() { var v = document.querySelectorAll('#modales .velo'); return v[v.length - 1]; }
    function fallo(msg) { var v = velo(); if (v) v.cerrar(); dialogo('Actualización', msg || 'No se pudo instalar la actualización.', [{ texto: 'Cerrar', principal: true, valor: true }]); }
    function seguir(e) {
      if (!e || e.estado === 'error') { fallo(e && e.mensaje); return; }
      var avance = Math.round((e.progreso || 0) * 100);
      relleno.style.width = avance + '%'; pct.textContent = avance + ' %';
      if (e.estado === 'listo') {
        pct.textContent = 'Instalando…';
        api().instalar_actualizacion().then(function (r) { if (!r || !r.ok) fallo(r && r.mensaje); }).catch(function () { fallo(); });
        return;
      }
      setTimeout(function () { api().estado_descarga().then(seguir).catch(function () { fallo(); }); }, 300);
    }
    api().descargar_actualizacion().then(seguir).catch(function () { fallo(); });
  }

  function iniciarActualizaciones() {
    if (!api() || !api().info_app) return;
    api().info_app().then(function (i) {
      infoApp = i || infoApp;
      if (infoApp.actualizado) avisar('Pasaportes se actualizó a la versión ' + infoApp.version + '.', { duracion: 5000 });
      if (infoApp.puede_actualizar) setTimeout(function () { buscarActualizacion(true); }, 2500);
    });
  }
  $('#btn-act').addEventListener('click', function () { buscarActualizacion(false); });

  /* ---------------- Arranque ---------------- */
  function revisarMotor() {
    if (!api() || !api().estado_escaner) return;
    api().estado_escaner().then(function (s) {
      if (!s.disponible) mostrarResultado('<strong>Escáner no disponible.</strong> ' + escapar(s.detalle), true);
    });
  }
  window.addEventListener('pywebviewready', function () {
    revisarMotor();
    iniciarActualizaciones();
    if (api().obtener_ajustes) api().obtener_ajustes().then(function (a) { if (a && a.tema) aplicarTema(a.tema, false); });
  });

  if (window.LOGO_DT) $('#logo').src = window.LOGO_DT;
  recalcular();
  window.App = { recalcular: recalcular, aplicarEscaneo: aplicarEscaneo, alEmision: emisionDetectada, empezar: empezarEscaneo };
  window.addEventListener('load', function () {
    setTimeout(function () {
      var e = $('#esqueleto-inicio'); e.classList.add('fuera'); setTimeout(function () { e.remove(); }, 300);
    }, 350);
  });
})();
