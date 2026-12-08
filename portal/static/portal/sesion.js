// Al cumplirse el tiempo sin uso, recarga la página para que el servidor
// muestre el aviso "Sesión expirada". La marca se comparte entre pestañas.
(function () {
  var segundos = Number(document.currentScript.dataset.expira);
  var CLAVE = 'nuam-ultima-carga';
  var cargada = Date.now();
  localStorage.setItem(CLAVE, cargada);

  function revisar() {
    var ultima = Math.max(cargada, Number(localStorage.getItem(CLAVE)) || 0);
    if (Date.now() - ultima > (segundos + 2) * 1000) {
      clearInterval(reloj);
      location.replace(location.href);
    }
  }

  var reloj = setInterval(revisar, 1000);
})();
