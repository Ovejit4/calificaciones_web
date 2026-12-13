/* Botón de modo oscuro con el mecanismo nativo de Bootstrap 5.3
   (atributo data-bs-theme en <html>). El tema inicial lo fija el script en
   línea del <head> (sin parpadeo); aquí se sincroniza el botón y se guarda la
   preferencia en localStorage ("nuam-tema" = "oscuro" | "claro"). */
(function () {
  "use strict";

  var CLAVE = "nuam-tema";
  var raiz = document.documentElement;

  function oscuroActivo() {
    return raiz.getAttribute("data-bs-theme") === "dark";
  }

  function sincronizar(boton) {
    var oscuro = oscuroActivo();
    var texto = oscuro ? "Activar modo claro" : "Activar modo oscuro";
    boton.setAttribute("aria-pressed", oscuro ? "true" : "false");
    boton.setAttribute("title", texto);
    var etiqueta = boton.querySelector(".boton-tema-texto");
    if (etiqueta) {
      etiqueta.textContent = texto;
    }
  }

  function aplicar(oscuro) {
    raiz.setAttribute("data-bs-theme", oscuro ? "dark" : "light");
    try {
      window.localStorage.setItem(CLAVE, oscuro ? "oscuro" : "claro");
    } catch (error) {
      /* Sin almacenamiento disponible: el tema dura solo esta página. */
    }
  }

  function iniciar() {
    var botones = document.querySelectorAll("[data-boton-tema]");
    Array.prototype.forEach.call(botones, function (boton) {
      sincronizar(boton);
      boton.addEventListener("click", function () {
        aplicar(!oscuroActivo());
        Array.prototype.forEach.call(botones, sincronizar);
      });
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", iniciar);
  } else {
    iniciar();
  }
})();
