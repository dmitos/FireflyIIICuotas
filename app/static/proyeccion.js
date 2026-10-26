"use strict";

const msg = $("#msg-proyeccion"), tabla = $("#tabla-proyeccion");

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

function nombreMes(ym) {
  const [a, m] = ym.split("-").map(Number);
  const t = new Date(a, m - 1, 1).toLocaleDateString("es", { month: "long", year: "numeric" });
  return t.charAt(0).toUpperCase() + t.slice(1);
}

function formato(monto) {
  const dec = (monto.split(".")[1] || "").length;
  return Number(monto).toLocaleString("es-UY", { minimumFractionDigits: dec, maximumFractionDigits: dec });
}

function pintar(p) {
  const hay = p.tarjetas.length > 0;
  tabla.hidden = !hay;
  $("#vacio-proyeccion").hidden = hay;
  if (!hay) return;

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
      tr.append(el("td", v ? formato(v) : "--", v ? "num" : "num vacio"));
    }
    for (const mo of p.monedas) {
      const v = p.totales[mes][mo];
      tr.append(el("td", v ? formato(v) : "--", v ? "num total" : "num vacio"));
    }
    cuerpo.append(tr);
  }
  tabla.replaceChildren(thead, cuerpo);
}

async function cargar() {
  mostrar(msg, "", "");
  try {
    pintar(await api(`/api/proyeccion?meses=${$("#meses").value}&desde=${hoyISO()}`));
  } catch (e) {
    mostrar(msg, e.message, "error");
  }
}

$("#meses").addEventListener("change", cargar);
cargar();
