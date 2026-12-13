// El enlace del correo trae el token en el fragmento (#access_token=...).
// Se pasa al formulario y se borra de la barra de direcciones.
(function () {
  "use strict";
  document.addEventListener("DOMContentLoaded", function () {
    var campo = document.getElementById("token");
    var aviso = document.getElementById("enlace-invalido");
    var datos = new URLSearchParams(window.location.hash.slice(1));
    if (window.location.hash) {
      window.history.replaceState(null, "", window.location.pathname);
    }
    if (datos.get("access_token")) {
      campo.value = datos.get("access_token");
    }
    if (!campo.value) {
      aviso.hidden = false;
      campo.form.querySelector("button[type=submit]").disabled = true;
    }
  });
})();
