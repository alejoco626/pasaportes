const F = require('../web/fechas.js');
let ok = 0, mal = 0;
const eq = (a, b, m) => { if (JSON.stringify(a) === JSON.stringify(b)) ok++; else { mal++; console.log('FALLO', m, '\n   obtuvo:', JSON.stringify(a), '\n   esperaba:', JSON.stringify(b)); } };
const hoy = F.hacerFecha(2026, 12, 2);
const ev = (e, v, g) => F.evaluar({ emision: e, vencimiento: v, regreso: g || '' }, hoy);

// validarTexto
eq(F.validarTexto('').estado, 'vacio', 'vacío');
eq(F.validarTexto('15/0').estado, 'parcial', 'parcial');
eq(F.validarTexto('31/02/2026').mensaje, 'Febrero de 2026 solo tiene 28 días', 'feb 31');
eq(F.validarTexto('29/02/2028').estado, 'ok', 'bisiesto ok');
eq(F.validarTexto('29/02/2026').estado, 'error', 'no bisiesto');
eq(F.validarTexto('29/02/2100').estado, 'error', '2100 no es bisiesto');
eq(F.validarTexto('15/13/2026').mensaje, 'El mes debe estar entre 01 y 12', 'mes 13');
eq(F.validarTexto('00/05/2026').mensaje, 'El día no puede ser 00', 'día 0');
eq(F.validarTexto('15/05/1850').mensaje, 'El año debe estar entre 1900 y 2100', 'año');
eq(F.validarTexto('15-05-2026').estado, 'error', 'formato');
// formateo y normalización
eq(F.formatearMientras('15032026'), '15/03/2026', 'formato digitos');
eq(F.formatearMientras('1503'), '15/03', 'parcial');
eq(F.formatearMientras('15/03/2026999'), '15/03/2026', 'recorta');
eq(F.normalizar('2026-03-15', 'regreso', hoy), '15/03/2026', 'ISO');
eq(F.normalizar('3/5/26', 'regreso', hoy), '03/05/2026', 'corto');
eq(F.normalizar('15 mar 2026', 'regreso', hoy), '15/03/2026', 'mes texto');
eq(F.normalizar('15-ENE-2030', 'vencimiento', hoy), '15/01/2030', 'ENE');
eq(F.normalizar('15/04/98', 'emision', hoy), '15/04/1998', 'emisión 98 -> 1998');
eq(F.normalizar('15/04/24', 'emision', hoy), '15/04/2024', 'emisión 24');
eq(F.normalizar('15042030', 'vencimiento', hoy), '15/04/2030', '8 dígitos');
eq(F.normalizar('hola', 'regreso', hoy), null, 'basura');
// desglose
eq(F.desglose(F.hacerFecha(2025, 1, 31), F.hacerFecha(2025, 3, 1)), { anios: 0, meses: 1, dias: 1 }, 'desglose 31 ene -> 1 mar');
eq(F.desglose(F.hacerFecha(2020, 4, 16), F.hacerFecha(2030, 4, 15)), { anios: 9, meses: 11, dias: 30 }, 'desglose 10 años');
eq(F.textoDesglose({ anios: 1, meses: 0, dias: 1 }), '1 año y 1 día', 'texto');
// estados (la regla se mide SIEMPRE contra la fecha de regreso)
let r = ev('16/04/2025', '15/04/2030', '01/01/2027');
eq(r.estado.codigo, 'vigente', 'vigente'); eq(r.diasRef, 1200, 'días al regreso');
r = ev('16/04/2025', '15/04/2030', '15/10/2029'); eq(r.diasRef, 182, '182'); eq(r.estado.codigo, 'renovacion', 'renovación');
// frontera 185 / 186
const reg = (n) => F.aTexto(F.sumarDias(F.hacerFecha(2030, 4, 15), -n));
r = ev('16/04/2025', '15/04/2030', reg(185)); eq([r.diasRef, r.estado.codigo], [185, 'renovacion'], '185 renueva');
r = ev('16/04/2025', '15/04/2030', reg(186)); eq([r.diasRef, r.estado.codigo], [186, 'vigente'], '186 vigente');
eq(F.aTexto(r.limiteRegreso), '15/04/2030', 'límite = vencimiento mínimo (regreso + 186 días)');
r = ev('16/04/2025', '15/04/2030', '16/04/2030'); eq([r.estado.codigo, r.diasRef], ['vencido_regreso', 0], 'regresa un día después del vencimiento');
r = ev('16/04/2025', '15/04/2030', '15/04/2030'); eq([r.diasRef, r.estado.codigo], [0, 'renovacion'], 'regresa el día del vencimiento');
r = ev('16/04/2030', '15/04/2025', '01/01/2026'); eq(r.estado.titulo, 'EL VENCIMIENTO ES ANTERIOR A LA EMISIÓN', 'venc<emisión');
r = ev('16/04/2025', '16/04/2025', ''); eq(r.estado.codigo, 'inconsistente', 'venc = emisión');
r = ev('16/04/2025', '15/04/2030', '01/01/2025'); eq(r.estado.titulo, 'EL REGRESO ES ANTERIOR A LA EMISIÓN', 'regreso<emisión');
r = ev('31/02/2025', '15/04/2030', ''); eq(r.estado.titulo, 'VERIFIQUE LA FECHA DE EMISIÓN', 'emisión inválida'); eq(r.diasVigentesTexto, 'FECHA INVÁLIDA', 'texto inválido');
r = ev('16/04/2025', '15/04/2030', '31/04/2027'); eq(r.estado.titulo, 'VERIFIQUE LA FECHA DE REGRESO', 'regreso inválido');
r = ev('16/04/2025', '15/04/2030', '31/04/2027'); eq(r.diasVigentes, 1825, 'vigencia total aun con regreso inválido');
r = ev('16/04/2025', '15/04/2030', '31/04/2027'); eq(r.diasRefTexto, 'FECHA INVÁLIDA', 'texto inválido en días al regreso');
// sin regreso
r = ev('16/04/2025', '15/04/2030', ''); eq(r.estado.codigo, 'falta_regreso', 'falta regreso'); eq(r.estado.titulo, 'INGRESE LA FECHA DE REGRESO', 'título falta regreso');
eq([r.diasVigentes, r.diasRef], [1825, null], '5 años en días; sin regreso no hay días al regreso'); eq(r.vigenciaHoy > 0, true, 'vigencia hoy');
r = ev('', '15/04/2030', ''); eq(r.estado.codigo, 'falta_regreso', 'solo vencimiento: pide el regreso');
r = ev('16/04/2025', '15/04/2026', ''); eq(r.avisos.some(a => /ya está vencido/.test(a.texto)), true, 'vencido hoy aviso');
r = ev('16/04/2025', '15/12/2026', ''); eq(r.avisos.some(a => /Le quedan 13 días/.test(a.texto)), true, 'pocos días (sin regreso)');
r = ev('16/04/2025', '15/12/2026', '01/01/2027'); eq(r.avisos.some(a => /Le quedan 13 días/.test(a.texto)), false, 'con regreso ya no se usa ese aviso');
r = ev('16/04/2025', '15/04/2030', '01/01/2026'); eq(r.avisos.some(a => /regreso ya pasó/.test(a.texto)), true, 'regreso en el pasado');
r = ev('16/04/2025', '15/04/2030', '02/12/2026'); eq(r.avisos.some(a => /El regreso es hoy/.test(a.texto)), true, 'regreso hoy');
r = ev('16/04/2027', '15/04/2032', '01/01/2028'); eq(r.avisos.some(a => /posterior a hoy/.test(a.texto)), true, 'emisión futura');
r = ev('16/04/2025', '15/04/2026', ''); eq(r.avisos.some(a => /poco común/.test(a.texto)), false, '1 año exacto no avisa');
r = ev('16/04/2025', '10/12/2025', ''); eq(r.avisos.some(a => /poco común/.test(a.texto)), true, 'vigencia corta');
r = ev('16/04/2015', '15/04/2035', ''); eq(r.avisos.some(a => /supera los 10 años/.test(a.texto)), true, 'vigencia larga');
r = ev('16/04/2020', '15/04/2030', ''); eq(r.avisos.some(a => /supera los 10 años/.test(a.texto)), false, '10 años OK');
r = ev('', '', ''); eq(r.estado.codigo, 'neutro', 'todo vacío');
r = ev('', '15/04/2030', '01/01/2027'); eq(r.estado.codigo, 'vigente', 'sin emisión igual se evalúa el regreso');
// el pasaporte con muchos días al inicio del viaje pero pocos al regreso debe renovarse
r = ev('16/04/2025', '15/04/2030', '15/10/2029'); eq([r.diasRef, r.estado.codigo], [182, 'renovacion'], 'regreso con 182 días: renueva');
r = ev('16/04/2025', '15/04/2030', '01/04/2030'); eq(r.estado.codigo, 'renovacion', 'regreso 14 días antes del vencimiento: renueva');
r = ev('16/04/2025', '15/04/2030', '20/04/2030'); eq(r.estado.codigo, 'vencido_regreso', 'vence antes del regreso');
eq('viaje' in r.campos, false, 'ya no existe el campo viaje');
console.log(`\nResultado: ${ok} correctas, ${mal} con fallo`); process.exit(mal ? 1 : 0);
