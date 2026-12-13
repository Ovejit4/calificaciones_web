// «Mercado» e «Instrumento»: desplegables dependientes (select nativos, sin dependencias).
// Los datos salen del catálogo de demostración que entrega el servidor; la validación
// real se hace en Django (calificaciones/forms.py).
(function () {
  "use strict";
  var datos = document.getElementById("datos-catalogo-instrumento");
  var instrumento = document.querySelector("[data-catalogo-instrumento]");
  var mercado = document.getElementById("id_mercado");
  var ayuda = document.getElementById("ayuda-instrumento");
  if (!datos || !instrumento || !mercado) return;
  var catalogos = JSON.parse(datos.textContent);
  var textoBase = ayuda ? ayuda.textContent : "";

  function opcion(valor, texto) {
    var o = document.createElement("option");
    o.value = valor;
    o.textContent = texto;
    return o;
  }

  // Al cambiar de mercado se limpia el instrumento y se pide elegir uno nuevo.
  function alCambiarMercado() {
    var lista = catalogos[mercado.value] || [];
    instrumento.textContent = "";
    instrumento.appendChild(opcion("", "Selecciona un instrumento"));
    lista.forEach(function (op) { instrumento.appendChild(opcion(op.codigo, op.texto)); });
    instrumento.value = "";
    instrumento.disabled = !lista.length;
    if (ayuda) {
      ayuda.textContent = lista.length ? "Elige un instrumento de este mercado." : textoBase;
    }
  }
  mercado.addEventListener("change", alCambiarMercado);
})();
