"use strict";

const lista = $("#lista"), msg = $("#msg-historial");
let compras = [];

function hoyISO() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function el(tag, texto, clase) {
  const e = document.createElement(tag);
  if (texto !== undefined) e.textContent = texto;
  if (clase) e.className = clase;
  return e;
}

const fechaLegible = (iso) => iso.split("-").reverse().join("/");

function tarjeta(c) {
  const hoy = hoyISO();
  const pagadas = c.cuotas.filter((q) => q.fecha <= hoy).length;
  const faltan = c.cuotas.length - pagadas;
  const art = el("article", undefined, "card compra");

  const cab = el("div", undefined, "compra-cab");
  const titulo = el("div");
  titulo.append(el("h2", c.descripcion), el("p", `${c.tarjeta} · compra del ${fechaLegible(c.fecha_compra)}`, "hint"));
  const total = el("div", `${c.moneda} ${c.total}`, "compra-total");
  cab.append(titulo, total);

  const estado = faltan === 0
    ? `Pagada por completo (${c.cuotas.length} cuota${c.cuotas.length === 1 ? "" : "s"})`
    : `Pagadas ${pagadas} de ${c.n_cuotas} · faltan ${faltan}`;
  const incompleta = c.cuotas.length < c.n_cuotas;
  const prog = el("p", estado + (incompleta ? ` · ⚠ solo ${c.cuotas.length} de ${c.n_cuotas} se cargaron en Firefly` : ""),
    incompleta ? "msg warn" : "hint");

  const det = el("details");
  det.append(el("summary", "Ver cuotas"));
  const tabla = el("table");
  const cuerpo = el("tbody");
  for (const q of c.cuotas) {
    const tr = el("tr", undefined, q.fecha <= hoy ? "cuota-paga" : "");
    for (const t of [`${q.n}/${c.n_cuotas}`, fechaLegible(q.fecha), `${c.moneda} ${q.monto}`, q.descripcion]) {
      tr.append(el("td", t));
    }
    cuerpo.append(tr);
  }
  tabla.append(cuerpo);
  const wrap = el("div", undefined, "tabla-wrap");
  wrap.append(tabla);
  det.append(wrap);

  const acc = el("div", undefined, "acciones");
  const btn = el("button", "Anular compra", "peligro");
  btn.type = "button";
  btn.addEventListener("click", () => anular(c, btn));
  acc.append(btn);

  art.append(cab, prog, det, acc);
  return art;
}

function pintar() {
  const todas = $("#ver-completadas").checked;
  const hoy = hoyISO();
  const visibles = compras.filter((c) => todas || c.cuotas.some((q) => q.fecha > hoy));
  lista.replaceChildren(...visibles.map(tarjeta));
  $("#vacio-historial").hidden = visibles.length > 0;
}

async function cargar() {
  try {
    compras = (await api("/api/compras")).compras;
  } catch (e) {
    mostrar(msg, e.message, "error");
    return;
  }
  pintar();
}

async function anular(c, btn) {
  const hoy = hoyISO();
  const pasadas = c.cuotas.filter((q) => q.fecha <= hoy).length;
  const aviso = `¿Anular «${c.descripcion}»?\n\nSe van a borrar de Firefly III ${c.cuotas.length} transacción(es)` +
    (pasadas ? `, incluidas ${pasadas} con fecha ya cumplida` : "") + ". Esta acción no se puede deshacer.";
  if (!confirm(aviso)) return;
  btn.disabled = true;
  mostrar(msg, "Anulando…", "");
  try {
    const r = await api(`/api/compras/${c.batch_id}/anular`, { method: "POST" });
    if (r.completa) {
      mostrar(msg, `«${c.descripcion}» anulada: ${r.borradas} cuota(s) borradas de Firefly III.`, "ok");
    } else {
      mostrar(msg, `Se borraron ${r.borradas}, pero ${r.errores.length} fallaron (${r.errores[0].error}). Podés volver a intentarlo.`, "error");
    }
  } catch (e) {
    mostrar(msg, e.message, "error");
  }
  await cargar();
}

$("#ver-completadas").addEventListener("change", pintar);
cargar();
