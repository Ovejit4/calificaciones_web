// Selector de «Instrumento» con buscador (datalist nativo, sin dependencias).
// Las opciones salen del catálogo explícito de la demo según el mercado elegido.
// La validación real se hace en el servidor (calificaciones/forms.py).
(function () {
  "use strict";
  var datos = document.getElementById("datos-catalogo-instrumento");
  var lista = document.getElementById("catalogo-instrumento");
  var campo = document.querySelector("[data-catalogo-instrumento]");
  var mercado = document.getElementById("id_mercado");
  var ayuda = document.getElementById("ayuda-instrumento");
  if (!datos || !lista || !campo || !mercado) return;
  var catalogos = JSON.parse(datos.textContent);
  var textoBase = ayuda ? ayuda.textContent : "";

  function actualizar() {
    var opciones = catalogos[(mercado.value || "").trim().toLowerCase()] || [];
    lista.textContent = "";
    opciones.forEach(function (op) {
      var o = document.createElement("option");
      o.value = op.codigo;
      o.label = op.nombre;
      o.textContent = op.nombre;
      lista.appendChild(o);
    });
    if (ayuda) {
      ayuda.textContent = opciones.length || !mercado.value
        ? textoBase
        : "Todavía no hay un catálogo habilitado para la demo en este mercado.";
    }
  }
  mercado.addEventListener("change", actualizar);
  mercado.addEventListener("input", actualizar);
  actualizar();
})();
