"""Reportes tributarios: exportación, historial y descarga (RF-44 a RF-46, HU-07, image25).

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
from django.utils import timezone
from django.views.decorators.http import require_POST, require_safe

from cargas import almacenamiento

from . import auditoria, reportes
from .models import ReporteTributario
from .permisos import MENSAJE_403_REGISTRO, puede_ver, registrar_acceso_denegado
from .validadores import normalizar_rut
from .vistas_mantenedor import calificaciones_visibles

logger = logging.getLogger(__name__)

LIMITE_HISTORIAL = 100
EJERCICIOS_RECIENTES = 6
RESULTADOS = {
    "sin_elegibles": ("review", reportes.MENSAJE_SIN_ELEGIBLES),
    "error_bitacora": ("error", auditoria.MENSAJE_ERROR_AUDITORIA),  # RF-36
    "error_descarga": ("error", "No se pudo obtener el archivo del reporte. Intenta nuevamente."),
}


def periodos_recientes():
    """P3 (HU-07): los últimos EJERCICIOS_RECIENTES ejercicios, del año actual
    -1 hacia atrás. Se ofrecen aunque no tengan datos, para que exportar un
    período vacío muestre MENSAJE_SIN_ELEGIBLES."""
    anterior = timezone.localdate().year - 1
    return range(anterior, anterior - EJERCICIOS_RECIENTES, -1)


class SeleccionReporte(forms.Form):
    """Campos de image25: Reporte, Período anual, RUT inversionista (opcional) y Formato."""

    tipo = forms.ChoiceField(label="Reporte", choices=reportes.TIPOS.items())
    periodo = forms.TypedChoiceField(label="Período anual", coerce=int)
    rut_inversionista = forms.CharField(
        label="RUT inversionista (opcional)", required=False, max_length=12,
        widget=forms.TextInput(attrs={"placeholder": "12.345.678-5", "autocomplete": "off"}),
    )
    formato = forms.ChoiceField(label="Formato", choices=reportes.FORMATOS.items(), initial=reportes.FORMATO_XLSX)

    def __init__(self, datos, usuario, initial=None):
        super().__init__(datos, initial=initial)
        periodos = sorted(set(calificaciones_visibles(usuario).values_list("ejercicio", flat=True)) | set(
            periodos_recientes()
        ), reverse=True)
        self.fields["periodo"].choices = [(str(valor), str(valor)) for valor in periodos]

    def clean_rut_inversionista(self):
        rut = self.cleaned_data["rut_inversionista"].strip()
        return normalizar_rut(rut) if rut else ""


CAMPOS_SELECCION = ("tipo", "periodo", "rut_inversionista", "formato")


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


def _pantalla(request, formulario, status=200):
    usuario = request.usuario
    return render(request, "portal/reportes.html", {
        "formulario": formulario,
        "historial": reportes.reportes_visibles(usuario).order_by("-fecha_generacion", "-pk")[:LIMITE_HISTORIAL],
        "puede_generar": puede_ver(usuario.rol, "reporte_generar"),
        "resultado": None if formulario.is_bound else _resultado(request),
    }, status=status)


@require_safe
def reportes_pantalla(request):
    # La selección anterior (o el enlace desde Declaraciones) solo rellena el
    # formulario; se valida al exportar.
    iniciales = {campo: request.GET[campo] for campo in CAMPOS_SELECCION if request.GET.get(campo)}
    return _pantalla(request, SeleccionReporte(None, request.usuario, initial=iniciales))


@require_POST
def reporte_generar(request):
    """Botón "Exportar": genera el reporte y, si resultó un solo archivo, lo
    descarga de inmediato. Sin elegibles no genera nada y avisa
    MENSAJE_SIN_ELEGIBLES; con varias corredoras deja un archivo por cada
    una en el historial."""
    usuario = request.usuario
    formulario = SeleccionReporte(request.POST, usuario)
    if not formulario.is_valid():
        return _pantalla(request, formulario, status=400)
    datos = formulario.cleaned_data
    parametros = {campo: datos[campo] for campo in CAMPOS_SELECCION if datos[campo]}
    try:
        resultado = reportes.generar_reportes(
            usuario, datos["tipo"], datos["periodo"], datos["formato"], datos["rut_inversionista"],
        )
    except auditoria.ErrorAuditoria as error:
        logger.error("Falló la bitácora al generar reporte (usuario_id=%s): error=%s", usuario.pk, auditoria.tipo_error(error))
        parametros["resultado"] = "error_bitacora"
    else:
        if resultado.aviso:
            parametros["resultado"] = "sin_elegibles"
        elif len(resultado.completados) == 1 and not resultado.fallidos:
            return redirect("reporte_descargar", resultado.completados[0].pk)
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
        raise PermissionDenied(MENSAJE_403_REGISTRO)
    if reporte.estado_archivo != "COMPLETADO" or not reporte.ruta_storage:
        raise Http404
    try:
        contenido = reportes.leer_reporte(reporte)
    except almacenamiento.ErrorAlmacenamiento:
        # Traza conservada: ErrorAlmacenamiento tiene mensaje fijo y envuelve un
        # error de red/HTTP de Supabase Storage; no lleva datos tributarios.
        logger.exception("No se pudo descargar el reporte id=%s", reporte.pk)
        return redirect(f"{reverse('reportes')}?resultado=error_descarga")
    nombre = f"{reporte.tipo}_{reporte.periodo}_{reporte.corredora.rut}_{reporte.pk}.{reportes.extension(reporte.formato)}"
    tipo_contenido = reportes.tipo_mime(reporte.formato)
    if tipo_contenido == reportes.MIME_CSV:
        tipo_contenido += "; charset=utf-8"
    respuesta = HttpResponse(contenido, content_type=tipo_contenido)
    respuesta["Content-Disposition"] = f'attachment; filename="{nombre}"'
    respuesta["X-Content-Type-Options"] = "nosniff"
    return respuesta
