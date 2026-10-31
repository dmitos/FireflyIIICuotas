"use strict";

const R = {
  tarjeta: $("#r-tarjeta"), vencimiento: $("#r-vencimiento"), total: $("#r-total"), minimo: $("#r-minimo"),
  moneda: $("#r-moneda"), comparacion: $("#r-comparacion"), msg: $("#msg-resumen"),
};
let tarjetas = [], origenes = [], resumenes = [], deudas = [], seq = 0, resumenPago = null, pagoId = null;

const tarjetaActual = () => tarjetas.find((t) => t.id === R.tarjeta.value);
const fechaLegible = (iso) => iso.split("-").reverse().join("/");

function diaDelMes(dia) {
  const d = new Date(), ultimo = new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(Math.min(dia, ultimo)).padStart(2, "0")}`;
}

function alElegirTarjeta() {
  const t = tarjetaActual();
  if (!t) return;
  R.moneda.textContent = t.moneda;
  comparar();
}

// Las cuotas que la app calculó para el mes del vencimiento salen de la proyección, que ya las suma por tarjeta.
async function comparar() {
  const t = tarjetaActual(), venc = R.vencimiento.value;
  R.comparacion.hidden = true;
  if (!t || !venc) return;
  const mes = venc.slice(0, 7), mio = ++seq;
  let cuotas;
  try {
    const p = await api(`/api/proyeccion?meses=1&desde=${mes}-01`);
    cuotas = p.montos[mes]?.[t.id] || "0";
  } catch {
    return; // la comparación es informativa: sin ella se puede guardar igual
  }
  if (mio !== seq) return;
  const dec = t.decimales, factor = 10 ** dec;
  const aTexto = (u) => formatoMonto((u / factor).toFixed(dec));
  const enCuotas = Math.round(Number(cuotas) * factor);
  let texto = `Cuotas calculadas por la app para ${nombreMes(mes)}: ${t.moneda} ${aTexto(enCuotas)}.`;
  if (R.total.value && Number(R.total.value) > 0) {
    const dif = Math.round(Number(R.total.value) * factor) - enCuotas;
    texto += dif === 0 ? " Coincide con el total." : ` Diferencia con el total: ${dif > 0 ? "+" : "−"}${t.moneda} ${aTexto(Math.abs(dif))}.`;
  }
  R.comparacion.textContent = texto;
  R.comparacion.hidden = false;
}

function celda(texto, clase) {
  const td = document.createElement("td");
  td.textContent = texto;
  if (clase) td.className = clase;
  return td;
}

function estadoDe(r) {
  const saldo = Number(r.saldo), pagado = Number(r.pagado);
  if (saldo <= 0) return ["Pagado", "ok"];
  if (pagado > 0) return Number(r.minimo) > 0 && pagado >= Number(r.minimo) ? ["Mínimo pagado", "warn"] : ["Parcial", "warn"];
  return ["Pendiente", ""];
}

function boton(texto, alClick, clase = "link") {
  const b = Object.assign(document.createElement("button"), { type: "button", textContent: texto, className: clase });
  b.addEventListener("click", alClick);
  return b;
}

const ICONOS = {
  editar: "M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z",
  borrar: "M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6M10 11v6M14 11v6",
};

function botonIcono(titulo, trazo, alClick, clase = "") {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(NS, "path");
  path.setAttribute("d", trazo);
  svg.append(path);
  const b = Object.assign(document.createElement("button"), { type: "button", className: `icono ${clase}`.trim(), title: titulo });
  b.setAttribute("aria-label", titulo);
  b.append(svg);
  b.addEventListener("click", alClick);
  return b;
}

const claveDe = (r) => `${r.cuenta_id}|${r.mes}`;
const abiertos = new Set(); // resúmenes con el detalle de pagos desplegado

// «Últimos N meses» cuenta desde el mes actual hacia atrás (los resúmenes futuros siempre se ven).
function mesDesde(n) {
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() - (n - 1));
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function filtrados() {
  const tarjeta = $("#f-tarjeta").value, soloSaldo = $("#f-saldo").checked, periodo = $("#f-periodo").value;
  const enPeriodo = (r) => periodo === "todos" || (/^\d{4}-\d{2}$/.test(periodo) ? r.mes === periodo : r.mes >= mesDesde(Number(periodo)));
  return resumenes.filter((r) => enPeriodo(r) && (!tarjeta || r.cuenta_id === tarjeta) && (!soloSaldo || Number(r.saldo) > 0));
}

function llenarFiltro() {
  const sel = $("#f-tarjeta"), actual = sel.value;
  const unicas = [...new Map(resumenes.map((r) => [r.cuenta_id, `${r.cuenta_nombre} (${r.moneda})`])).entries()];
  sel.replaceChildren(Object.assign(document.createElement("option"), { value: "", textContent: "Todas" }),
    ...unicas.map(([id, nombre]) => Object.assign(document.createElement("option"), { value: id, textContent: nombre })));
  sel.value = unicas.some(([id]) => id === actual) ? actual : "";
  $("#filtros-resumenes").hidden = !resumenes.length;

  const periodo = $("#f-periodo"), elegido = periodo.value;
  const meses = [...new Set(resumenes.map((r) => r.mes))].sort().reverse();
  $("#f-meses").replaceChildren(...meses.map((m) => Object.assign(document.createElement("option"), { value: m, textContent: nombreMes(m) })));
  periodo.value = [...periodo.options].some((o) => o.value === elegido) ? elegido : "6";
}

// El detalle de los pagos va desplegable: así la tabla principal queda pareja y se ve una fila por resumen.
function detallePagos(r) {
  const tr = document.createElement("tr");
  tr.className = "pagos-detalle";
  const td = document.createElement("td");
  td.colSpan = 10;
  const lista = document.createElement("ul");
  for (const p of r.pagos) {
    const li = document.createElement("li");
    const texto = `${fechaLegible(p.fecha)} · ${r.moneda} ${formatoMonto(p.monto)} desde ${p.origen_nombre}` +
      (p.monto_origen ? ` (se debitaron ${formatoMonto(p.monto_origen)})` : "") + (p.importado ? " · ya estaba en Firefly III" : "");
    li.append(el("span", texto), boton(p.importado ? "Quitar de la app" : "Anular", () => anularPago(p)));
    lista.append(li);
  }
  td.append(lista);
  tr.append(td);
  return tr;
}

function el(tag, texto) {
  const e = document.createElement(tag);
  e.textContent = texto;
  return e;
}

function pintar(lista) {
  if (lista) { resumenes = lista; llenarFiltro(); }
  const visibles = filtrados();
  const tabla = $("#tabla-resumenes");
  tabla.hidden = !visibles.length;
  $("#vacio-resumenes").hidden = visibles.length > 0;
  const cuenta = $("#cuenta-resumenes");
  cuenta.hidden = !resumenes.length;
  cuenta.textContent = `Mostrando ${visibles.length} de ${resumenes.length} resúmenes.`;
  $("#vacio-resumenes").textContent = resumenes.length ? "Ningún resumen coincide con el filtro." : "Todavía no cargaste ningún resumen.";
  const cab = document.createElement("tr");
  ["Vencimiento", "Tarjeta", "Total", "Mínimo", "Arrastre", "Cuotas", "Pagado", "Saldo", "Estado", ""].forEach((t, i) => {
    const th = document.createElement("th");
    th.textContent = t;
    if (i === 4) th.title = "Lo que quedó sin pagar del resumen anterior (el total del banco ya lo incluye)";
    if (i >= 2 && i <= 7) th.className = "num";
    cab.append(th);
  });
  const thead = document.createElement("thead");
  thead.append(cab);
  const cuerpo = document.createElement("tbody");
  let mesPrevio = null;
  for (const r of visibles) {
    const tr = document.createElement("tr");
    if (mesPrevio !== null && r.mes !== mesPrevio) tr.className = "nuevo-mes"; // separa un vencimiento del anterior
    mesPrevio = r.mes;
    const acciones = Object.assign(document.createElement("td"), { className: "celda-acciones" });
    acciones.append(boton("Pagar", () => abrirPago(r), "btn-pagar"),
      botonIcono("Editar", ICONOS.editar, () => editarResumen(r)),
      botonIcono("Borrar", ICONOS.borrar, () => borrarResumen(r), "peligro"));
    const [estado, claseEstado] = estadoDe(r);
    const pill = Object.assign(document.createElement("span"), { className: `pill ${claseEstado}`, textContent: estado });
    const celdaEstado = document.createElement("td");
    celdaEstado.append(pill);
    const dif = Number(r.diferencia);
    const cuotas = celda(formatoMonto(r.cuotas), "num");
    if (dif !== 0) cuotas.title = `Diferencia con el total: ${dif > 0 ? "+" : "−"}${formatoMonto(Math.abs(dif).toFixed((r.diferencia.split(".")[1] || "").length))}`;

    const pagado = document.createElement("td");
    pagado.className = "num";
    if (r.pagos.length) {
      const abierto = abiertos.has(claveDe(r));
      const b = boton(`${formatoMonto(r.pagado)} ${abierto ? "▾" : "▸"}`, () => {
        abiertos.has(claveDe(r)) ? abiertos.delete(claveDe(r)) : abiertos.add(claveDe(r));
        pintar();
      }, "desplegar");
      b.title = `${r.pagos.length} pago${r.pagos.length === 1 ? "" : "s"}: ${abierto ? "ocultar" : "ver"} detalle`;
      b.setAttribute("aria-expanded", String(abierto));
      pagado.append(b);
    } else {
      pagado.textContent = "--";
    }
    const arrastre = celda(!r.arrastre || Number(r.arrastre) === 0 ? "--" : formatoMonto(r.arrastre), "num");
    if (r.arrastre === null) arrastre.title = "No hay resumen cargado del mes anterior";
    tr.append(
      celda(fechaLegible(r.vencimiento)),
      celda(`${r.cuenta_nombre} (${r.moneda})`),
      celda(formatoMonto(r.total), "num"),
      celda(r.minimo === null ? "--" : formatoMonto(r.minimo), "num"),
      arrastre, cuotas, pagado,
      celda(formatoMonto(r.saldo), "num"),
      celdaEstado, acciones,
    );
    cuerpo.append(tr);
    if (r.pagos.length && abiertos.has(claveDe(r))) cuerpo.append(detallePagos(r));
  }
  tabla.replaceChildren(thead, cuerpo);
}

// Una ficha por tarjeta con lo que se debe hoy: el saldo de su último resumen cargado.
function pintarDeuda() {
  $("#panel-deuda").hidden = !deudas.length;
  $("#deuda-tarjetas").replaceChildren(...deudas.map((t) => {
    const monto = Number(t.deuda);
    const ficha = document.createElement("div");
    ficha.className = "ficha-deuda";
    const cifra = el("div", monto > 0 ? `${t.moneda} ${formatoMonto(t.deuda)}` : monto < 0 ? `A favor ${t.moneda} ${formatoMonto(String(-monto))}` : "Al día");
    cifra.className = `cifra ${monto > 0 ? "warn-text" : "ok-text"}`;
    const detalle = document.createElement("ul");
    detalle.append(
      el("li", `Al resumen que vence el ${fechaLegible(t.vencimiento)}`),
      el("li", `Cuotas por vencer: ${Number(t.por_vencer) ? `${t.moneda} ${formatoMonto(t.por_vencer)}` : "--"}`),
      el("li", `Datos desde ${nombreMes(t.desde)}`),
    );
    ficha.append(el("strong", `${t.nombre} (${t.moneda})`), cifra, detalle);
    return ficha;
  }));
}

async function cargarLista() {
  try {
    const r = await api("/api/resumenes");
    deudas = r.tarjetas;
    pintar(r.resumenes);
    pintarDeuda();
    const primero = resumenes.map((r) => r.vencimiento).sort()[0];
    if (primero && !$("#i-desde").value) {
      const d = new Date(`${primero}T00:00:00`);
      d.setMonth(d.getMonth() - 1);
      $("#i-desde").value = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-01`;
    }
  } catch (e) {
    mostrar(R.msg, e.message, "error");
  }
}

function editarResumen(r) {
  if (tarjetas.some((t) => t.id === r.cuenta_id)) R.tarjeta.value = r.cuenta_id;
  R.vencimiento.value = r.vencimiento;
  R.total.value = r.total;
  R.minimo.value = r.minimo ?? "";
  $("#r-cancelar").hidden = false;
  alElegirTarjeta();
  window.scrollTo({ top: 0, behavior: "smooth" });
  R.total.focus();
}

function limpiar() {
  R.total.value = "";
  R.minimo.value = "";
  R.vencimiento.value = diaDelMes(tarjetaActual()?.pago || 10);
  $("#r-cancelar").hidden = true;
  comparar();
}

async function guardar(ev) {
  ev.preventDefault();
  mostrar(R.msg, "", "");
  const t = tarjetaActual();
  if (!t) return;
  try {
    await api("/api/resumenes", { method: "PUT", body: {
      cuenta_id: t.id, vencimiento: R.vencimiento.value, total: R.total.value.trim(),
      minimo: R.minimo.value.trim() || null } });
  } catch (e) {
    mostrar(R.msg, e.message, "error");
    return;
  }
  mostrar(R.msg, `✓ Resumen de ${t.nombre} de ${nombreMes(R.vencimiento.value.slice(0, 7))} guardado.`, "ok");
  limpiar();
  cargarLista();
}

async function borrarResumen(r) {
  if (!confirm(`¿Borrar el resumen de ${r.cuenta_nombre} que vence el ${fechaLegible(r.vencimiento)}?`)) return;
  try {
    await api(`/api/resumenes/${encodeURIComponent(r.cuenta_id)}/${r.mes}`, { method: "DELETE" });
  } catch (e) {
    mostrar(R.msg, e.message, "error");
    return;
  }
  cargarLista();
}

// ── pagar un resumen ──────────────────────────────────────────────
const P = {
  dlg: $("#dlg-pago"), monto: $("#p-monto"), fecha: $("#p-fecha"), origen: $("#p-origen"),
  montoOrigen: $("#p-monto-origen"), msg: $("#msg-pago"),
};
const decimalesDe = (t) => t?.decimales ?? 2;

function origenActual() {
  return origenes.find((o) => o.id === P.origen.value);
}

function actualizarOrigen() {
  const t = tarjetas.find((x) => x.id === resumenPago.cuenta_id), o = origenActual();
  const otraMoneda = !!o && !!t && o.moneda !== t.moneda;
  $("#p-fila-origen").hidden = !otraMoneda;
  P.montoOrigen.required = otraMoneda;
  if (otraMoneda) $("#p-texto-origen").textContent = `Cuánto se debitó de ${o.nombre} (${o.moneda}) por este pago`;
}

function abrirPago(r) {
  const t = tarjetas.find((x) => x.id === r.cuenta_id);
  if (!t) { mostrar(R.msg, "Esa tarjeta ya no está en Firefly III.", "error"); return; }
  if (!origenes.length) { mostrar(R.msg, "No se encontraron cuentas de activos desde donde pagar.", "error"); return; }
  resumenPago = r;
  pagoId = uuid();
  $("#p-info").textContent = `${r.cuenta_nombre} · vence el ${fechaLegible(r.vencimiento)} · total ${r.moneda} ${formatoMonto(r.total)}` +
    (r.minimo === null ? "" : ` · mínimo ${formatoMonto(r.minimo)}`) + ` · saldo ${formatoMonto(r.saldo)}`;
  $("#p-moneda").textContent = r.moneda;
  P.monto.value = Number(r.saldo) > 0 ? r.saldo : "";
  P.fecha.value = hoyISO();
  P.montoOrigen.value = "";
  P.origen.replaceChildren(...origenes.map((o) =>
    Object.assign(document.createElement("option"), { value: o.id, textContent: `${o.nombre} (${o.moneda})` })));
  try {
    const guardado = localStorage.getItem("origenPago");
    if (origenes.some((o) => o.id === guardado)) P.origen.value = guardado;
  } catch { /* sin almacenamiento: queda la primera */ }
  mostrar(P.msg, "", "");
  $("#p-confirmar").disabled = false;
  actualizarOrigen();
  P.dlg.showModal();
  P.monto.focus();
}

function hoyISO() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

async function registrarPago(ev) {
  ev.preventDefault();
  const r = resumenPago, o = origenActual();
  mostrar(P.msg, "Creando la transferencia en Firefly III…", "");
  $("#p-confirmar").disabled = true;
  try {
    await api("/api/pagos", { method: "POST", body: {
      pago_id: pagoId, cuenta_id: r.cuenta_id, mes: r.mes, fecha: P.fecha.value, monto: P.monto.value.trim(),
      origen_id: o.id, monto_origen: P.montoOrigen.required ? P.montoOrigen.value.trim() : null } });
  } catch (e) {
    mostrar(P.msg, e.message, "error");
    $("#p-confirmar").disabled = false; // reintentar es seguro: el pago_id evita duplicarlo
    return;
  }
  try { localStorage.setItem("origenPago", o.id); } catch { /* es solo una comodidad */ }
  P.dlg.close();
  mostrar(R.msg, `✓ Pago de ${r.cuenta_nombre} registrado en Firefly III.`, "ok");
  cargarLista();
}

async function anularPago(p) {
  const aviso = p.importado
    ? `¿Quitar el pago del ${fechaLegible(p.fecha)} de la app? La transferencia en Firefly III NO se borra.`
    : `¿Anular el pago del ${fechaLegible(p.fecha)}? Se borra también la transferencia en Firefly III.`;
  if (!confirm(aviso)) return;
  try {
    await api(`/api/pagos/${encodeURIComponent(p.pago_id)}`, { method: "DELETE" });
  } catch (e) {
    mostrar(R.msg, e.message, "error");
    return;
  }
  mostrar(R.msg, p.importado ? "✓ Pago quitado de la app (Firefly III no se tocó)." : "✓ Pago anulado.", "ok");
  cargarLista();
}

P.origen.addEventListener("change", actualizarOrigen);
$("#form-pago").addEventListener("submit", registrarPago);
$("#p-cancelar").addEventListener("click", () => P.dlg.close());
$("#p-saldo").addEventListener("click", () => { if (Number(resumenPago.saldo) > 0) P.monto.value = resumenPago.saldo; });
$("#p-minimo").addEventListener("click", () => { if (resumenPago.minimo !== null) P.monto.value = resumenPago.minimo; });

// ── importar pagos que ya están en Firefly ────────────────────────
let importables = [];

function mesLegible(mes, venc) {
  return `${nombreMes(mes)} (vence ${fechaLegible(venc)})`;
}

function pintarImportables() {
  const tabla = $("#tabla-importar");
  tabla.hidden = !importables.length;
  $("#i-importar").hidden = !importables.length;
  const cab = document.createElement("tr");
  ["", "Fecha", "Tarjeta", "Monto", "Desde", "Resumen"].forEach((t, i) => {
    const th = document.createElement("th");
    th.textContent = t;
    if (i === 3) th.className = "num";
    cab.append(th);
  });
  const thead = document.createElement("thead");
  thead.append(cab);
  const cuerpo = document.createElement("tbody");
  importables.forEach((p) => {
    const tr = document.createElement("tr");
    const check = Object.assign(document.createElement("input"), { type: "checkbox", ariaLabel: "Importar este pago" });
    check.checked = p.monto !== null && !!p.mes_sugerido;
    check.disabled = p.monto === null || !p.resumenes.length;
    const celdaCheck = document.createElement("td");
    celdaCheck.append(check);

    const sel = document.createElement("select");
    sel.append(Object.assign(document.createElement("option"), { value: "", textContent: "— no asociar —" }));
    for (const r of p.resumenes) sel.append(Object.assign(document.createElement("option"), { value: r.mes, textContent: mesLegible(r.mes, r.vencimiento) }));
    sel.value = p.mes_sugerido || "";
    sel.disabled = check.disabled;
    sel.addEventListener("change", () => { check.checked = !!sel.value; });
    p.check = check;
    p.sel = sel;
    const celdaSel = document.createElement("td");
    celdaSel.append(sel);

    const monto = p.monto === null ? "no indica monto en " + p.moneda : `${p.moneda} ${formatoMonto(p.monto)}` +
      (p.monto_origen ? ` (${formatoMonto(p.monto_origen)} debitados)` : "");
    tr.append(celdaCheck, celda(fechaLegible(p.fecha)), celda(p.tarjeta), celda(monto, "num"), celda(p.origen_nombre),
      p.resumenes.length ? celdaSel : celda("Cargá primero el resumen de esta tarjeta", "hint"));
    cuerpo.append(tr);
  });
  tabla.replaceChildren(thead, cuerpo);
}

async function buscarImportables() {
  const msg = $("#msg-importar"), desde = $("#i-desde").value;
  if (!desde) { mostrar(msg, "Elegí desde qué fecha buscar.", "error"); return; }
  mostrar(msg, "Buscando en Firefly III…", "");
  try {
    importables = (await api(`/api/pagos/importables?desde=${desde}`)).pagos;
  } catch (e) {
    importables = [];
    pintarImportables();
    mostrar(msg, e.message, "error");
    return;
  }
  pintarImportables();
  mostrar(msg, importables.length ? `${importables.length} transferencia(s) hacia tus tarjetas todavía sin asociar.` : "No hay transferencias nuevas hacia tus tarjetas en ese período.", importables.length ? "" : "ok");
}

async function importarElegidos() {
  const msg = $("#msg-importar");
  const elegidos = importables.filter((p) => p.check.checked && p.sel.value).map((p) => ({ firefly_id: p.firefly_id, mes: p.sel.value }));
  if (!elegidos.length) { mostrar(msg, "No hay pagos seleccionados con un resumen asignado.", "error"); return; }
  try {
    const r = await api("/api/pagos/importar", { method: "POST", body: { desde: $("#i-desde").value, elegidos } });
    await cargarLista();
    await buscarImportables();
    mostrar(msg, `✓ ${r.importados} pago(s) importado(s).` + (r.omitidos.length ? ` ${r.omitidos.length} omitido(s): ${r.omitidos[0].motivo}.` : ""), r.omitidos.length ? "warn" : "ok");
  } catch (e) {
    mostrar(msg, e.message, "error");
  }
}

$("#f-periodo").addEventListener("change", () => pintar());
$("#f-tarjeta").addEventListener("change", () => pintar());
$("#f-saldo").addEventListener("change", () => pintar());
$("#i-buscar").addEventListener("click", buscarImportables);
$("#i-importar").addEventListener("click", importarElegidos);

async function iniciar() {
  const estadoEl = $("#estado-datos");
  try {
    ({ tarjetas, origenes = [] } = await api("/api/lookups"));
  } catch (e) {
    mostrar(estadoEl, e.message, "error");
    return;
  }
  if (!tarjetas.length) {
    mostrar(estadoEl, "No se encontraron tarjetas de crédito en Firefly III.", "warn");
    return;
  }
  estadoEl.hidden = true;
  R.tarjeta.replaceChildren(...tarjetas.map((t) =>
    Object.assign(document.createElement("option"), { value: t.id, textContent: `${t.nombre} (${t.moneda})` })));
  R.vencimiento.value = diaDelMes(tarjetas[0].pago || 10);
  alElegirTarjeta();
  cargarLista();
}

R.tarjeta.addEventListener("change", () => { R.vencimiento.value = diaDelMes(tarjetaActual()?.pago || 10); alElegirTarjeta(); });
R.vencimiento.addEventListener("input", comparar);
R.total.addEventListener("input", comparar);
$("#form-resumen").addEventListener("submit", guardar);
$("#r-cancelar").addEventListener("click", limpiar);
iniciar();
