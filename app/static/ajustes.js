"use strict";

function enviar(formSel, msgSel, hacer) {
  const form = $(formSel), msg = $(msgSel);
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    mostrar(msg, "Procesando…", "");
    try {
      mostrar(msg, await hacer(), "ok");
    } catch (e) {
      mostrar(msg, e.message, "error");
    }
  });
}

enviar("#form-firefly", "#msg-firefly", async () => {
  const r = await api("/api/ajustes/firefly", {
    method: "POST",
    body: { url: $("#ff-url").value, token: $("#ff-token").value },
  });
  $("#ff-token").value = "";
  return `Conexión correcta${r.version ? " (Firefly III " + r.version + ")" : ""}. Datos guardados.`;
});

async function cargarTopes() {
  const lista = $("#topes-lista");
  try {
    const { topes, monedas } = await api("/api/topes");
    if (!monedas.length) {
      lista.replaceChildren(Object.assign(document.createElement("p"), {
        className: "hint", textContent: "Todavía no hay monedas: vinculá Firefly III para ver las de tus tarjetas." }));
      return;
    }
    lista.replaceChildren(...monedas.map((mo) => {
      const label = document.createElement("label");
      label.textContent = `Tope en ${mo} `;
      const input = document.createElement("input");
      Object.assign(input, { type: "number", min: "0", step: "any", inputMode: "decimal",
        value: topes[mo] ?? "", placeholder: "Sin tope" });
      input.dataset.moneda = mo;
      label.append(input);
      return label;
    }));
  } catch (e) {
    lista.replaceChildren(Object.assign(document.createElement("p"), { className: "msg error", textContent: e.message }));
  }
}
cargarTopes();

enviar("#form-topes", "#msg-topes", async () => {
  const topes = {};
  document.querySelectorAll("#topes-lista input").forEach((i) => { topes[i.dataset.moneda] = i.value.trim() || null; });
  if (!Object.keys(topes).length) throw new Error("No hay monedas para guardar");
  await api("/api/topes", { method: "PUT", body: { topes } });
  return "Topes guardados.";
});

enviar("#form-pass", "#msg-pass", async () => {
  await api("/api/ajustes/password", {
    method: "POST",
    body: { actual: $("#pw-actual").value, nueva: $("#pw-nueva").value },
  });
  $("#form-pass").reset();
  return "Contraseña actualizada. Se cerraron tus otras sesiones.";
});

const formUsuario = $("#form-usuario");
if (formUsuario) {
  enviar("#form-usuario", "#msg-usuario", async () => {
    await api("/api/usuarios", {
      method: "POST",
      body: { username: $("#nu-user").value, password: $("#nu-pass").value },
    });
    setTimeout(() => location.reload(), 600);
    return "Usuario creado.";
  });
}

document.querySelectorAll(".borrar-usuario").forEach((btn) => {
  btn.addEventListener("click", async () => {
    if (!confirm(`¿Eliminar al usuario "${btn.dataset.nombre}"? Se borran sus datos guardados.`)) return;
    try {
      await api(`/api/usuarios/${btn.dataset.id}`, { method: "DELETE" });
      location.reload();
    } catch (e) {
      alert(e.message);
    }
  });
});
