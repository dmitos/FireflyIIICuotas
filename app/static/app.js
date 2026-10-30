"use strict";

const estado = {
  datos: null,        // listas de Firefly
  filas: [],          // cuotas {n, fecha, monto, descripcion}
  editado: false,     // el usuario tocó filas a mano
  batchId: uuid(),
  seq: 0,             // para descartar respuestas viejas de preview
  cierreManual: "",   // fecha de cierre del resumen indicada a mano (vacío = la calcula la app)
  resumen: null,      // {cierre, primer_pago, manual} que devolvió el último preview
  proy: null,         // cuotas ya cargadas por mes y tarjeta (para el aviso de impacto)
};

const MESES_IMPACTO = 12;

const campos = {
  tarjeta: $("#tarjeta"), categoria: $("#categoria"), presupuesto: $("#presupuesto"),
  destino: $("#destino"), descripcion: $("#descripcion"), cuotas: $("#cuotas"),
  monto: $("#monto"), fecha: $("#fecha"), cierre: $("#cierre"), pago: $("#pago"),
};

const tarjetaActual = () => (estado.datos?.tarjetas || []).find((t) => t.id === campos.tarjeta.value);

function hoyISO() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function llenarDatalist(id, items) {
  const dl = $(id);
  dl.replaceChildren(...items.map((i) => Object.assign(document.createElement("option"), { value: i.nombre })));
}

function idPorNombre(items, nombre) {
  nombre = nombre.trim().toLowerCase();
  if (!nombre) return null;
  const hit = items.find((i) => i.nombre.toLowerCase() === nombre);
  return hit ? hit.id : undefined; // undefined = escribió algo que no existe
}

// ── carga de datos ────────────────────────────────────────────────
async function cargarDatos(refrescar = false) {
  const estadoEl = $("#estado-datos");
  try {
    estado.datos = await api("/api/lookups" + (refrescar ? "?refrescar=true" : ""));
  } catch (e) {
    mostrar(estadoEl, e.message, "error");
    return;
  }
  const d = estado.datos;
  if (!d.tarjetas.length) {
    mostrar(estadoEl, "No se encontraron tarjetas de crédito. En Firefly III creá una cuenta de activos con rol «Credit card».", "warn");
    return;
  }
  estadoEl.hidden = true;
  campos.tarjeta.replaceChildren(...d.tarjetas.map((t) =>
    Object.assign(document.createElement("option"), { value: t.id, textContent: `${t.nombre} (${t.moneda})` })));
  llenarDatalist("#dl-categorias", d.categorias);
  llenarDatalist("#dl-presupuestos", d.presupuestos);
  llenarDatalist("#dl-destinos", d.destinos);
  campos.fecha.value ||= hoyISO();
  alElegirTarjeta();
  precargarDesdeSimulador();
  cargarProyeccion();
}

// «Usar esta opción» del simulador y «Repetir» del historial llegan con los datos en la URL:
// se completa el formulario y se limpia la barra. Si falta el monto (repetir), queda para completar.
function precargarDesdeSimulador() {
  const q = new URLSearchParams(location.search);
  if (!q.has("cuotas")) return;
  if (d_tarjeta(q.get("tarjeta"))) {
    campos.tarjeta.value = q.get("tarjeta");
    alElegirTarjeta();
  }
  campos.descripcion.value = (q.get("descripcion") || "").slice(0, 200);
  campos.monto.value = q.get("monto") || "";
  campos.cuotas.value = q.get("cuotas");
  for (const [k, lista] of [["categoria", "categorias"], ["presupuesto", "presupuestos"], ["destino", "destinos"]]) {
    const hit = (estado.datos[lista] || []).find((i) => i.nombre.toLowerCase() === (q.get(k) || "").trim().toLowerCase());
    if (hit) campos[k].value = hit.nombre;  // si ya no existe en Firefly, queda vacío
  }
  campos.fecha.value = q.get("fecha") || campos.fecha.value;
  if (q.get("cierre")) campos.cierre.value = q.get("cierre");
  if (q.get("pago")) campos.pago.value = q.get("pago");
  estado.cierreManual = /^\d{4}-\d{2}-\d{2}$/.test(q.get("cierre_resumen") || "") ? q.get("cierre_resumen") : "";
  history.replaceState(null, "", location.pathname);
  recalcular();
  (campos.descripcion.value ? (campos.monto.value ? campos.cuotas : campos.monto) : campos.descripcion).focus();
}
const d_tarjeta = (id) => (estado.datos?.tarjetas || []).some((t) => t.id === id);

function alElegirTarjeta() {
  const t = tarjetaActual();
  if (!t) return;
  olvidarCierreManual();
  $("#moneda").textContent = t.moneda;
  campos.monto.step = t.decimales > 0 ? String(1 / 10 ** t.decimales) : "1";
  campos.cierre.value = t.cierre ?? "";
  campos.pago.value = t.pago ?? 10;
  recalcular();
}

// ── cálculo (la lógica vive en el servidor) ───────────────────────
function datosForm() {
  const t = tarjetaActual();
  const v = {
    descripcion: campos.descripcion.value.trim(),
    cuotas: parseInt(campos.cuotas.value, 10),
    monto: campos.monto.value.trim(),
    fecha: campos.fecha.value,
    cierre: parseInt(campos.cierre.value, 10),
    pago: parseInt(campos.pago.value, 10),
    decimales: t ? t.decimales : 2,
    cierre_resumen: estado.cierreManual || null,
  };
  const completo = t && v.descripcion && v.cuotas >= 1 && v.monto && Number(v.monto) > 0 &&
    v.fecha && v.cierre >= 1 && v.cierre <= 31 && v.pago >= 1 && v.pago <= 31;
  return completo ? v : null;
}

let temporizador;
function alCambiarForm() {
  clearTimeout(temporizador);
  temporizador = setTimeout(() => {
    if (estado.editado) {
      $("#aviso-recalcular").hidden = false;
      return;
    }
    recalcular();
  }, 250);
}

async function recalcular() {
  const v = datosForm();
  const errEl = $("#error-form");
  mostrar(errEl, "", "");
  $("#aviso-recalcular").hidden = true;
  estado.editado = false;
  if (!v) {
    estado.filas = [];
    estado.resumen = null;
    pintarResumen();
    pintarTabla();
    return;
  }
  const mio = ++estado.seq;
  try {
    const r = await api("/api/preview", { method: "POST", body: v });
    if (mio !== estado.seq) return;
    estado.filas = r.cuotas;
    estado.resumen = r.resumen;
  } catch (e) {
    if (mio !== estado.seq) return;
    estado.filas = [];
    estado.resumen = null;
    mostrar(errEl, e.message, "error");
  }
  pintarResumen();
  pintarTabla();
}

// ── resumen de la tarjeta al que entra la compra ──────────────────
const fechaLegible = (iso) => iso.split("-").reverse().join("/");

function pintarResumen() {
  const r = estado.resumen, bloque = $("#resumen-cierre");
  bloque.hidden = !r && !estado.cierreManual; // con un cierre a mano inválido queda visible para corregirlo
  if (bloque.hidden) return;
  $("#cierre-resumen").value = estado.cierreManual || r?.cierre || "";
  $("#btn-cierre-auto").hidden = !estado.cierreManual;
  $("#resumen-texto").textContent = r
    ? `Entra en el resumen que cierra el ${fechaLegible(r.cierre)} y la primera cuota se paga el ${fechaLegible(r.primer_pago)}` +
      (r.manual ? " (cierre indicado a mano)." : ". Si el cierre real de este mes fue otro, cambialo acá.")
    : "No se pudo calcular con ese cierre: revisá la fecha o volvé al cálculo automático.";
}

function cambiarCierreManual(valor) {
  estado.cierreManual = valor;
  alCambiarForm();
}

function olvidarCierreManual() {
  estado.cierreManual = "";
}

// ── tabla editable ────────────────────────────────────────────────
function celdaInput(tipo, valor, alCambiar, extra = {}) {
  const td = document.createElement("td");
  const inp = Object.assign(document.createElement("input"), { type: tipo, value: valor, ...extra });
  inp.addEventListener("input", () => { alCambiar(inp.value); });
  td.append(inp);
  return td;
}

function pintarTabla() {
  const tabla = $("#tabla"), cuerpo = $("tbody", tabla);
  const hay = estado.filas.length > 0;
  tabla.hidden = !hay;
  $("#vacio").hidden = hay;
  cuerpo.replaceChildren();
  const t = tarjetaActual();
  const paso = t && t.decimales > 0 ? String(1 / 10 ** t.decimales) : "1";
  estado.filas.forEach((f) => {
    const tr = document.createElement("tr");
    const n = document.createElement("td");
    n.textContent = `${f.n}/${estado.filas.length}`;
    tr.append(
      n,
      celdaInput("date", f.fecha, (v) => { f.fecha = v; marcarEditado(); }),
      celdaInput("number", f.monto, (v) => { f.monto = v; marcarEditado(); actualizarSuma(); }, { step: paso, min: "0" }),
      celdaInput("text", f.descripcion, (v) => { f.descripcion = v; marcarEditado(); }, { maxLength: 255 }),
    );
    cuerpo.append(tr);
  });
  actualizarSuma();
  actualizarImpacto();
  $("#btn-revisar").disabled = !hay;
}

function marcarEditado() {
  estado.editado = true;
  actualizarImpacto();
}

// ── impacto en las cuotas de los próximos meses ───────────────────
async function cargarProyeccion() {
  try {
    estado.proy = await api(`/api/proyeccion?meses=${MESES_IMPACTO}&desde=${hoyISO()}`);
  } catch {
    estado.proy = null; // el aviso es opcional: sin proyección simplemente no se muestra
  }
  actualizarImpacto();
}

function actualizarImpacto() {
  const panel = $("#impacto"), t = tarjetaActual(), p = estado.proy;
  const { filas, tope, fuera, aTexto } = impactoCuotas(estado.filas, t, p, hoyISO());
  panel.hidden = !t || filas.length === 0;
  if (panel.hidden) return;

  const pico = filas.reduce((a, f) => (f.total > a.total ? f : a));
  const primera = filas[0];

  $("#impacto-resumen").textContent =
    `Con esta compra, en ${nombreMes(primera.mes)} pagás ${t.moneda} ${aTexto(primera.total)} en cuotas` +
    (primera.previo ? ` (antes ${aTexto(primera.previo)})` : "") +
    (pico !== primera ? `. El mes más cargado sería ${nombreMes(pico.mes)}: ${t.moneda} ${aTexto(pico.total)}.` : ".");

  const aviso = $("#impacto-tope"), pasados = filas.filter((f) => f.sobre);
  aviso.hidden = !tope;
  if (tope) {
    aviso.className = "msg " + (pasados.length ? "warn" : "ok");
    aviso.textContent = pasados.length
      ? `Pasás del tope de ${t.moneda} ${aTexto(tope)} en: ` +
        pasados.map((f) => `${nombreMes(f.mes)} (+${aTexto(f.sobre)})`).join(", ") + ". Podés cargarla igual."
      : `Con esta compra no pasás el tope de ${t.moneda} ${aTexto(tope)} en ninguno de estos meses.`;
  }

  const cuerpo = $("#tabla-impacto tbody");
  cuerpo.replaceChildren(...filas.map((f) => {
    const tr = document.createElement("tr");
    tr.className = f.sobre ? "sobre" : f === pico && filas.length > 1 ? "pico" : "";
    [nombreMes(f.mes), aTexto(f.previo), aTexto(f.nuevo), aTexto(f.total)].forEach((txt, i) => {
      const td = document.createElement("td");
      td.textContent = txt;
      if (i) td.className = "num";
      tr.append(td);
    });
    return tr;
  }));

  const mas = $("#impacto-mas");
  mas.hidden = fuera === 0;
  mas.textContent = `La compra tiene cuotas en ${fuera} mes(es) más allá de los próximos ${MESES_IMPACTO}.`;
}

function actualizarSuma() {
  const dec = tarjetaActual()?.decimales ?? 2;
  const factor = 10 ** dec;
  const suma = estado.filas.reduce((a, f) => a + Math.round((Number(f.monto) || 0) * factor), 0);
  const total = Math.round((Number(campos.monto.value) || 0) * factor);
  $("#suma").textContent = (suma / factor).toFixed(dec);
  const dif = $("#diferencia");
  if (suma === total) {
    dif.textContent = "✓ coincide con el total";
    dif.className = "ok-text";
  } else {
    dif.textContent = `⚠ difiere del total en ${((suma - total) / factor).toFixed(dec)}`;
    dif.className = "warn-text";
  }
}

// ── confirmación y carga ──────────────────────────────────────────
function armarPayload() {
  const d = estado.datos;
  const resolver = (campo, lista, que) => {
    const id = idPorNombre(lista, campos[campo].value);
    if (id === undefined) throw new Error(`${que} «${campos[campo].value}» no existe en Firefly III`);
    return id;
  };
  const filas = estado.filas;
  for (const f of filas) {
    if (!f.fecha) throw new Error(`Cuota ${f.n}: falta la fecha`);
    if (!(Number(f.monto) > 0)) throw new Error(`Cuota ${f.n}: el monto debe ser mayor a 0`);
    if (!f.descripcion.trim()) throw new Error(`Cuota ${f.n}: falta la descripción`);
  }
  return {
    batch_id: estado.batchId,
    descripcion: campos.descripcion.value.trim(),
    cuenta_id: campos.tarjeta.value,
    categoria_id: resolver("categoria", d.categorias, "La categoría"),
    presupuesto_id: resolver("presupuesto", d.presupuestos, "El presupuesto"),
    destino_id: resolver("destino", d.destinos, "La cuenta destino"),
    fecha_compra: campos.fecha.value,
    cierre: parseInt(campos.cierre.value, 10),
    pago: parseInt(campos.pago.value, 10),
    cuotas: filas.map((f) => ({ n: f.n, fecha: f.fecha, monto: String(f.monto), descripcion: f.descripcion.trim() })),
  };
}

// Avisa si ya hay una compra parecida (no bloquea: se puede cargar igual). Sin respuesta, simplemente no avisa.
async function avisarSiHayParecida() {
  const aviso = $("#aviso-duplicada"), t = tarjetaActual();
  aviso.hidden = true;
  try {
    const q = new URLSearchParams({ cuenta_id: t.id, descripcion: campos.descripcion.value.trim(),
      total: campos.monto.value.trim(), fecha_compra: campos.fecha.value });
    const { parecidas } = await api(`/api/parecidas?${q}`);
    if (!parecidas.length) return;
    const lista = parecidas.slice(0, 3).map((c) => `${c.descripcion}, ${fechaLegible(c.fecha_compra)}, ${c.moneda} ${formatoMonto(c.total)}`);
    const enlace = Object.assign(document.createElement("a"), { href: "/compras", textContent: "Ver historial" });
    aviso.replaceChildren(`Ya cargaste algo parecido: ${lista.join(" · ")}. Podés cargarla igual. `, enlace);
    aviso.hidden = false;
  } catch { /* el aviso es opcional */ }
}

async function abrirConfirmacion() {
  const errEl = $("#error-form");
  try {
    armarPayload();
  } catch (e) {
    mostrar(errEl, e.message, "error");
    return;
  }
  mostrar(errEl, "", "");
  await avisarSiHayParecida();
  const t = tarjetaActual();
  const dl = $("#resumen");
  const items = [
    ["Descripción", campos.descripcion.value.trim()],
    ["Tarjeta", `${t.nombre} (${t.moneda})`],
    ["Categoría", campos.categoria.value.trim() || "—"],
    ["Presupuesto", campos.presupuesto.value.trim() || "—"],
    ["Cuenta destino", campos.destino.value.trim() || "—"],
    ["Fecha de compra", campos.fecha.value],
    ["Total", `${t.moneda} ${campos.monto.value}`],
  ];
  dl.replaceChildren();
  for (const [k, v] of items) {
    const dt = document.createElement("dt"), dd = document.createElement("dd");
    dt.textContent = k;
    dd.textContent = v;
    dl.append(dt, dd);
  }
  const cuerpo = $("#tabla-resumen tbody");
  cuerpo.replaceChildren();
  for (const f of estado.filas) {
    const tr = document.createElement("tr");
    for (const txt of [`${f.n}/${estado.filas.length}`, f.fecha, `${t.moneda} ${f.monto}`, f.descripcion]) {
      const td = document.createElement("td");
      td.textContent = txt;
      tr.append(td);
    }
    tr.dataset.n = f.n;
    cuerpo.append(tr);
  }
  mostrar($("#resultado"), "", "");
  $("#btn-confirmar").hidden = false;
  $("#btn-confirmar").disabled = false;
  $("#btn-confirmar").textContent = "Cargar en Firefly III";
  $("#btn-cancelar").hidden = false;
  $("#btn-otra").hidden = true;
  $("#dlg-confirmar").showModal();
}

async function confirmarCarga() {
  const btn = $("#btn-confirmar"), res = $("#resultado");
  let payload;
  try { payload = armarPayload(); } catch (e) { mostrar(res, e.message, "error"); return; }
  btn.disabled = true;
  mostrar(res, "Creando transacciones…", "");
  try {
    const r = await api("/api/cargar", { method: "POST", body: payload });
    for (const x of r.resultados) {
      const tr = $(`#tabla-resumen tr[data-n="${x.n}"]`);
      if (tr) tr.classList.add(x.ok ? "fila-ok" : "fila-error");
      if (tr && !x.ok) tr.title = x.error;
    }
    if (r.errores === 0) {
      mostrar(res, `✓ ${r.total} cuota(s) en Firefly III.`, "ok");
      btn.hidden = true;
      $("#btn-cancelar").hidden = true;
      $("#btn-otra").hidden = false;
      estado.batchId = uuid();
      limpiarForm(); // evita recargar la misma compra si se cierra el diálogo con Esc
      cargarDatos(true); // refresca cierre/pago guardados
    } else {
      const primera = r.resultados.find((x) => !x.ok);
      mostrar(res, `${r.creadas} creadas, ${r.errores} con error (${primera.error}). Reintentar solo carga las que faltan.`, "error");
      btn.disabled = false;
      btn.textContent = "Reintentar las que faltan";
    }
  } catch (e) {
    mostrar(res, e.message, "error");
    btn.disabled = false;
  }
}

function limpiarForm() {
  for (const k of ["categoria", "presupuesto", "destino", "descripcion", "cuotas", "monto"]) campos[k].value = "";
  campos.fecha.value = hoyISO();
  estado.filas = [];
  estado.resumen = null;
  estado.editado = false;
  olvidarCierreManual();
  pintarResumen();
  pintarTabla();
}

function nuevaCompra() {
  $("#dlg-confirmar").close();
  campos.descripcion.focus();
}

// ── eventos ───────────────────────────────────────────────────────
campos.tarjeta.addEventListener("change", alElegirTarjeta);
for (const k of ["descripcion", "cuotas", "monto", "fecha", "cierre", "pago"]) {
  // cambiar la fecha de compra o los días de la tarjeta invalida un cierre indicado a mano
  if (["fecha", "cierre", "pago"].includes(k)) campos[k].addEventListener("input", olvidarCierreManual);
  campos[k].addEventListener("input", alCambiarForm);
}
$("#cierre-resumen").addEventListener("change", (e) => cambiarCierreManual(e.target.value));
$("#btn-cierre-auto").addEventListener("click", () => { olvidarCierreManual(); alCambiarForm(); });
$("#btn-recalcular").addEventListener("click", recalcular);
$("#btn-revisar").addEventListener("click", abrirConfirmacion);
$("#btn-cancelar").addEventListener("click", () => $("#dlg-confirmar").close());
$("#btn-confirmar").addEventListener("click", confirmarCarga);
$("#btn-otra").addEventListener("click", nuevaCompra);
$("#form").addEventListener("submit", (ev) => ev.preventDefault());

cargarDatos();
