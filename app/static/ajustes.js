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
