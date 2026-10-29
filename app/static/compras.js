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

function tarjetaFila(c) {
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
  const editar = el("button", "Editar", "btn-info");
  editar.type = "button";
  editar.disabled = desviadas.length > 0;
  editar.title = desviadas.length ? "Resolvé primero las diferencias con Firefly III" : "";
  editar.addEventListener("click", () => abrirEditar(c));
  acc.append(editar);
  const repetir = el("button", "Repetir");
  repetir.type = "button";
  repetir.title = "Abrir «Nueva compra» con estos datos";
  repetir.addEventListener("click", () => repetirCompra(c, repetir));
  acc.append(repetir);
  const btn = el("button", "Anular compra", "peligro");
  btn.type = "button";
  btn.addEventListener("click", () => anular(c, btn));
  acc.append(btn);
  cuerpo.append(acc);

  det.append(cuerpo);
  return det;
}

// Para buscar sin importar mayúsculas ni acentos.
const normalizar = (t) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

// Lo que se busca de una compra: descripción, tarjeta, monto y fecha (en las dos formas de escribirla).
const textoCompra = (c) => normalizar([c.descripcion, c.tarjeta, c.moneda, c.total, c.fecha_compra, fechaLegible(c.fecha_compra)].join(" "));

function pintar() {
  const todas = $("#ver-completadas").checked;
  const hoy = hoyISO();
  const palabras = normalizar($("#h-filtro").value).split(/\s+/).filter(Boolean);
  const tarjeta = $("#h-tarjeta").value;
  const base = compras.filter((c) => todas || c.cuotas.some((q) => q.fecha > hoy));
  const visibles = base.filter((c) => (!tarjeta || c.tarjeta === tarjeta) && palabras.every((p) => textoCompra(c).includes(p)));
  lista.replaceChildren(...visibles.map(tarjetaFila));
  const filtrando = palabras.length > 0 || tarjeta !== "";
  $("#h-cuenta").textContent = filtrando ? `${visibles.length} de ${base.length}` : "";
  $("#vacio-historial").textContent = filtrando && base.length ? "Ninguna compra coincide con la búsqueda." : "No hay compras para mostrar.";
  $("#vacio-historial").hidden = visibles.length > 0;
}

// Las tarjetas que aparecen en el historial, conservando la elegida si sigue existiendo.
function llenarTarjetas() {
  const sel = $("#h-tarjeta"), elegida = sel.value;
  const nombres = [...new Set(compras.map((c) => c.tarjeta))].sort((a, b) => a.localeCompare(b));
  sel.replaceChildren(Object.assign(el("option", "Todas las tarjetas"), { value: "" }),
    ...nombres.map((n) => Object.assign(el("option", n), { value: n })));
  sel.value = nombres.includes(elegida) ? elegida : "";
}

async function cargar() {
  try {
    compras = (await api("/api/compras")).compras;
  } catch (e) {
    mostrar(msg, e.message, "error");
    return;
  }
  llenarTarjetas();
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
$("#h-filtro").addEventListener("input", pintar);
$("#h-tarjeta").addEventListener("change", pintar);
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


// ── editar una compra ya cargada ──────────────────────────────────
const dlgEd = $("#dlg-editar"), msgEd = $("#ed-msg");
const camposEd = { categoria: $("#ed-categoria"), presupuesto: $("#ed-presupuesto"), destino: $("#ed-destino") };
let edicion = null;   // {compra, remoto, lookups}

function sumarMeses(iso, n) {
  const [a, m, d] = iso.split("-").map(Number);
  const i = a * 12 + (m - 1) + n, anio = Math.floor(i / 12), mes = (i % 12) + 1;
  const ult = new Date(anio, mes, 0).getDate();
  return `${anio}-${String(mes).padStart(2, "0")}-${String(Math.min(d, ult)).padStart(2, "0")}`;
}
function sumarDias(iso, n) {
  const d = new Date(iso + "T00:00");
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
const nuevaFecha = (iso, n, unidad) => (unidad === "meses" ? sumarMeses(iso, n) : sumarDias(iso, n));

function vistaFechas() {
  if (!edicion) return;
  const n = parseInt($("#ed-mover").value, 10) || 0, hoy = hoyISO();
  const pend = edicion.remoto.cuotas.filter((q) => q.fecha >= hoy);
  $("#ed-vista").textContent = !n ? `Cuotas pendientes: ${pend.length}.`
    : pend.length === 0 ? "No hay cuotas pendientes para mover."
    : pend.map((q) => `${q.n}: ${fechaLegible(q.fecha)} → ${fechaLegible(nuevaFecha(q.fecha, n, $("#ed-unidad").value))}`).join(" · ");
}

function textoHoy(campo, info) {
  return info.igual ? `Hoy en Firefly III: ${info.valor ? info.valor.nombre : "(ninguno)"}`
    : `Hoy en Firefly III varía entre cuotas: ${info.valores.join(", ")}. Dejalo vacío para no tocarlas.`;
}

async function abrirEditar(c) {
  edicion = null;
  $("#ed-titulo").textContent = `Editar «${c.descripcion}»`;
  mostrar($("#ed-estado"), "Leyendo cómo está cargada en Firefly III…", "");
  $("#ed-form").hidden = true;
  $("#ed-guardar").disabled = true;
  mostrar(msgEd, "", "");
  dlgEd.showModal();
  try {
    const [remoto, lookups] = await Promise.all([api(`/api/compras/${c.batch_id}/firefly`), api("/api/lookups")]);
    edicion = { compra: c, remoto, lookups };
  } catch (e) {
    mostrar($("#ed-estado"), e.message, "error");
    return;
  }
  const { remoto, lookups } = edicion;
  $("#ed-estado").hidden = true;
  $("#ed-descripcion").value = remoto.descripcion;
  for (const [campo, lista] of [["categoria", "categorias"], ["presupuesto", "presupuestos"], ["destino", "destinos"]]) {
    $(`#ed-dl-${lista}`).replaceChildren(...lookups[lista].map((i) => Object.assign(el("option"), { value: i.nombre })));
    camposEd[campo].value = remoto[campo].igual && remoto[campo].valor ? remoto[campo].valor.nombre : "";
    $(`#ed-hoy-${campo}`).textContent = textoHoy(campo, remoto[campo]);
  }
  $("#ed-mover").value = 0;
  $("#ed-unidad").value = "meses";
  vistaFechas();
  $("#ed-form").hidden = false;
  $("#ed-guardar").disabled = false;
}

// Solo viaja lo que el usuario cambió; lo demás queda como está en Firefly.
function cambiosEdicion() {
  const { compra, remoto, lookups } = edicion, cuerpo = { hoy: hoyISO() }, resumen = [];
  const desc = $("#ed-descripcion").value.trim();
  if (!desc) throw new Error("La descripción no puede estar vacía");
  if (desc !== compra.descripcion) { cuerpo.descripcion = desc; resumen.push(`descripción: «${desc}»`); }
  for (const [campo, lista, clave] of [["categoria", "categorias", "categoria_id"], ["presupuesto", "presupuestos", "presupuesto_id"], ["destino", "destinos", "destino_id"]]) {
    const nuevo = camposEd[campo].value.trim(), info = remoto[campo];
    const original = info.igual && info.valor ? info.valor.nombre : "";
    if (nuevo === original) continue;
    if (!nuevo) {
      if (!info.igual) continue;  // varía y se dejó vacío: no se toca
      if (campo === "destino") throw new Error("La cuenta destino no se puede dejar vacía");
      cuerpo[clave] = null;
      resumen.push(`${campo}: quitar`);
      continue;
    }
    const hit = lookups[lista].find((i) => i.nombre.toLowerCase() === nuevo.toLowerCase());
    if (!hit) throw new Error(`«${nuevo}» no existe en Firefly III (${campo})`);
    cuerpo[clave] = hit.id;
    resumen.push(`${campo}: ${hit.nombre}`);
  }
  const mover = parseInt($("#ed-mover").value, 10) || 0;
  if (mover) {
    cuerpo.mover = mover;
    cuerpo.unidad = $("#ed-unidad").value;
    resumen.push(`correr fechas pendientes ${mover > 0 ? "+" : ""}${mover} ${cuerpo.unidad}`);
  }
  if (!resumen.length) throw new Error("No cambiaste nada");
  return { cuerpo, resumen };
}

$("#ed-guardar").addEventListener("click", async (ev) => {
  let plan;
  try { plan = cambiosEdicion(); } catch (e) { mostrar(msgEd, e.message, "error"); return; }
  const n = edicion.compra.cuotas.length;
  if (!confirm(`Se van a actualizar hasta ${n} transacción(es) en Firefly III:\n\n• ${plan.resumen.join("\n• ")}\n\n¿Guardar?`)) return;
  const btn = ev.currentTarget;
  btn.disabled = true;
  mostrar(msgEd, "Guardando en Firefly III…", "");
  try {
    const r = await api(`/api/compras/${edicion.compra.batch_id}/editar`, { method: "PUT", body: plan.cuerpo });
    if (r.completa) {
      dlgEd.close();
      mostrar(msg, `Listo: se actualizaron ${r.actualizadas} cuota(s) en Firefly III.`, "ok");
    } else {
      mostrar(msgEd, `Se actualizaron ${r.actualizadas}, pero fallaron: ` + r.errores.map((e) => `cuota ${e.n} (${e.error})`).join("; ") +
        ". Volvé a guardar para completar el resto.", "error");
      btn.disabled = false;
    }
    await cargar();
  } catch (e) {
    mostrar(msgEd, e.message, "error");
    btn.disabled = false;
  }
});
$("#ed-cancelar").addEventListener("click", () => dlgEd.close());
$("#ed-mover").addEventListener("input", vistaFechas);
$("#ed-unidad").addEventListener("change", vistaFechas);
$("#ed-form").addEventListener("submit", (ev) => ev.preventDefault());


// ── repetir una compra ────────────────────────────────────────────
// Abre «Nueva compra» con tarjeta, descripción, cuotas, categoría, presupuesto y destino de esta compra.
// El monto y la fecha quedan para completar. Categoría, presupuesto y destino solo viven en Firefly: se leen de ahí.
async function repetirCompra(c, btn) {
  const q = new URLSearchParams({ tarjeta: c.cuenta_id, descripcion: c.descripcion, cuotas: String(c.n_cuotas) });
  btn.disabled = true;
  try {
    const f = await api(`/api/compras/${c.batch_id}/firefly`);
    for (const k of ["categoria", "presupuesto", "destino"]) {
      if (f[k].igual && f[k].valor) q.set(k, f[k].valor.nombre);  // si varía entre cuotas, no se copia
    }
  } catch (e) {
    if (!confirm(`No pude leer la categoría, el presupuesto y el destino en Firefly III (${e.message}).\n\n¿Repetir la compra sin esos datos?`)) {
      btn.disabled = false;
      return;
    }
  }
  location.href = `/?${q}`;
}
