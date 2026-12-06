// Botón "ojo" para mostrar u ocultar la contraseña en la pantalla de acceso.
// Sin JavaScript el botón queda oculto (atributo hidden) y el campo funciona igual.
(function () {
  "use strict";
  document.addEventListener("DOMContentLoaded", function () {
    var boton = document.querySelector(".boton-ver-contrasena");
    var campo = document.getElementById("contrasena");
    if (!boton || !campo) {
      return;
    }
    var ojo = boton.querySelector(".icono-ojo");
    var tachado = boton.querySelector(".icono-ojo-tachado");
    boton.hidden = false;
    boton.addEventListener("click", function () {
      var mostrar = campo.type === "password";
      campo.type = mostrar ? "text" : "password";
      var texto = mostrar ? "Ocultar contraseña" : "Mostrar contraseña";
      boton.setAttribute("aria-pressed", mostrar ? "true" : "false");
      boton.setAttribute("aria-label", texto);
      boton.title = texto;
      ojo.hidden = mostrar;
      tachado.hidden = !mostrar;
      campo.focus();
    });
    // Al enviar el formulario la contraseña vuelve a quedar oculta.
    campo.form.addEventListener("submit", function () {
      campo.type = "password";
    });
  });
})();
