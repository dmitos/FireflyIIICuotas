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
  const faltan = c.cuotas.filter((q) => q.fecha > hoy).length;
  // en una importada faltan las cuotas anteriores a la primera que se ve: se cuentan como pagadas
  const pagadas = c.importada ? c.n_cuotas - faltan : c.cuotas.length - faltan;
  const desviadas = c.cuotas.filter((q) => q.estado);
  const incompleta = !c.importada && c.cuotas.length < c.n_cuotas;

  const det = el("details", undefined, "hist-fila");
  det.open = desviadas.length > 0;

  // fila resumida: una línea por compra
  const sum = el("summary");
  const titulo = el("span", undefined, "hist-titulo");
  titulo.append(el("strong", c.descripcion));
  const meta = el("small", c.importada
    ? `${c.tarjeta} · importada · primera cuota visible ${fechaLegible(c.fecha_compra)}`
    : `${c.tarjeta} · ${fechaLegible(c.fecha_compra)}`);
  titulo.append(meta);
  if (desviadas.length) titulo.append(el("span", "⚠ difiere de Firefly", "badge warn-text"));
  if (incompleta) titulo.append(el("span", `⚠ ${c.cuotas.length} de ${c.n_cuotas} cargadas`, "badge warn-text"));

  const progreso = el("span", undefined, "hist-progreso");
  const barra = el("span", undefined, "barra-prog");
  const relleno = el("span");
  relleno.style.width = `${Math.min(100, Math.round((pagadas / c.n_cuotas) * 100))}%`;
  barra.append(relleno);
  progreso.append(barra, el("small", faltan === 0 ? "Pagada" : `${pagadas}/${c.n_cuotas}`));

  sum.append(titulo, progreso, el("span", `${c.importada ? "≈ " : ""}−${c.moneda} ${c.total}`, "hist-total"));
  det.append(sum);

  const cuerpo = el("div", undefined, "hist-detalle");
  if (desviadas.length) {
    const aviso = el("div", undefined, "msg warn");
    const borradas = desviadas.filter((q) => q.estado === "borrada").length;
    const cambiadas = desviadas.length - borradas;
    aviso.append(el("span", "En Firefly III " + [
      borradas && `${borradas} cuota(s) ya no existe(n)`,
      cambiadas && `${cambiadas} cuota(s) tiene(n) otra fecha o monto`,
    ].filter(Boolean).join(" y ") + ". Mientras no lo resuelvas, la proyección usa lo que tiene Firefly. "));
    const aceptar = el("button", "Quedarme con lo de Firefly", "link");
    aceptar.type = "button";
    aceptar.addEventListener("click", () => aceptarFirefly(c, aceptar));
    aviso.append(aceptar);
    cuerpo.append(aviso);
  }

  const tabla = el("table", undefined, "tabla-cuotas");
  const filas = el("tbody");
  for (const q of c.cuotas) {
    const tr = el("tr", undefined, q.estado ? "fila-error" : q.fecha <= hoy ? "cuota-paga" : "");
    const nota = q.estado === "borrada" ? "⚠ Borrada en Firefly III"
      : q.estado === "modificada" ? `⚠ En Firefly III: ${fechaLegible(q.ff_fecha)} · ${c.moneda} ${q.ff_monto}` : "";
    for (const [t, clase] of [[`${q.n}/${c.n_cuotas}`], [fechaLegible(q.fecha)], [`${c.moneda} ${q.monto}`, "num"], [q.descripcion], [nota]]) {
      tr.append(el("td", t, clase));
    }
    filas.append(tr);
  }
  tabla.append(filas);
  const wrap = el("div", undefined, "tabla-wrap");
  wrap.append(tabla);
  cuerpo.append(wrap);

  const acc = el("div", undefined, "acciones");
  const btn = el("button", "Anular compra", "peligro");
  btn.type = "button";
  btn.addEventListener("click", () => anular(c, btn));
  acc.append(btn);
  cuerpo.append(acc);

  det.append(cuerpo);
  return det;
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

async function aceptarFirefly(c, btn) {
  if (!confirm(`¿Quedarte con lo que tiene Firefly III en «${c.descripcion}»?\n\nLas cuotas cambiadas se actualizan acá y las que ya no existen se quitan de la app.`)) return;
  btn.disabled = true;
  try {
    const r = await api(`/api/compras/${c.batch_id}/aceptar-firefly`, { method: "POST" });
    mostrar(msg, `«${c.descripcion}»: ${r.actualizadas} cuota(s) actualizada(s), ${r.quitadas} quitada(s).`, "ok");
  } catch (e) {
    mostrar(msg, e.message, "error");
  }
  await cargar();
}

$("#btn-sincronizar").addEventListener("click", async (ev) => {
  const btn = ev.currentTarget;
  btn.disabled = true;
  mostrar(msg, "Consultando Firefly III…", "");
  try {
    const r = await api("/api/sincronizar", { method: "POST", body: { desde: hoyISO() } });
    const hallazgos = r.borradas + r.modificadas;
    const base = r.total === 0 ? "No hay cuotas pendientes para revisar."
      : `Revisé ${r.revisadas} de ${r.total} cuota(s) pendiente(s): ` +
        (hallazgos ? `${r.borradas} borrada(s) y ${r.modificadas} modificada(s) en Firefly III.` : "todo coincide con Firefly III.");
    const fallos = r.errores ? ` ${r.errores} no se pudo(ieron) consultar (${r.primer_error}); quedaron como estaban.` : "";
    mostrar(msg, base + fallos, r.errores ? "warn" : hallazgos ? "warn" : "ok");
    await cargar();
  } catch (e) {
    mostrar(msg, e.message, "error");
  } finally {
    btn.disabled = false;
  }
});

$("#ver-completadas").addEventListener("change", pintar);
cargar();

// ── importar cuotas cargadas a mano ───────────────────────────────
const msgImp = $("#msg-importar"), listaImp = $("#imp-lista"), listaSolas = $("#imp-lista-solas");
let grupos = [];
$("#imp-desde").value = hoyISO();

const marcadas = () => [...$("#imp-resultado").querySelectorAll("#imp-lista input:checked, #imp-lista-solas input:checked")];
const pintarGrupos = () => {
  listaImp.replaceChildren(...grupos.filter((g) => !g.sola).map(filaGrupo));
  listaSolas.replaceChildren(...grupos.filter((g) => g.sola).map(filaGrupo));
  $("#imp-solas-bloque").hidden = !grupos.some((g) => g.sola);
  $("#imp-todas").checked = $("#imp-todas-solas").checked = false;
  filtrar();
};
const actualizarImportar = () => {
  if (msgImp.textContent.startsWith("No se pueden unir")) mostrar(msgImp, "", "");  // el error era de otra selección
  $("#btn-importar").disabled = marcadas().length === 0;
  $("#btn-importar").textContent = marcadas().length ? `Importar las marcadas (${marcadas().length})` : "Importar las marcadas";
  $("#btn-unir").disabled = marcadas().length < 2;
};

function filaGrupo(g) {
  const label = el("label", undefined, "inline imp-grupo");
  const chk = el("input");
  chk.type = "checkbox";
  chk.dataset.clave = g.clave;
  chk.dataset.dudoso = g.ambiguo ? "1" : "";
  chk.addEventListener("change", actualizarImportar);
  const num = g.sola ? "" : g.cuotas.length === 1 ? `${g.cuotas[0].n}/${g.n_cuotas}`
    : `${g.cuotas[0].n}/${g.n_cuotas} a ${g.cuotas[g.cuotas.length - 1].n}/${g.n_cuotas}`;
  const texto = el("span");
  texto.append(el("strong", g.descripcion), ` · ${g.cuenta_nombre} · ` + (g.sola
    ? `${g.moneda} ${g.cuotas[0].monto} · ${fechaLegible(g.cuotas[0].fecha)}`
    : `cuotas ${num} de ${g.moneda} ${g.cuotas[0].monto} · ` +
      `${fechaLegible(g.cuotas[0].fecha)} al ${fechaLegible(g.cuotas[g.cuotas.length - 1].fecha)}`));
  if (g.ambiguo) texto.append(" ", el("span", "⚠ posibles compras iguales: revisá", "badge warn-text"));
  if (g.parcial) texto.append(" ", el("span", `${g.cuotas.length} de ${g.n_cuotas} cuotas`, "badge"));
  label.append(chk, texto);
  label.dataset.texto = label.textContent.toLowerCase();
  return label;
}

// Filtro rápido: oculta las filas que no tienen todas las palabras escritas. Lo ya marcado se conserva.
function filtrar() {
  const palabras = $("#imp-filtro").value.toLowerCase().split(/\s+/).filter(Boolean);
  const filas = [...$("#imp-resultado").querySelectorAll(".imp-grupo")];
  let visibles = 0;
  for (const f of filas) {
    f.hidden = !palabras.every((p) => f.dataset.texto.includes(p));
    if (!f.hidden) visibles++;
  }
  $("#imp-filtro-cuenta").textContent = palabras.length ? `${visibles} de ${filas.length}` : "";
  $("#imp-todas").checked = $("#imp-todas-solas").checked = false;
}
$("#imp-filtro").addEventListener("input", filtrar);

$("#btn-buscar-imp").addEventListener("click", async (ev) => {
  const btn = ev.currentTarget, desde = $("#imp-desde").value, solas = $("#imp-solas").checked;
  if (!desde) { mostrar(msgImp, "Elegí desde qué fecha buscar", "error"); return; }
  btn.disabled = true;
  mostrar(msgImp, "Buscando en Firefly III…", "");
  try {
    grupos = (await api("/api/importar/buscar", { method: "POST", body: { desde, solas } })).grupos;
    pintarGrupos();
    $("#imp-resultado").hidden = grupos.length === 0;
    actualizarImportar();
    const aviso = desde > hoyISO()
      ? " Como empezás después de hoy, las cuotas de los meses anteriores a esa fecha no van a estar en la proyección." : "";
    mostrar(msgImp, grupos.length
      ? `Encontré ${grupos.length} compra(s) posible(s).${aviso}` : "No encontré compras cargadas a mano para importar." + aviso,
      grupos.length ? "ok" : "");
  } catch (e) {
    mostrar(msgImp, e.message, "error");
  } finally {
    btn.disabled = false;
  }
});

// Une grupos que el usuario sabe que son la misma compra, aunque la regla automática no los haya juntado.
$("#btn-unir").addEventListener("click", () => {
  const elegidos = marcadas().map((c) => grupos.find((g) => g.clave === c.dataset.clave));
  const cuotas = elegidos.flatMap((g) => g.cuotas).sort((a, b) => a.n - b.n || a.fecha.localeCompare(b.fecha));
  const problema = new Set(elegidos.map((g) => g.cuenta_id)).size > 1 ? "son de tarjetas distintas"
    : new Set(elegidos.map((g) => g.n_cuotas)).size > 1 ? "tienen distinta cantidad de cuotas"
    : new Set(cuotas.map((q) => q.n)).size < cuotas.length ? "repiten el número de alguna cuota" : "";
  if (problema) { mostrar(msgImp, `No se pueden unir: ${problema}.`, "error"); return; }
  const unido = { ...elegidos[0], clave: cuotas.map((q) => q.id).join("|"), cuotas,
    ambiguo: false, parcial: cuotas.length < elegidos[0].n_cuotas };
  grupos = [...grupos.filter((g) => !elegidos.includes(g)), unido]
    .sort((a, b) => a.cuenta_nombre.localeCompare(b.cuenta_nombre) || a.descripcion.localeCompare(b.descripcion) || a.cuotas[0].fecha.localeCompare(b.cuotas[0].fecha));
  pintarGrupos();
  listaImp.querySelector(`input[data-clave="${unido.clave}"]`).checked = true;
  actualizarImportar();
  mostrar(msgImp, `Uní ${elegidos.length} grupos en una compra de ${cuotas.length} cuota(s). Revisala y marcala para importar.`, "ok");
});

$("#imp-todas").addEventListener("change", (ev) => {
  listaImp.querySelectorAll(".imp-grupo:not([hidden]) input[type=checkbox]").forEach((c) => { if (!c.dataset.dudoso) c.checked = ev.target.checked; });
  actualizarImportar();
});
$("#imp-todas-solas").addEventListener("change", (ev) => {
  listaSolas.querySelectorAll(".imp-grupo:not([hidden]) input[type=checkbox]").forEach((c) => { c.checked = ev.target.checked; });
  actualizarImportar();
});

$("#btn-importar").addEventListener("click", async (ev) => {
  const btn = ev.currentTarget, claves = marcadas().map((c) => c.dataset.clave);
  if (!confirm(`¿Importar ${claves.length} compra(s)? Quedan registradas en la app; no se modifica nada en Firefly III.`)) return;
  btn.disabled = true;
  mostrar(msgImp, "Importando…", "");
  try {
    const r = await api("/api/importar", { method: "POST", body: { desde: $("#imp-desde").value, solas: $("#imp-solas").checked, claves } });
    mostrar(msgImp, `Importé ${r.compras} compra(s) con ${r.cuotas} cuota(s).`, "ok");
    $("#imp-resultado").hidden = true;
    await cargar();
  } catch (e) {
    mostrar(msgImp, e.message, "error");
    btn.disabled = false;
  }
});
