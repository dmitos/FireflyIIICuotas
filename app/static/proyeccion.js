"use strict";

const msg = $("#msg-proyeccion"), tabla = $("#tabla-proyeccion"), graficos = $("#graficos");
const MESES_MAX = 12;       // se pide siempre este rango: el selector solo recorta, así los colores no cambian
const ALTO = 260, MARGEN = { izq: 44, der: 8, arriba: 12, abajo: 34 };
const SVG = "http://www.w3.org/2000/svg";
let proy = null;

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
function colorDe(p) {
  const ids = p.tarjetas.map((t) => t.id).sort((a, b) => Number(a) - Number(b));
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
    const { paso, tope } = escalaNice(Math.max(...datos.map((d) => d.total)));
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

function pintar() {
  const p = recortar(proy, Number($("#meses").value));
  const hay = p.tarjetas.length > 0;
  tabla.hidden = !hay;
  $("#detalle").hidden = !hay;
  $("#vacio-proyeccion").hidden = hay;
  graficos.replaceChildren();
  if (!hay) return;
  const color = colorDe(proy);
  graficos.append(...p.monedas.map((mo) => graficoMoneda(p, mo, color)));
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
  pintar();
}

$("#meses").addEventListener("change", pintar);
cargar();
