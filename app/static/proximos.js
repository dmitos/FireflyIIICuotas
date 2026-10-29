"use strict";

// Próximos pagos: cuándo vence la próxima cuota de cada tarjeta y cuánto se paga en los próximos días.
const selDias = $("#prox-dias");
try { selDias.value = localStorage.getItem("prox-dias") || "7"; } catch { /* sin almacenamiento */ }

function fechaISO(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function cuandoEs(iso, hoy) {
  const dias = Math.round((new Date(iso + "T00:00") - new Date(hoy + "T00:00")) / 86400000);
  const fecha = new Date(iso + "T00:00").toLocaleDateString("es", { weekday: "long", day: "numeric", month: "long" });
  const cuando = dias === 0 ? "hoy" : dias === 1 ? "mañana" : `en ${dias} días`;
  return { texto: `${fecha} (${cuando})`, dias };
}

async function cargarProximos() {
  const hoy = fechaISO(new Date()), dias = Number(selDias.value) || 7;
  let r;
  try {
    r = await api(`/api/proximos?dias=${dias}&desde=${hoy}`);
  } catch {
    $("#proximos").hidden = true;  // es solo un aviso: si falla, no estorba
    return;
  }
  const panel = $("#proximos");
  panel.hidden = r.tarjetas.length === 0;
  if (panel.hidden) return;

  const monedas = Object.entries(r.ventana);
  $("#prox-resumen").textContent = monedas.length
    ? `En los próximos ${dias} días vencen ` + monedas.map(([m, v]) =>
        `${v.cantidad} ${v.cantidad === 1 ? "cuota" : "cuotas"} por ${m} ${formatoMonto(v.total)}`).join(" y ") + "."
    : `No vence ninguna cuota en los próximos ${dias} días.`;

  $("#prox-lista").replaceChildren(...r.tarjetas.map((t) => {
    const { texto, dias: faltan } = cuandoEs(t.fecha, hoy);
    const det = document.createElement("details");
    det.className = "prox-fila" + (faltan <= dias ? " pronto" : "");
    const sum = document.createElement("summary");
    const nombre = document.createElement("strong");
    nombre.textContent = t.nombre;
    const cuando = document.createElement("span");
    cuando.textContent = `Próximo pago: ${texto}`;
    const monto = document.createElement("span");
    monto.className = "prox-monto";
    monto.textContent = `${t.moneda} ${formatoMonto(t.total)}`;
    sum.append(nombre, cuando, monto);
    const ul = document.createElement("ul");
    ul.className = "prox-cuotas";
    for (const c of t.cuotas) {
      const li = document.createElement("li");
      li.textContent = `${c.descripcion} · cuota ${c.n}/${c.n_cuotas} · ${t.moneda} ${formatoMonto(c.monto)}`;
      ul.append(li);
    }
    det.append(sum, ul);
    return det;
  }));
}

selDias.addEventListener("change", () => {
  try { localStorage.setItem("prox-dias", selDias.value); } catch { /* sin almacenamiento */ }
  cargarProximos();
});
cargarProximos();
