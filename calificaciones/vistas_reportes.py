"""Reportes tributarios: selección, generación, historial y descarga (RF-44 a RF-46).

El middleware RequiereSesion ya revisó el rol contra PERMISOS:
- reportes (ver historial): ADMIN, ANALISTA, AUDITOR.
- reporte_generar: ADMIN, ANALISTA.
- reporte_descargar: ADMIN, ANALISTA, AUDITOR y CORREDOR; el Corredor solo
  descarga los de su corredora (403 y registro si pide uno ajeno).
"""
import logging
from urllib.parse import urlencode

from django import forms
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

from cargas import almacenamiento

from . import auditoria, reportes
from .models import ReporteTributario
from .permisos import puede_ver, registrar_acceso_denegado
from .vistas_mantenedor import calificaciones_visibles

logger = logging.getLogger(__name__)

LIMITE_HISTORIAL = 100
RESULTADOS = {
    "sin_elegibles": ("review", reportes.MENSAJE_SIN_ELEGIBLES),
    "error_bitacora": ("error", "No se pudo registrar la generación en la bitácora. No se guardó el reporte."),
    "error_descarga": ("error", "No se pudo obtener el archivo del reporte. Intenta nuevamente."),
}


class SeleccionReporte(forms.Form):
    tipo = forms.ChoiceField(label="Reporte", choices=reportes.TIPOS.items())
    periodo = forms.TypedChoiceField(label="Período anual", coerce=int)
    formato = forms.ChoiceField(label="Formato", choices=reportes.FORMATOS.items(), initial=reportes.FORMATO_CSV)

    def __init__(self, datos, usuario):
        super().__init__(datos)
        periodos = sorted(set(calificaciones_visibles(usuario).values_list("ejercicio", flat=True)), reverse=True)
        self.fields["periodo"].choices = [(str(valor), str(valor)) for valor in periodos]


def _resultado(request):
    codigo = request.GET.get("resultado")
    if codigo == "generado":
        completados = request.GET.get("completados", "0")
        fallidos = request.GET.get("fallidos", "0")
        clase = "success" if fallidos == "0" else "error"
        texto = f"Reportes generados: {completados}."
        if fallidos != "0":
            texto += f" Reportes fallidos: {fallidos} (revisa el detalle en el historial)."
        return clase, texto
    return RESULTADOS.get(codigo)


@require_safe
def reportes_pantalla(request):
    usuario = request.usuario
    formulario = SeleccionReporte(request.GET if "tipo" in request.GET else None, usuario)
    seleccion = None
    historial = reportes.reportes_visibles(usuario)
    if formulario.is_bound and formulario.is_valid():
        datos = formulario.cleaned_data
        elegibles = reportes.calificaciones_elegibles(usuario, datos["periodo"])
        corredoras = sorted(
            set(elegibles.values_list("corredora__razon_social", flat=True))
        )
        seleccion = {
            "tipo": datos["tipo"],
            "documento": reportes.TIPOS[datos["tipo"]],
            "periodo": datos["periodo"],
            "formato": datos["formato"],
            "cantidad": elegibles.count(),
            "corredoras": corredoras,
        }
        historial = historial.filter(tipo=datos["tipo"], periodo=datos["periodo"])
    return render(request, "portal/reportes.html", {
        "formulario": formulario,
        "seleccion": seleccion,
        "historial": historial.order_by("-fecha_generacion", "-pk")[:LIMITE_HISTORIAL],
        "puede_generar": puede_ver(usuario.rol, "reporte_generar"),
        "resultado": _resultado(request),
    })


@require_POST
def reporte_generar(request):
    usuario = request.usuario
    formulario = SeleccionReporte(request.POST, usuario)
    if not formulario.is_valid():
        return render(request, "portal/reportes.html", {
            "formulario": formulario,
            "seleccion": None,
            "historial": reportes.reportes_visibles(usuario).order_by("-fecha_generacion", "-pk")[:LIMITE_HISTORIAL],
            "puede_generar": True,
            "resultado": None,
        }, status=400)
    datos = formulario.cleaned_data
    parametros = {"tipo": datos["tipo"], "periodo": datos["periodo"], "formato": datos["formato"]}
    try:
        resultado = reportes.generar_reportes(usuario, datos["tipo"], datos["periodo"], datos["formato"])
    except auditoria.ErrorAuditoria:
        logger.exception("Falló la bitácora al generar reporte (usuario_id=%s)", usuario.pk)
        parametros["resultado"] = "error_bitacora"
    else:
        if resultado.aviso:
            parametros["resultado"] = "sin_elegibles"
        else:
            parametros.update({
                "resultado": "generado",
                "completados": len(resultado.completados),
                "fallidos": len(resultado.fallidos),
            })
    return redirect(f"{reverse('reportes')}?{urlencode(parametros)}")


@require_safe
def reporte_descargar(request, pk):
    usuario = request.usuario
    reporte = get_object_or_404(ReporteTributario.objects.select_related("corredora"), pk=pk)
    if not reportes.puede_ver_reporte(usuario, reporte):
        registrar_acceso_denegado(request, usuario, "reporte_descargar")
        raise PermissionDenied
    if reporte.estado_archivo != "COMPLETADO" or not reporte.ruta_storage:
        raise Http404
    try:
        contenido = reportes.leer_reporte(reporte)
    except almacenamiento.ErrorAlmacenamiento:
        logger.exception("No se pudo descargar el reporte id=%s", reporte.pk)
        return redirect(f"{reverse('reportes')}?resultado=error_descarga")
    nombre = f"{reporte.tipo}_{reporte.periodo}_{reporte.corredora.rut}_{reporte.pk}.csv"
    respuesta = HttpResponse(contenido, content_type="text/csv; charset=utf-8")
    respuesta["Content-Disposition"] = f'attachment; filename="{nombre}"'
    respuesta["X-Content-Type-Options"] = "nosniff"
    return respuesta
