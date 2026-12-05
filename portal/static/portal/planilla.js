/* Planilla de montos y factores (solo ayuda de interfaz; el servidor valida).
   - Flechas arriba/abajo y Enter mueven entre filas de la misma columna.
   - Pegar varias líneas (y columnas separadas por tabulador) desde Excel.
   - Total de montos y suma de factores 8 al 16 en vivo.
   - Muestra los valores en formato es-CL (montos "1.250.000", factores
     "0,1520") y, al enviar, los deja como "1250000" / "0,152" para que el
     servidor (coma o punto decimal, sin miles) los acepte.
   - "Guardar calificación" queda desactivado mientras la suma 8-16 > 1
     (el servidor vuelve a validar). */
(function () {
  "use strict";

  var COLUMNAS = ["monto", "factor"];
  var SUMA_DESDE = 8;
  var SUMA_HASTA = 16;
  var ESCALA = 100000000; /* 8 decimales */

  var formatoMonto = new Intl.NumberFormat("es-CL", { maximumFractionDigits: 2 });
  var formatoFactor = new Intl.NumberFormat("es-CL", { minimumFractionDigits: 4, maximumFractionDigits: 8 });

  /* Convierte texto con coma decimal y/o puntos de miles a "1234.56".
     Devuelve "" si está vacío y null si no es un número. */
  function normalizar(texto, columna) {
    var valor = String(texto).replace(/[\s $]/g, "");
    if (valor === "") {
      return "";
    }
    var signo = "";
    if (valor.charAt(0) === "-" || valor.charAt(0) === "+") {
      signo = valor.charAt(0) === "-" ? "-" : "";
      valor = valor.slice(1);
    }
    var puntos = (valor.match(/\./g) || []).length;
    var comas = (valor.match(/,/g) || []).length;
    if (puntos && comas) {
      /* El separador que aparece al final es el decimal. */
      if (valor.lastIndexOf(",") > valor.lastIndexOf(".")) {
        valor = valor.replace(/\./g, "").replace(",", ".");
      } else {
        valor = valor.replace(/,/g, "");
      }
    } else if (comas > 1) {
      valor = valor.replace(/,/g, "");
    } else if (comas === 1) {
      valor = valor.replace(",", ".");
    } else if (puntos > 1) {
      valor = valor.replace(/\./g, "");
    } else if (puntos === 1 && columna === "monto" && /^[1-9]\d{0,2}\.\d{3}$/.test(valor)) {
      /* "1.250" en un monto es mil doscientos cincuenta (formato es-CL). */
      valor = valor.replace(".", "");
    }
    if (!/^(\d+\.?\d*|\.\d+)$/.test(valor)) {
      return null;
    }
    return signo + valor;
  }

  /* Texto para enviar: coma decimal, sin separador de miles. */
  function textoCelda(normalizado) {
    return normalizado ? normalizado.replace(".", ",") : normalizado;
  }

  /* Texto para mostrar (es-CL), trabajando sobre el texto para no perder
     precisión: monto "1250000.5" -> "1.250.000,5"; factor "0.152" -> "0,1520". */
  function textoVisible(normalizado, columna) {
    if (!normalizado) {
      return normalizado;
    }
    var signo = normalizado.charAt(0) === "-" ? "-" : "";
    var partes = normalizado.replace("-", "").split(".");
    var entero = (partes[0] || "0").replace(/^0+(?=\d)/, "");
    var decimales = (partes[1] || "").replace(/0+$/, "");
    if (columna === "monto") {
      entero = entero.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
      return signo + entero + (decimales ? "," + decimales : "");
    }
    while (decimales.length < 4) {
      decimales += "0";
    }
    return signo + entero + "," + decimales;
  }

  function formatear(input) {
    var normalizado = normalizar(input.value, input.getAttribute("data-columna"));
    if (normalizado) {
      input.value = textoVisible(normalizado, input.getAttribute("data-columna"));
    }
  }

  function numero(input) {
    var valor = normalizar(input.value, input.getAttribute("data-columna"));
    if (valor === "" || valor === null) {
      return null;
    }
    return Number(valor);
  }

  function iniciar(contenedor) {
    var tabla = contenedor.querySelector(".planilla");
    if (!tabla) {
      return;
    }
    var filas = Array.prototype.slice.call(tabla.tBodies[0].rows);

    function celda(fila, columna) {
      var tr = filas[fila];
      return tr ? tr.querySelector('input[data-columna="' + columna + '"]') : null;
    }

    function editables(columna) {
      return Array.prototype.slice.call(
        tabla.querySelectorAll('tbody input[data-columna="' + columna + '"]:not([disabled]):not([readonly])')
      );
    }

    function mover(input, paso) {
      var columna = input.getAttribute("data-columna");
      var fila = Number(input.getAttribute("data-fila")) + paso;
      while (fila >= 0 && fila < filas.length) {
        var destino = celda(fila, columna);
        if (destino && !destino.disabled && !destino.readOnly) {
          destino.focus();
          destino.select();
          return true;
        }
        fila += paso;
      }
      return false;
    }

    /* ---- Totales en vivo ---- */
    var salidaTotal = contenedor.querySelector("[data-total-montos]");
    var salidaPie = contenedor.querySelector("[data-suma-pie]");
    var indicador = contenedor.querySelector("[data-suma-factores]");
    var valorSuma = contenedor.querySelector("[data-suma-valor]");
    var barra = contenedor.querySelector("[data-suma-barra]");
    var mensaje = contenedor.querySelector("[data-suma-mensaje]");
    var guardar = contenedor.querySelector("[data-guardar]");
    var aviso = document.createElement("p");
    aviso.className = "sr-only";
    aviso.setAttribute("aria-live", "polite");
    contenedor.appendChild(aviso);
    var estadoAnterior = null;

    function actualizar() {
      var totalCentavos = 0;
      editables("monto").forEach(function (input) {
        var valor = numero(input);
        if (valor !== null && isFinite(valor)) {
          totalCentavos += Math.round(valor * 100);
        }
      });
      if (salidaTotal) {
        salidaTotal.textContent = formatoMonto.format(totalCentavos / 100);
      }

      var sumaUnidades = 0;
      var hayFactores = false;
      for (var n = SUMA_DESDE; n <= SUMA_HASTA; n += 1) {
        var input = tabla.querySelector('input[name="factor_' + n + '"]');
        var valor = input ? numero(input) : null;
        if (valor !== null && isFinite(valor)) {
          hayFactores = true;
          sumaUnidades += Math.round(valor * ESCALA);
        }
      }
      var suma = sumaUnidades / ESCALA;
      var texto = formatoFactor.format(suma);
      var estado = !hayFactores ? "vacio" : (sumaUnidades > ESCALA ? "excede" : "ok");
      if (salidaPie) {
        salidaPie.textContent = texto;
      }
      if (indicador) {
        indicador.setAttribute("data-estado", estado);
        valorSuma.textContent = texto;
        barra.style.width = Math.min(Math.max(suma, 0), 1) * 100 + "%";
        if (estado === "vacio") {
          mensaje.textContent = "Ingresa los factores para ver la suma.";
        } else if (estado === "ok") {
          mensaje.textContent = texto + " ≤ 1,00. Puedes guardar.";
        } else {
          mensaje.textContent = texto + " > 1,00. La suma de los factores tributarios del 8 al 16 no puede exceder el 100% (1.00)";
        }
      }
      if (guardar) {
        guardar.disabled = estado === "excede";
        guardar.setAttribute("aria-disabled", estado === "excede" ? "true" : "false");
      }
      if (estadoAnterior !== null && estado !== estadoAnterior && estado !== "vacio") {
        aviso.textContent = mensaje ? mensaje.textContent : "";
      }
      estadoAnterior = estado;
    }

    /* ---- Teclado ---- */
    tabla.addEventListener("keydown", function (evento) {
      var input = evento.target;
      if (!input.matches || !input.matches("input.planilla-input")) {
        return;
      }
      if (evento.altKey || evento.ctrlKey || evento.metaKey) {
        return;
      }
      if (evento.key === "ArrowDown" || (evento.key === "Enter" && !evento.shiftKey)) {
        evento.preventDefault(); /* Enter no envía el formulario: baja una fila. */
        mover(input, 1);
      } else if (evento.key === "ArrowUp" || (evento.key === "Enter" && evento.shiftKey)) {
        evento.preventDefault();
        mover(input, -1);
      }
    });

    /* ---- Pegar desde Excel ---- */
    tabla.addEventListener("paste", function (evento) {
      var input = evento.target;
      if (!input.matches || !input.matches("input.planilla-input")) {
        return;
      }
      var datos = (evento.clipboardData || window.clipboardData);
      var texto = datos ? datos.getData("text") : "";
      if (!texto) {
        return;
      }
      var lineas = texto.replace(/\r\n?/g, "\n").replace(/\n+$/, "").split("\n");
      var columnaInicial = COLUMNAS.indexOf(input.getAttribute("data-columna"));
      var esMultiple = lineas.length > 1 || lineas[0].indexOf("\t") !== -1;
      evento.preventDefault();

      var filaInicial = Number(input.getAttribute("data-fila"));
      var invalidos = 0;
      lineas.forEach(function (linea, desplazamiento) {
        var valores = esMultiple ? linea.split("\t") : [linea];
        valores.forEach(function (valor, indice) {
          var columna = COLUMNAS[columnaInicial + indice];
          var destino = columna ? celda(filaInicial + desplazamiento, columna) : null;
          if (!destino || destino.disabled || destino.readOnly) {
            return;
          }
          var normalizado = normalizar(valor, columna);
          if (normalizado === null) {
            destino.value = valor.trim();
            invalidos += 1;
          } else {
            destino.value = textoVisible(normalizado, columna);
          }
        });
      });
      if (invalidos) {
        aviso.textContent = invalidos === 1
          ? "Un valor pegado no es un número; revísalo antes de guardar."
          : invalidos + " valores pegados no son números; revísalos antes de guardar.";
      }
      actualizar();
    });

    /* Al salir de una celda, la deja en formato es-CL ("1250000" -> "1.250.000"). */
    tabla.addEventListener("change", function (evento) {
      var input = evento.target;
      if (!input.matches || !input.matches("input.planilla-input")) {
        return;
      }
      formatear(input);
      actualizar();
    });

    /* Al enviar: sin puntos de miles y con coma decimal ("1.250.000" -> "1250000"). */
    var formulario = contenedor.closest("form");
    if (formulario) {
      formulario.addEventListener("submit", function () {
        Array.prototype.forEach.call(tabla.querySelectorAll("input.planilla-input:not([disabled])"), function (input) {
          var normalizado = normalizar(input.value, input.getAttribute("data-columna"));
          if (normalizado) {
            input.value = textoCelda(normalizado);
          }
        });
      });
    }

    /* Valores iniciales del servidor ("1250000.00", "0.15200000") en es-CL. */
    Array.prototype.forEach.call(tabla.querySelectorAll("input.planilla-input"), formatear);

    tabla.addEventListener("input", actualizar);

    var limpiar = contenedor.querySelector("[data-limpiar-montos]");
    if (limpiar) {
      limpiar.addEventListener("click", function () {
        var montos = editables("monto");
        montos.forEach(function (input) {
          input.value = "";
        });
        actualizar();
        aviso.textContent = "Montos borrados. Los cambios no se guardan hasta que presiones Guardar.";
        if (montos.length) {
          montos[0].focus();
        }
      });
    }

    actualizar();
  }

  function arrancar() {
    Array.prototype.forEach.call(document.querySelectorAll("[data-planilla]"), iniciar);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", arrancar);
  } else {
    arrancar();
  }
})();
