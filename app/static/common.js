"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
// crypto.randomUUID solo existe en contextos seguros (HTTPS/localhost); getRandomValues sí.
function uuid() {
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}
const csrfToken = () => (document.querySelector('meta[name="csrf"]') || {}).content || "";

async function api(path, { method = "GET", body } = {}) {
  const opts = { method, headers: { "X-CSRF-Token": csrfToken() }, credentials: "same-origin" };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let resp;
  try {
    resp = await fetch(path, opts);
  } catch {
    throw new Error("No se pudo comunicar con el servidor");
  }
  if (resp.status === 401) {
    location.href = "/login";
    throw new Error("Sesión vencida");
  }
  let data = {};
  try { data = await resp.json(); } catch { /* sin cuerpo */ }
  if (!resp.ok) throw new Error(data.detail || `Error ${resp.status}`);
  return data;
}

function nombreMes(ym) {
  const [a, m] = ym.split("-").map(Number);
  const t = new Date(a, m - 1, 1).toLocaleDateString("es", { month: "long", year: "numeric" });
  return t.charAt(0).toUpperCase() + t.slice(1);
}

function formatoMonto(monto) {
  const dec = (String(monto).split(".")[1] || "").length;
  return Number(monto).toLocaleString("es-UY", { minimumFractionDigits: dec, maximumFractionDigits: dec });
}

/**
 * Cómo cambia lo que se paga cada mes al agregar estas cuotas ({fecha, monto}) a las ya cargadas.
 * `p` es /api/proyeccion; las cuotas anteriores a `hoy` no cuentan. El tope es por moneda de la tarjeta `t`.
 */
function impactoCuotas(cuotas, t, p, hoy) {
  const dec = t?.decimales ?? 2, factor = 10 ** dec;
  const aTexto = (unidades) => formatoMonto((unidades / factor).toFixed(dec));
  const nuevas = {};
  for (const f of cuotas) {
    const monto = Math.round((Number(f.monto) || 0) * factor);
    if (!f.fecha || f.fecha < hoy || monto <= 0) continue;
    const mes = f.fecha.slice(0, 7);
    nuevas[mes] = (nuevas[mes] || 0) + monto;
  }
  const tope = p?.topes?.[t?.moneda] ? Math.round(Number(p.topes[t.moneda]) * factor) : 0;
  const meses = p ? p.meses.filter((m) => nuevas[m]) : [];
  const filas = meses.map((m) => {
    // el tope es por moneda: "ya a pagar" suma todas las tarjetas de esa moneda
    const previo = Math.round(Number(p.totales[m][t.moneda] || 0) * factor);
    const total = previo + nuevas[m];
    return { mes: m, previo, nuevo: nuevas[m], total, sobre: tope && total > tope ? total - tope : 0 };
  });
  const fuera = Object.keys(nuevas).filter((m) => !p?.meses.includes(m)).length;
  return { filas, tope, fuera, aTexto };
}

function mostrar(el, texto, tipo) {
  el.textContent = texto;
  el.className = "msg " + (tipo || "");
  el.hidden = !texto;
}

const btnLogout = $("#btn-logout");
if (btnLogout) {
  btnLogout.addEventListener("click", async () => {
    try { await api("/api/logout", { method: "POST" }); } finally { location.href = "/login"; }
  });
}

const menuUsuario = $(".menu");
if (menuUsuario) {
  document.addEventListener("click", (e) => { if (!menuUsuario.contains(e.target)) menuUsuario.open = false; });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") menuUsuario.open = false; });
}
