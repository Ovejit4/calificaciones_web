"""Pantalla de respaldos y respaldo programado (RF-54 a RF-57).

La lógica vive en respaldos.py. Solo el Administrador entra a las pantallas
(PERMISOS en permisos.py). El endpoint respaldo_programado es público para el
middleware porque lo llama Vercel Cron, pero exige la cabecera
Authorization: Bearer <CRON_SECRET>.
"""
import hmac
import logging
import os

from django import forms
from django.core.paginator import Paginator
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from . import respaldos
from .models import Respaldo

logger = logging.getLogger(__name__)

POR_PAGINA = 20
PALABRA_CONFIRMACION = "RESTAURAR"
MENSAJE_CONFIRMACION = f"Escriba {PALABRA_CONFIRMACION} para confirmar la restauración."

AVISOS = {
    "creado": "Respaldo completado.",
    "reintentado": "Reintento completado: el respaldo quedó completado.",
    "restaurado": "Se restauró el último respaldo completado.",
}
ERRORES = {
    "fallido": "El respaldo falló. Se registró en la bitácora y se avisó a soporte; puede reintentarlo.",
    "no_fallido": "Solo se pueden reintentar respaldos fallidos.",
}


class FiltrosRespaldos(forms.Form):
    estado = forms.ChoiceField(label="Estado", required=False, choices=[("", "Todos"), *Respaldo.ESTADOS])


class ConfirmarRestauracion(forms.Form):
    confirmacion = forms.CharField(label=f"Escriba {PALABRA_CONFIRMACION}", max_length=20)

    def clean_confirmacion(self):
        valor = self.cleaned_data["confirmacion"].strip()
        if valor != PALABRA_CONFIRMACION:
            raise forms.ValidationError(MENSAJE_CONFIRMACION)
        return valor


def _con_parametro(clave, valor):
    return redirect(f"{reverse('respaldos')}?{clave}={valor}")


@require_safe
def respaldos_pantalla(request):
    formulario = FiltrosRespaldos(request.GET)
    pagina = None
    if formulario.is_valid():
        consulta = Respaldo.objects.select_related("solicitado_por").order_by("-fecha", "-pk")
        if formulario.cleaned_data["estado"]:
            consulta = consulta.filter(estado=formulario.cleaned_data["estado"])
        pagina = Paginator(consulta, POR_PAGINA).get_page(request.GET.get("pagina"))
        for respaldo in pagina:
            respaldo.tamano_texto = respaldos.tamano_legible(respaldo.tamano_bytes)
    filtros = request.GET.copy()
    for clave in ("pagina", "aviso", "error"):
        filtros.pop(clave, None)
    return render(request, "portal/respaldos.html", {
        "formulario": formulario,
        "pagina": pagina,
        "filtros": filtros.urlencode(),
        "ultimo": respaldos.ultimo_completado(),
        "proximo": respaldos.proximo_programado(),
        "aviso": AVISOS.get(request.GET.get("aviso")),
        "error": ERRORES.get(request.GET.get("error")),
    })


@require_POST
def respaldo_crear(request):
    respaldo = respaldos.ejecutar_respaldo("MANUAL", usuario=request.usuario)
    if respaldo.estado == "COMPLETADO":
        return _con_parametro("aviso", "creado")
    return _con_parametro("error", "fallido")


@require_POST
def respaldo_reintentar(request, pk):
    respaldo = get_object_or_404(Respaldo, pk=pk)
    if respaldo.estado != "FALLIDO":
        return _con_parametro("error", "no_fallido")
    respaldo = respaldos.ejecutar_respaldo(respaldo.tipo, usuario=request.usuario, respaldo=respaldo)
    if respaldo.estado == "COMPLETADO":
        return _con_parametro("aviso", "reintentado")
    return _con_parametro("error", "fallido")


@require_http_methods(["GET", "HEAD", "POST"])
def respaldo_restaurar(request):
    ultimo = respaldos.ultimo_completado()
    error = None
    if request.method == "POST":
        formulario = ConfirmarRestauracion(request.POST)
        if formulario.is_valid():
            try:
                respaldos.restaurar_ultimo(request.usuario)
            except respaldos.ErrorRestauracion as falla:
                error = str(falla)
            else:
                return _con_parametro("aviso", "restaurado")
    else:
        formulario = ConfirmarRestauracion()
    respuesta = render(request, "portal/respaldo_restaurar.html", {
        "formulario": formulario, "ultimo": ultimo, "error": error,
    })
    if request.method == "POST":
        respuesta.status_code = 400
    return respuesta


def _cron_autorizado(request):
    secreto = os.environ.get("CRON_SECRET", "")
    cabecera = request.headers.get("Authorization", "")
    if not cabecera:
        return 401
    if not secreto:
        logger.error("Respaldo programado rechazado: falta la variable CRON_SECRET")
        return 403
    esperado = f"Bearer {secreto}"
    if not hmac.compare_digest(cabecera.encode("utf-8"), esperado.encode("utf-8")):
        logger.warning("Respaldo programado rechazado: secreto incorrecto, ip=%s", request.META.get("REMOTE_ADDR"))
        return 403
    return None


@require_safe
def respaldo_programado(request):
    """Respaldo diario a la medianoche (RF-54, HU-09), llamado por Vercel Cron.

    Vercel lo llama a las 03 y 04 UTC (vercel.json); solo a la hora 00 de
    America/Santiago y si aún no hay un programado completado ese día se
    genera el respaldo. En otro caso responde 200 con estado "omitido".
    """
    rechazo = _cron_autorizado(request)
    if rechazo is not None:
        return HttpResponse("No autorizado", status=rechazo, content_type="text/plain; charset=utf-8")
    if request.method == "HEAD":
        return HttpResponse(status=204)
    motivo = respaldos.motivo_omitir_programado()
    if motivo is not None:
        return JsonResponse({"estado": "omitido", "motivo": motivo})
    respaldo = respaldos.ejecutar_respaldo("PROGRAMADO")
    estado = 200 if respaldo.estado == "COMPLETADO" else 500
    return JsonResponse({"respaldo_id": respaldo.pk, "estado": respaldo.estado}, status=estado)
