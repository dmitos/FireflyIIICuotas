"use strict";

const msg = $("#msg-proyeccion"), tabla = $("#tabla-proyeccion"), graficos = $("#graficos");
const MESES_MAX = 12;       // se pide siempre este rango: el selector solo recorta, así los colores no cambian
const ALTO = 260, MARGEN = { izq: 44, der: 8, arriba: 12, abajo: 34 };
const SVG = "http://www.w3.org/2000/svg";
let proy = null, compras = [], liberacion = null;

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

function svg(tag, attrs = {}) {
  const e = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  return e;
}

// El color sigue a la tarjeta, no a su posición: se asigna por id y no cambia al filtrar.
// Más allá de 8 tarjetas no se inventan tonos: el resto queda en gris (la leyenda y la tabla las distinguen).
function colorDe(ids) {
  ids = [...new Set(ids)].sort((a, b) => Number(a) - Number(b));
  return (id) => {
    const i = ids.indexOf(id);
    return i < 8 ? `var(--serie-${i + 1})` : "var(--serie-otra)";
  };
}

function recortar(p, n) {
  const meses = p.meses.slice(0, n);
  const tarjetas = p.tarjetas.filter((t) => meses.some((m) => p.montos[m][t.id]));
  return { ...p, meses, tarjetas, monedas: [...new Set(tarjetas.map((t) => t.moneda))].sort() };
}

// ── tabla (la versión de datos del gráfico) ───────────────────────
function pintarTabla(p) {
  const cab = el("tr");
  cab.append(el("th", "Mes"));
  for (const t of p.tarjetas) cab.append(el("th", `${t.nombre} (${t.moneda})`, "num"));
  for (const mo of p.monedas) cab.append(el("th", `Total ${mo}`, "num"));
  const thead = el("thead");
  thead.append(cab);

  const cuerpo = el("tbody");
  for (const mes of p.meses) {
    const tr = el("tr");
    tr.append(el("td", nombreMes(mes)));
    for (const t of p.tarjetas) {
      const v = p.montos[mes][t.id];
      tr.append(el("td", v ? formatoMonto(v) : "--", v ? "num" : "num vacio"));
    }
    for (const mo of p.monedas) {
      const v = p.totales[mes][mo];
      tr.append(el("td", v ? formatoMonto(v) : "--", v ? "num total" : "num vacio"));
    }
    cuerpo.append(tr);
  }
  tabla.replaceChildren(thead, cuerpo);
}

// ── gráfico: columnas apiladas por tarjeta, uno por moneda ────────
const decimal = new Intl.NumberFormat("es-UY", { maximumFractionDigits: 1 });
const compacto = {
  format: (v) => (v >= 1e6 ? `${decimal.format(v / 1e6)}M` : v >= 1e3 ? `${decimal.format(v / 1e3)}K` : decimal.format(v)),
};

function escalaNice(max) {
  const paso0 = max / 4;
  const mag = 10 ** Math.floor(Math.log10(paso0));
  const paso = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= paso0);
  return { paso, tope: Math.ceil(max / paso) * paso };
}

function etiquetaMes(ym, i) {
  const [a, m] = ym.split("-").map(Number);
  const corto = new Date(a, m - 1, 1).toLocaleDateString("es", { month: "short" }).replace(".", "");
  return { corto, anio: i === 0 || m === 1 ? String(a) : "" };
}

function rectArriba(x, y, w, h, r) {
  r = Math.min(r, w / 2, h);
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}

function graficoMoneda(p, moneda, color) {
  const tarjetas = p.tarjetas.filter((t) => t.moneda === moneda);
  const datos = p.meses.map((m) => ({
    mes: m,
    partes: tarjetas.map((t) => ({ t, v: Number(p.montos[m][t.id] || 0) })).filter((x) => x.v > 0),
    total: Number(p.totales[m][moneda] || 0),
  }));
  const dec = (p.totales[p.meses.find((m) => p.totales[m][moneda])][moneda].split(".")[1] || "").length;

  const caja = el("section", undefined, "grafico");
  caja.append(el("h2", tarjetas.length === 1 ? `Cuotas por mes · ${tarjetas[0].nombre} (${moneda})` : `Cuotas por mes en ${moneda}`));
  if (tarjetas.length > 1) {
    const leyenda = el("ul", undefined, "leyenda");
    for (const t of tarjetas) {
      const li = el("li");
      const sw = el("span", undefined, "sw");
      sw.style.background = color(t.id);
      li.append(sw, t.nombre);
      leyenda.append(li);
    }
    caja.append(leyenda);
  }
  const lienzo = el("div", undefined, "lienzo");
  const tip = el("div", undefined, "tip");
  tip.hidden = true;
  caja.append(lienzo, tip);

  const dibujar = () => {
    const ancho = Math.max(lienzo.clientWidth, 240);
    const x0 = MARGEN.izq, x1 = ancho - MARGEN.der, y0 = MARGEN.arriba, y1 = ALTO - MARGEN.abajo;
    const limite = Number(p.topes?.[moneda] || 0); // tope mensual de esta moneda (0 = sin tope)
    const { paso, tope } = escalaNice(Math.max(limite, ...datos.map((d) => d.total)));
    const sy = (v) => y1 - (v / tope) * (y1 - y0);
    const slot = (x1 - x0) / datos.length;
    const bw = Math.min(24, slot * 0.7);

    const s = svg("svg", { width: ancho, height: ALTO, role: "img",
      "aria-label": `Cuotas por mes en ${moneda}; los datos están en la tabla de abajo` });
    for (let v = 0; v <= tope + 1e-9; v += paso) {
      s.append(svg("line", { x1: x0, x2: x1, y1: sy(v), y2: sy(v), class: v === 0 ? "eje" : "grilla" }));
      const t = svg("text", { x: x0 - 6, y: sy(v) + 4, "text-anchor": "end", class: "tick" });
      t.textContent = compacto.format(v);
      s.append(t);
    }

    if (limite) {
      s.append(svg("line", { x1: x0, x2: x1, y1: sy(limite), y2: sy(limite), class: "tope" }));
      const et = svg("text", { x: x1, y: sy(limite) - 4, "text-anchor": "end", class: "tope-et" });
      et.textContent = `Tope ${compacto.format(limite)}`;
      s.append(et);
    }

    const pico = datos.reduce((a, d) => (d.total > a.total ? d : a));
    datos.forEach((d, i) => {
      const cx = x0 + slot * (i + 0.5);
      const grupo = svg("g", { tabindex: 0, class: "col",
        "aria-label": `${nombreMes(d.mes)}: ${moneda} ${formatoMonto(d.total.toFixed(dec))}` });
      grupo.append(svg("rect", { x: x0 + slot * i, y: y0, width: slot, height: y1 - y0, class: "hit" }));

      let acumulado = 0;
      d.partes.forEach((par, k) => {
        const abajo = sy(acumulado), arriba = sy(acumulado + par.v);
        const sep = k > 0 && abajo - arriba > 3 ? 2 : 0; // hueco de 2px del color de la superficie entre segmentos
        const h = Math.max(abajo - arriba - sep, 1), y = arriba;
        const ultimo = k === d.partes.length - 1;
        const forma = ultimo
          ? svg("path", { d: rectArriba(cx - bw / 2, y, bw, h, 4) })
          : svg("rect", { x: cx - bw / 2, y, width: bw, height: h });
        forma.setAttribute("fill", color(par.t.id));
        grupo.append(forma);
        acumulado += par.v;
      });

      if (d === pico) {
        const t = svg("text", { x: cx, y: sy(d.total) - 5, "text-anchor": "middle", class: "valor" });
        t.textContent = compacto.format(d.total);
        s.append(t);
      }
      const { corto, anio } = etiquetaMes(d.mes, i);
      const lm = svg("text", { x: cx, y: y1 + 14, "text-anchor": "middle", class: "tick" });
      lm.textContent = corto;
      s.append(lm);
      if (anio) {
        const la = svg("text", { x: cx, y: y1 + 27, "text-anchor": "middle", class: "tick" });
        la.textContent = anio;
        s.append(la);
      }

      const mostrarTip = () => {
        s.querySelectorAll(".col").forEach((g) => g.classList.toggle("activa", g === grupo));
        tip.replaceChildren(el("strong", nombreMes(d.mes)));
        for (const par of d.partes) {
          const fila = el("div", undefined, "tip-fila");
          const llave = el("span", undefined, "llave");
          llave.style.background = color(par.t.id);
          fila.append(llave, el("b", `${moneda} ${formatoMonto(par.v.toFixed(dec))}`), el("span", par.t.nombre));
          tip.append(fila);
        }
        if (d.partes.length > 1) tip.append(el("div", `Total ${moneda} ${formatoMonto(d.total.toFixed(dec))}`, "tip-total"));
        tip.hidden = false;
        const izq = Math.min(Math.max(cx - tip.offsetWidth / 2, 0), ancho - tip.offsetWidth);
        tip.style.left = `${izq}px`;
      };
      const ocultarTip = () => { tip.hidden = true; grupo.classList.remove("activa"); };
      grupo.addEventListener("pointerenter", mostrarTip);
      grupo.addEventListener("pointerleave", ocultarTip);
      grupo.addEventListener("focus", mostrarTip);
      grupo.addEventListener("blur", ocultarTip);
      s.append(grupo);
    });
    lienzo.replaceChildren(s);
  };

  dibujar();
  let anchoPrevio = lienzo.clientWidth;
  new ResizeObserver(() => {
    if (lienzo.clientWidth !== anchoPrevio) { anchoPrevio = lienzo.clientWidth; dibujar(); }
  }).observe(lienzo);
  return caja;
}

// ── Gantt: cuándo termina cada compra ─────────────────────────────
const FILA = 24, BARRA = 12, CAB = 34;

function ganttCompras(p, color) {
  const hoy = hoyISO();
  // lo que tiene Firefly manda: las borradas no se dibujan y las modificadas van en su fecha de allá
  const efectivas = (c) => c.cuotas.filter((q) => q.estado !== "borrada").map((q) => ({ ...q, fecha: q.ff_fecha || q.fecha }));
  const filas = compras
    .map((c) => {
      const cuotas = efectivas(c);
      return {
        c,
        pendientes: cuotas.filter((q) => q.fecha >= hoy),
        fin: cuotas.reduce((a, q) => (q.fecha > a ? q.fecha : a), ""),
      };
    })
    .filter((f) => f.pendientes.some((q) => p.meses.includes(q.fecha.slice(0, 7))))
    .sort((a, b) => a.fin.localeCompare(b.fin) || a.c.descripcion.localeCompare(b.c.descripcion));
  if (!filas.length) return null;

  const caja = el("section", undefined, "grafico");
  caja.append(el("h2", "Cuándo termina cada compra"));
  caja.append(el("p", "Cada casilla es una cuota pendiente en su mes; la línea marca hoy. Las compras que terminan antes quedan arriba.", "hint"));
  const tarjetas = [...new Map(filas.map((f) => [f.c.cuenta_id, f.c.tarjeta])).entries()].sort((a, b) => Number(a[0]) - Number(b[0]));
  if (tarjetas.length > 1) {
    const leyenda = el("ul", undefined, "leyenda");
    for (const [id, nombre] of tarjetas) {
      const li = el("li");
      const sw = el("span", undefined, "sw");
      sw.style.background = color(id);
      li.append(sw, nombre);
      leyenda.append(li);
    }
    caja.append(leyenda);
  }
  const lienzo = el("div", undefined, "lienzo");
  const tip = el("div", undefined, "tip");
  tip.hidden = true;
  caja.append(lienzo, tip);

  const dibujar = () => {
    const ancho = Math.max(lienzo.clientWidth, 280);
    const xEtiq = Math.round(Math.min(170, Math.max(96, ancho * 0.32)));
    const x0 = xEtiq, x1 = ancho - 8, alto = CAB + filas.length * FILA + 6;
    const slot = (x1 - x0) / p.meses.length;
    const maxChars = Math.floor((xEtiq - 8) / 6.4);

    const s = svg("svg", { width: ancho, height: alto, role: "img",
      "aria-label": "Cronograma de cuotas pendientes por compra; los datos están en la tabla" });
    p.meses.forEach((m, i) => {
      const x = x0 + slot * i;
      s.append(svg("line", { x1: x, x2: x, y1: CAB - 6, y2: alto, class: "grilla" }));
      const { corto, anio } = etiquetaMes(m, i);
      const lm = svg("text", { x: x + slot / 2, y: 14, "text-anchor": "middle", class: "tick" });
      lm.textContent = corto;
      s.append(lm);
      if (anio) {
        const la = svg("text", { x: x + slot / 2, y: 27, "text-anchor": "middle", class: "tick" });
        la.textContent = anio;
        s.append(la);
      }
    });
    s.append(svg("line", { x1: x0, x2: x1, y1: CAB - 6, y2: CAB - 6, class: "eje" }));

    filas.forEach((f, r) => {
      const y = CAB + r * FILA;
      const nombre = f.c.descripcion;
      const et = svg("text", { x: 0, y: y + FILA / 2 + 4, class: "gantt-et" });
      et.textContent = nombre.length > maxChars ? nombre.slice(0, maxChars - 1) + "…" : nombre;
      const titulo = svg("title");
      titulo.textContent = nombre;
      et.append(titulo);
      s.append(et);

      const restantes = f.pendientes.length;
      let sigue = false;
      for (const q of f.pendientes) {
        const i = p.meses.indexOf(q.fecha.slice(0, 7));
        if (i < 0) { sigue = true; continue; }
        const x = x0 + slot * i, cx = x + slot / 2;
        const g = svg("g", { tabindex: 0, class: "col",
          "aria-label": `${nombre}: cuota ${q.n}/${f.c.n_cuotas}, ${nombreMes(q.fecha.slice(0, 7))}, ${f.c.moneda} ${formatoMonto(q.monto)}` });
        g.append(svg("rect", { x, y, width: slot, height: FILA, class: "hit" }));
        g.append(svg("rect", { x: x + 1, y: y + (FILA - BARRA) / 2, width: Math.max(slot - 2, 1), height: BARRA, rx: 3,
          fill: color(f.c.cuenta_id) }));

        const mostrar = () => {
          s.querySelectorAll(".col").forEach((o) => o.classList.toggle("activa", o === g));
          tip.replaceChildren(el("strong", nombre));
          const fila = el("div", undefined, "tip-fila");
          const llave = el("span", undefined, "llave");
          llave.style.background = color(f.c.cuenta_id);
          fila.append(llave, el("b", `${f.c.moneda} ${formatoMonto(q.monto)}`),
            el("span", `cuota ${q.n}/${f.c.n_cuotas} · ${nombreMes(q.fecha.slice(0, 7))}`));
          tip.append(fila, el("div", `${f.c.tarjeta} · faltan ${restantes} cuota${restantes === 1 ? "" : "s"} · termina ${nombreMes(f.fin.slice(0, 7))}`, "tip-total"));
          tip.hidden = false;
          tip.style.left = `${Math.min(Math.max(cx - tip.offsetWidth / 2, 0), ancho - tip.offsetWidth)}px`;
          tip.style.top = `${lienzo.offsetTop + y + FILA + 2}px`;
        };
        const ocultar = () => { tip.hidden = true; g.classList.remove("activa"); };
        g.addEventListener("pointerenter", mostrar);
        g.addEventListener("pointerleave", ocultar);
        g.addEventListener("focus", mostrar);
        g.addEventListener("blur", ocultar);
        s.append(g);
      }
      if (sigue) {
        const t = svg("text", { x: x1 - 2, y: y + FILA / 2 + 4, "text-anchor": "end", class: "tick" });
        t.textContent = "›";
        s.append(t);
      }
    });

    const ahora = new Date(), dias = new Date(ahora.getFullYear(), ahora.getMonth() + 1, 0).getDate();
    const xHoy = x0 + slot * ((ahora.getDate() - 1) / dias);
    s.append(svg("line", { x1: xHoy, x2: xHoy, y1: CAB - 6, y2: alto, class: "hoy" }));
    lienzo.replaceChildren(s);
  };

  dibujar();
  let anchoPrevio = lienzo.clientWidth;
  new ResizeObserver(() => {
    if (lienzo.clientWidth !== anchoPrevio) { anchoPrevio = lienzo.clientWidth; dibujar(); }
  }).observe(lienzo);
  return caja;
}

// ── cuándo me libero: fin de cada compra y dinero que se libera ───
function pintarLiberacion(lib) {
  const cont = $("#vista-liberacion");
  cont.replaceChildren();
  if (!lib || !lib.monedas.length) return;
  for (const m of lib.monedas) {
    const caja = el("section", undefined, "grafico");
    caja.append(el("h2", `Cuándo me libero · ${m.moneda}`));
    caja.append(el("p", `Libre de cuotas en ${nombreMes(m.libre)}.`, "lib-titular"));
    if (m.bajo_tope) caja.append(el("p", `Bajás del tope mensual de ${m.moneda} ${formatoMonto(m.tope)} en ${nombreMes(m.bajo_tope)}.`, "hint"));

    const lista = el("ul", undefined, "lib-meses");
    for (const r of m.meses) {
      const li = el("li");
      li.append(el("strong", nombreMes(r.mes)), ` termina${r.compras === 1 ? "" : "n"} ${r.compras} compra${r.compras === 1 ? "" : "s"}: se liberan ${m.moneda} ${formatoMonto(r.libera)} por mes`);
      lista.append(li);
    }
    caja.append(lista);

    cont.append(caja);
  }
}

function pintar() {
  const p = recortar(proy, Number($("#meses").value));
  const hay = p.tarjetas.length > 0;
  tabla.hidden = !hay;
  $("#detalle").hidden = !hay;
  $("#vacio-proyeccion").hidden = hay;
  graficos.replaceChildren();
  $("#vista-compras").replaceChildren();
  if (!hay) return;
  const color = colorDe([...proy.tarjetas.map((t) => t.id), ...compras.map((c) => c.cuenta_id)]);
  graficos.append(...p.monedas.map((mo) => graficoMoneda(p, mo, color)));
  const gantt = ganttCompras(p, color);
  if (gantt) $("#vista-compras").append(gantt);
  pintarTabla(p);
}

async function cargar() {
  mostrar(msg, "", "");
  try {
    proy = await api(`/api/proyeccion?meses=${MESES_MAX}&desde=${hoyISO()}`);
  } catch (e) {
    mostrar(msg, e.message, "error");
    return;
  }
  try {
    compras = (await api("/api/compras")).compras;
  } catch {
    compras = []; // el cronograma es un extra: sin él quedan los gráficos de montos
  }
  try {
    liberacion = await api(`/api/liberacion?desde=${hoyISO()}`);
  } catch {
    liberacion = null; // es informativo: sin esto queda el resto de la pantalla
  }
  pintar();
  pintarLiberacion(liberacion);
}

// una sola vista a la vez: montos por mes, cuándo me libero o compra por compra
const vistas = { mensual: $("#vista-mensual"), liberacion: $("#vista-liberacion"), compras: $("#vista-compras") };
document.querySelectorAll(".pestanas [data-vista]").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".pestanas [data-vista]").forEach((o) => o.setAttribute("aria-selected", String(o === b)));
  for (const [k, v] of Object.entries(vistas)) v.hidden = k !== b.dataset.vista;
}));

$("#meses").addEventListener("change", pintar);
cargar();
