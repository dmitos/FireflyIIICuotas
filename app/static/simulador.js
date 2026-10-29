"use strict";

const MESES_SIM = 24;
const S = {
  tarjeta: $("#s-tarjeta"), monto: $("#s-monto"), fecha: $("#s-fecha"), cierre: $("#s-cierre"), pago: $("#s-pago"),
  opciones: $("#s-opciones"), cierreResumen: $("#s-cierre-resumen"), descripcion: $("#s-descripcion"),
};
let datos = null, proy = null, seq = 0, temporizador, ultimo = null;

const fechaLegible = (iso) => iso.split("-").reverse().join("/");
const hoyISO = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};
const tarjetaActual = () => (datos?.tarjetas || []).find((t) => t.id === S.tarjeta.value);

function cantidades() {
  const nums = S.opciones.value.split(/[\s,;]+/).filter(Boolean).map(Number);
  if (!nums.length || nums.length > 8 || nums.some((n) => !Number.isInteger(n) || n < 1 || n > 120)) return null;
  return [...new Set(nums)].sort((a, b) => a - b);
}

function alElegirTarjeta() {
  const t = tarjetaActual();
  if (!t) return;
  $("#s-moneda").textContent = t.moneda;
  S.monto.step = t.decimales > 0 ? String(1 / 10 ** t.decimales) : "1";
  S.cierre.value = t.cierre ?? "";
  S.pago.value = t.pago ?? 10;
  S.cierreResumen.value = "";
  simular();
}

async function cargar() {
  try {
    datos = await api("/api/lookups");
  } catch (e) {
    mostrar($("#estado-datos"), e.message, "error");
    return;
  }
  if (!datos.tarjetas.length) {
    mostrar($("#estado-datos"), "No se encontraron tarjetas de crédito en Firefly III.", "warn");
    return;
  }
  $("#estado-datos").hidden = true;
  S.tarjeta.replaceChildren(...datos.tarjetas.map((t) =>
    Object.assign(document.createElement("option"), { value: t.id, textContent: `${t.nombre} (${t.moneda})` })));
  S.fecha.value = hoyISO();
  try {
    proy = await api(`/api/proyeccion?meses=${MESES_SIM}&desde=${hoyISO()}`);
  } catch { proy = null; }
  alElegirTarjeta();
}

function valores() {
  const t = tarjetaActual(), ops = cantidades();
  const v = { monto: S.monto.value.trim(), fecha: S.fecha.value, cierre: parseInt(S.cierre.value, 10), pago: parseInt(S.pago.value, 10) };
  const ok = t && ops && v.monto && Number(v.monto) > 0 && v.fecha && v.cierre >= 1 && v.cierre <= 31 && v.pago >= 1 && v.pago <= 31;
  return ok ? { t, ops, ...v } : null;
}

async function simular() {
  const v = valores(), msg = $("#msg-sim");
  if (!v) {
    $("#resultado-sim").hidden = true;
    mostrar(msg, S.opciones.value && !cantidades() ? "Las cantidades de cuotas son números de 1 a 120, hasta 8 distintos." : "", "error");
    return;
  }
  const mio = ++seq;
  try {
    const r = await api("/api/simular", { method: "POST", body: {
      monto: v.monto, fecha: v.fecha, cierre: v.cierre, pago: v.pago, decimales: v.t.decimales,
      cierre_resumen: S.cierreResumen.value || null, opciones: v.ops } });
    if (mio !== seq) return;
    mostrar(msg, "", "");
    ultimo = { v, r };
    pintar(v, r);
  } catch (e) {
    if (mio !== seq) return;
    $("#resultado-sim").hidden = true;
    mostrar(msg, e.message, "error");
  }
}

function celda(texto, clase) {
  const td = document.createElement("td");
  td.textContent = texto;
  if (clase) td.className = clase;
  return td;
}
function fila(...celdas) {
  const tr = document.createElement("tr");
  tr.append(...celdas);
  return tr;
}
function cabecera(...textos) {
  const tr = document.createElement("tr");
  textos.forEach((t, i) => {
    const th = document.createElement("th");
    th.textContent = t;
    if (i) th.className = "num";
    tr.append(th);
  });
  const thead = document.createElement("thead");
  thead.append(tr);
  return thead;
}

function urlCarga(v, cuotas) {
  const q = new URLSearchParams({ tarjeta: v.t.id, monto: v.monto, fecha: v.fecha, cuotas: String(cuotas), cierre: String(v.cierre), pago: String(v.pago) });
  if (S.descripcion.value.trim()) q.set("descripcion", S.descripcion.value.trim());
  if (S.cierreResumen.value) q.set("cierre_resumen", S.cierreResumen.value);
  return `/?${q}`;
}

function pintar(v, r) {
  const { t } = v, hoy = hoyISO();
  const opciones = r.opciones.map((o) => ({ ...o, impacto: impactoCuotas(o.lista, t, proy, hoy) }));
  const { aTexto } = opciones[0].impacto;
  const tope = opciones[0].impacto.tope;
  const meses = proy ? proy.meses.filter((m) => opciones.some((o) => o.impacto.filas.some((f) => f.mes === m))) : [];

  $("#sim-resumen").textContent = `El resumen de esta compra cierra el ${fechaLegible(r.cierre)}.` +
    (tope ? ` Tu tope mensual en ${t.moneda} es ${aTexto(tope)}.` : "") +
    (proy ? "" : " No se pudo leer lo que ya tenés cargado: los totales por mes no incluyen otras compras.");

  const tabla = $("#tabla-opciones");
  const cuerpo = document.createElement("tbody");
  for (const o of opciones) {
    const montos = o.lista.map((c) => Number(c.monto));
    const base = o.lista[0].monto, ultima = o.lista[o.lista.length - 1];
    const sobre = o.impacto.filas.filter((f) => f.sobre);
    const pico = o.impacto.filas.reduce((a, f) => (f.total > a.total ? f : a), { total: 0 });
    const enlace = Object.assign(document.createElement("a"), { href: urlCarga(v, o.cuotas), textContent: "Usar esta opción", className: "btn-info" });
    const tdAcc = document.createElement("td");
    tdAcc.append(enlace);
    cuerpo.append(fila(
      celda(`${o.cuotas} ${o.cuotas === 1 ? "cuota" : "cuotas"}`),
      celda(`${t.moneda} ${formatoMonto(base)}${montos.at(-1) !== montos[0] ? "*" : ""}`, "num"),
      celda(fechaLegible(o.lista[0].fecha), "num"),
      celda(fechaLegible(ultima.fecha), "num"),
      celda(o.impacto.filas.length ? `${t.moneda} ${aTexto(pico.total)}` : "—", "num"),
      celda(!tope ? "—" : sobre.length ? `Sí, ${sobre.length} ${sobre.length === 1 ? "mes" : "meses"}` : "No", "num" + (sobre.length ? " sobre-txt" : "")),
      tdAcc));
  }
  tabla.replaceChildren(cabecera("Opción", "Cuota", "Primera", "Última", "Mes más cargado", "Pasa el tope", ""), cuerpo);

  const tm = $("#tabla-meses");
  const cuerpoM = document.createElement("tbody");
  for (const m of meses) {
    const previo = Math.round(Number(proy.totales[m][t.moneda] || 0) * 10 ** t.decimales);
    const celdas = [celda(nombreMes(m)), celda(aTexto(previo), "num")];
    for (const o of opciones) {
      const f = o.impacto.filas.find((x) => x.mes === m);
      celdas.push(celda(f ? aTexto(f.total) : aTexto(previo), "num" + (f?.sobre ? " sobre-txt" : "")));
    }
    cuerpoM.append(fila(...celdas));
  }
  tm.replaceChildren(cabecera("Mes", "Ya a pagar", ...opciones.map((o) => `${o.cuotas} ${o.cuotas === 1 ? "cuota" : "cuotas"}`)), cuerpoM);
  $("#tabla-meses").parentElement.hidden = meses.length === 0;

  const fuera = Math.max(...opciones.map((o) => o.impacto.fuera));
  const mas = $("#sim-mas");
  mas.hidden = fuera === 0;
  mas.textContent = `Alguna opción tiene cuotas más allá de los próximos ${MESES_SIM} meses; no se muestran en la tabla.`;
  if (opciones.some((o) => new Set(o.lista.map((c) => c.monto)).size > 1)) {
    mas.hidden = false;
    mas.textContent += " * La última cuota puede variar unos centavos para que la suma dé el total.";
  }
  $("#resultado-sim").hidden = false;
}

function alCambiar() {
  clearTimeout(temporizador);
  temporizador = setTimeout(simular, 250);
}

S.tarjeta.addEventListener("change", alElegirTarjeta);
for (const k of ["monto", "fecha", "cierre", "pago", "opciones", "cierreResumen"]) S[k].addEventListener("input", alCambiar);
S.fecha.addEventListener("input", () => { S.cierreResumen.value = ""; });
S.cierre.addEventListener("input", () => { S.cierreResumen.value = ""; });
$("#form-sim").addEventListener("submit", (ev) => ev.preventDefault());
cargar();
