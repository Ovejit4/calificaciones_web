from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .csv_carga import CAMPOS_REFERENCIA, Prevalidacion, prevalidar_csv


@never_cache
@require_http_methods(["GET", "POST"])
def prevalidar_carga(request):
    resultado = None
    if request.method == "POST":
        archivos = request.FILES.getlist("archivo")
        if len(archivos) == 1:
            resultado = prevalidar_csv(archivos[0])
        else:
            resultado = Prevalidacion(error_archivo="Selecciona un solo archivo CSV.")
    return render(request, "cargas/carga.html", {
        "resultado": resultado,
        "campos": CAMPOS_REFERENCIA,
    })
