"""Carga masiva CSV: prevalidación (RF-27, RF-28) y confirmación (RF-29 a RF-33).

El middleware RequiereSesion ya revisó el rol y dejó el usuario vigente en
request.usuario. La corredora del lote sale siempre de ese usuario (RF-32).
"""
import logging

from django.http import Http404
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from calificaciones import auditoria
from calificaciones.models import ArchivoImportacion

from . import almacenamiento, importacion
from .csv_carga import CAMPOS_REFERENCIA, Prevalidacion, prevalidar_csv

logger = logging.getLogger(__name__)


def _render(request, **contexto):
    contexto.setdefault("resultado", None)
    contexto["campos"] = CAMPOS_REFERENCIA
    contexto["obligatorias"] = importacion.COLUMNAS_OBLIGATORIAS
    return render(request, "cargas/carga.html", contexto)


@never_cache
@require_http_methods(["GET", "POST"])
def prevalidar_carga(request):
    if request.method != "POST":
        return _render(request)

    archivos = request.FILES.getlist("archivo")
    if len(archivos) != 1:
        return _render(request, resultado=Prevalidacion(error_archivo="Selecciona un solo archivo CSV."))

    resultado = prevalidar_csv(archivos[0])
    contexto = {"resultado": resultado}
    if not resultado.tiene_errores:
        usuario = request.usuario
        archivos[0].seek(0)
        contenido = archivos[0].read()
        analisis = importacion.analizar_lote(contenido, usuario.corredora_id)
        contexto["analisis"] = analisis
        if not analisis.tiene_errores:
            if importacion.archivo_ya_cargado(usuario.corredora_id, importacion.calcular_sha256(contenido)):
                contexto["aviso_error"] = importacion.MENSAJE_YA_CARGADO
            else:
                try:
                    contexto["archivo_pendiente"] = importacion.preparar_archivo(contenido, usuario)
                except almacenamiento.ErrorAlmacenamiento as error:
                    contexto["aviso_error"] = str(error)
    return _render(request, **contexto)


@never_cache
@require_POST
def confirmar_carga(request):
    usuario = request.usuario
    try:
        archivo_id = int(request.POST.get("archivo_id", ""))
    except ValueError:
        raise Http404
    # Solo archivos de la corredora del usuario: otro corredor recibe 404.
    archivo = ArchivoImportacion.objects.filter(pk=archivo_id, corredora_id=usuario.corredora_id).first()
    if archivo is None:
        logger.warning(
            "Confirmación de carga rechazada: usuario_id=%s archivo_id=%s", usuario.pk, archivo_id,
        )
        raise Http404

    contexto = {}
    try:
        contexto["importacion"] = importacion.importar_archivo(archivo, usuario)
    except almacenamiento.ErrorAlmacenamiento as error:
        contexto["aviso_error"] = str(error)
    except auditoria.ErrorAuditoria as error:
        logger.error("Falló la bitácora en la carga masiva: archivo_id=%s error=%s", archivo.pk, auditoria.tipo_error(error))
        contexto["aviso_error"] = importacion.MENSAJE_BITACORA
    return _render(request, **contexto)
