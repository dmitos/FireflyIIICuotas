"use strict";

// Tarjetas físicas: agrupan las cuentas de Firefly de una misma tarjeta y guardan su límite y cómo lo consume.
(() => {
  const MODOS = { total: "Todas las cuotas", cuota: "Solo una cuota" };
  const dlg = $("#dlg-tarjeta"), msg = $("#msg-limites"), msgDlg = $("#msg-tarjeta");
  let datos = { tarjetas: [], sin_agrupar: [] }, editando = null;

  const hoy = () => {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  };
  const legible = (iso) => iso.split("-").reverse().join("/");
  const nodo = (tag, texto, clase) => {
    const e = document.createElement(tag);
    if (texto !== undefined) e.textContent = texto;
    if (clase) e.className = clase;
    return e;
  };
  const accion = (texto, alClick, clase = "link") => {
    const b = Object.assign(nodo("button", texto, clase), { type: "button" });
    b.addEventListener("click", alClick);
    return b;
  };

  function pintar() {
    const cont = $("#lista-limites");
    if (!datos.tarjetas.length) {
      cont.replaceChildren(nodo("p", "Todavía no agrupaste ninguna tarjeta.", "hint"));
    } else {
      cont.replaceChildren(...datos.tarjetas.map((t) => {
        const ficha = nodo("div", undefined, "ficha-deuda");
        const v = t.vigente, d = t.disponible;
        const cifra = nodo("div", d ? `Disponible ≈ UYU ${formatoMonto(d.disponible)}` : v ? `Límite UYU ${formatoMonto(v.monto)}` : "Sin límite vigente",
          `cifra ${d && Number(d.disponible) < 0 ? "warn-text" : ""}`);
        const detalle = nodo("ul");
        detalle.append(nodo("li", t.cuentas.map((c) => c.moneda ? `${c.nombre} (${c.moneda})` : c.nombre).join(" + ")));
        if (d) {
          detalle.append(
            nodo("li", `Límite UYU ${formatoMonto(d.limite)} · consume ${MODOS[d.modo].toLowerCase()}`),
            nodo("li", `− Deuda de los resúmenes: ${formatoMonto(d.deuda)}`),
            nodo("li", `− Cuotas por vencer (${d.modo === "total" ? "todas" : "la próxima de cada compra"}): ${formatoMonto(d.cuotas)}`),
            nodo("li", d.ajuste ? `− Ajuste con el banco (${legible(d.ajuste.fecha)}): ${formatoMonto(d.ajuste.monto)}` : "Sin calibrar con el banco: puede haber consumo que la app no ve"),
          );
          if (d.falta_tipo_cambio) detalle.append(nodo("li", "Falta el tipo de cambio: los dólares no están sumados", "warn-text"));
          else if (d.tipo_cambio) detalle.append(nodo("li", `Dólar a ${formatoMonto(d.tipo_cambio)} (${d.tipo_cambio_origen === "manual" ? "indicado a mano" : "de tu último pago en dólares"})`));
        } else if (v) {
          detalle.append(nodo("li", `Consume: ${MODOS[v.modo].toLowerCase()} · desde ${legible(v.desde)}`));
        } else {
          detalle.append(nodo("li", "Cargá un límite con su fecha"));
        }
        if (t.limites.length > 1) {
          detalle.append(nodo("li", `Historial: ${t.limites.map((l) => `${legible(l.desde)} ${formatoMonto(l.monto)}`).join(" · ")}`));
        }
        const acciones = nodo("div", undefined, "acciones-ficha");
        if (d) acciones.append(accion("Calibrar con el banco", () => abrirCalibrar(t)));
        acciones.append(accion("Editar / nuevo límite", () => abrir(t)), accion("Borrar", () => borrar(t)));
        ficha.append(nodo("strong", t.nombre), cifra, detalle, acciones);
        return ficha;
      }));
    }
    $("#l-nueva").disabled = !datos.sin_agrupar.length;
    $("#l-nueva").title = datos.sin_agrupar.length ? "" : "Todas tus cuentas ya están agrupadas";
  }

  async function cargar() {
    try {
      datos = await api(`/api/limites?hoy=${hoy()}`);
      pintar();
    } catch (e) {
      mostrar(msg, e.message, "error");
    }
  }

  function abrir(tarjeta) {
    editando = tarjeta;
    const propias = tarjeta ? tarjeta.cuentas : [];
    const ofrecidas = [...propias.map((c) => ({ ...c, marcada: true })), ...datos.sin_agrupar.map((c) => ({ ...c, marcada: false }))];
    $("#t-titulo").textContent = tarjeta ? `Editar ${tarjeta.nombre}` : "Agregar tarjeta";
    $("#t-nombre").value = tarjeta ? tarjeta.nombre : "";
    $("#t-cuentas").replaceChildren(...ofrecidas.map((c) => {
      const label = nodo("label", undefined, "inline");
      const check = Object.assign(document.createElement("input"), { type: "checkbox", value: c.id, checked: c.marcada });
      label.append(check, `${c.nombre}${c.moneda ? ` (${c.moneda})` : ""}`);
      return label;
    }));
    const v = tarjeta?.vigente;
    $("#t-monto").value = v ? v.monto : "";
    $("#t-modo").value = v ? v.modo : "total";
    $("#t-desde").value = hoy();
    mostrar(msgDlg, "", "");
    dlg.showModal();
    $("#t-nombre").focus();
  }

  async function guardar(ev) {
    ev.preventDefault();
    const cuentas = [...document.querySelectorAll("#t-cuentas input:checked")].map((i) => i.value);
    if (!cuentas.length) { mostrar(msgDlg, "Marcá al menos una cuenta de Firefly III.", "error"); return; }
    try {
      await api("/api/limites", { method: "PUT", body: {
        tarjeta_id: editando ? editando.tarjeta_id : null, nombre: $("#t-nombre").value.trim(), cuentas,
        monto: $("#t-monto").value.trim(), modo: $("#t-modo").value, desde: $("#t-desde").value } });
    } catch (e) {
      mostrar(msgDlg, e.message, "error");
      return;
    }
    dlg.close();
    mostrar(msg, "✓ Tarjeta guardada.", "ok");
    cargar();
  }

  async function borrar(t) {
    if (!confirm(`¿Borrar la tarjeta «${t.nombre}» y su historial de límites? No se toca nada en Firefly III.`)) return;
    try {
      await api(`/api/limites/${t.tarjeta_id}`, { method: "DELETE" });
    } catch (e) {
      mostrar(msg, e.message, "error");
      return;
    }
    mostrar(msg, "✓ Tarjeta borrada.", "ok");
    cargar();
  }

  // El banco puede consumir límite que la app no ve (intereses, cargos, compras no cargadas): se guarda la diferencia.
  const dlgCal = $("#dlg-calibrar"), msgCal = $("#msg-calibrar");
  let calibrando = null;

  function abrirCalibrar(t) {
    calibrando = t;
    $("#c-titulo").textContent = `Calibrar ${t.nombre} con el banco`;
    $("#c-banco").value = "";
    $("#c-tc").value = t.disponible.tipo_cambio || "";
    mostrar(msgCal, "", "");
    dlgCal.showModal();
    $("#c-banco").focus();
  }

  async function calibrar(ev) {
    ev.preventDefault();
    try {
      const r = await api(`/api/limites/${calibrando.tarjeta_id}/calibrar`, { method: "PUT", body: {
        disponible_banco: $("#c-banco").value.trim(), tipo_cambio: $("#c-tc").value.trim() || null, hoy: hoy() } });
      dlgCal.close();
      mostrar(msg, `✓ Calibrado: la app suma ${formatoMonto(r.ajuste)} de consumo que no ve.`, "ok");
      cargar();
    } catch (e) {
      mostrar(msgCal, e.message, "error");
    }
  }

  $("#c-cancelar").addEventListener("click", () => dlgCal.close());
  $("#form-calibrar").addEventListener("submit", calibrar);
  $("#l-nueva").addEventListener("click", () => abrir(null));
  $("#t-cancelar").addEventListener("click", () => dlg.close());
  $("#form-tarjeta").addEventListener("submit", guardar);
  cargar();
})();
