import logging
from urllib.parse import urlencode

from django import forms
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

from calificaciones import auditoria
from calificaciones.alertas import MENSAJE_COMENTARIO, RESOLUCIONES, ErrorResolucion, resolver_alerta
from calificaciones.forms import clase_estado, texto_estado
from calificaciones.models import Alerta
from calificaciones.permisos import puede_ver
from calificaciones.vistas_mantenedor import calificaciones_visibles

logger = logging.getLogger(__name__)

ESTADO_ALERTA_POR_DEFECTO = "ABIERTA"
MAX_ALERTAS = 200
AVISOS_ALERTAS = {
    "validada": "Alerta validada.",
    "corregida": "Alerta marcada como corregida.",
}
ERRORES_ALERTAS = {
    "comentario": "El comentario es obligatorio para resolver la alerta.",
    "resuelta": "La alerta ya fue resuelta.",
    "accion": "Acción no válida.",
    "auditoria": auditoria.MENSAJE_ERROR_AUDITORIA,
}


class FiltrosIngreso(forms.Form):
    instrumento = forms.CharField(label="Instrumento", required=False, max_length=50)
    ejercicio = forms.ChoiceField(label="Ejercicio", required=False)

    def __init__(self, datos, registros):
        super().__init__(datos)
        ejercicios = sorted(set(registros.values_list("ejercicio", flat=True)), reverse=True)
        self.fields["ejercicio"].choices = [("", "Todos")] + [(str(valor), str(valor)) for valor in ejercicios]


class FiltrosAlertas(forms.Form):
    """Filtros de alertas. Las corredoras salen de las alertas visibles."""

    instrumento = forms.CharField(label="Instrumento", required=False, max_length=50)
    corredora = forms.ChoiceField(label="Corredora", required=False)
    estado = forms.ChoiceField(label="Estado", required=False, choices=[("", "Todos"), *Alerta.ESTADOS])

    def __init__(self, datos, alertas):
        super().__init__(datos)
        corredoras = (
            alertas.order_by("calificacion__corredora__razon_social")
            .values_list("calificacion__corredora_id", "calificacion__corredora__razon_social")
            .distinct()
        )
        self.fields["corredora"].choices = [("", "Todas")] + [(str(pk), nombre) for pk, nombre in corredoras]

    def filtrar(self, alertas):
        datos = self.cleaned_data
        instrumento = datos["instrumento"].strip()
        if instrumento:
            alertas = alertas.filter(calificacion__instrumento__icontains=instrumento)
        if datos["corredora"]:
            alertas = alertas.filter(calificacion__corredora_id=datos["corredora"])
        if datos["estado"]:
            alertas = alertas.filter(estado=datos["estado"])
        return alertas


@require_safe
def calculo(request):
    """Acceso al ingreso de montos y cálculo de factores (RF-21, RF-22).

    Lista las calificaciones visibles para elegir una y abrir su formulario
    en la sección de montos, donde está el botón Calcular. No calcula ni
    guarda nada por sí misma.
    """
    visibles = calificaciones_visibles(request.usuario)
    formulario = FiltrosIngreso(request.GET, visibles)
    registros = []
    if formulario.is_valid():
        instrumento = formulario.cleaned_data["instrumento"].strip()
        ejercicio = formulario.cleaned_data["ejercicio"]
        consulta = visibles
        if instrumento:
            consulta = consulta.filter(instrumento__icontains=instrumento)
        if ejercicio:
            consulta = consulta.filter(ejercicio=ejercicio)
        registros = list(
            consulta.select_related("corredora")
            .order_by("-ejercicio", "corredora__razon_social", "instrumento", "secuencia", "origen")[:200]
        )
        for registro in registros:
            registro.estado_texto = texto_estado(registro.estado)
            registro.estado_clase = clase_estado(registro.estado)
    return render(request, "portal/calculo.html", {"formulario": formulario, "registros": registros})


def alertas_visibles(usuario):
    """Alertas de las calificaciones que el usuario puede ver (RF-49)."""
    return Alerta.objects.filter(calificacion__in=calificaciones_visibles(usuario))


@require_safe
def alertas(request):
    """Alertas por variación de factores (RF-49, RF-50).

    Por defecto muestra las ABIERTAS. Validar o marcar Corregida se hace por
    POST en alerta_resolver; resolver las alertas no cambia el estado de la
    calificación (lo decide el Analista editándola).
    """
    usuario = request.usuario
    visibles = alertas_visibles(usuario)
    datos = request.GET.copy()
    if "estado" not in datos:
        datos["estado"] = ESTADO_ALERTA_POR_DEFECTO
    formulario = FiltrosAlertas(datos, visibles)
    registros = []
    total = 0
    if formulario.is_valid():
        consulta = formulario.filtrar(visibles)
        total = consulta.count()
        registros = list(
            consulta.select_related("calificacion__corredora", "resuelta_por")
            .order_by("-creado_en", "-pk")[:MAX_ALERTAS]
        )
        for alerta in registros:
            alerta.desviacion_porcentaje = alerta.desviacion * 100
    return render(request, "portal/alertas.html", {
        "formulario": formulario,
        "registros": registros,
        "total": total,
        "limite": MAX_ALERTAS,
        "puede_resolver": puede_ver(usuario.rol, "alerta_resolver"),
        "aviso": AVISOS_ALERTAS.get(request.GET.get("aviso")),
        "error": ERRORES_ALERTAS.get(request.GET.get("error")),
    })


@require_POST
def alerta_resolver(request, pk):
    """Valida o marca Corregida una alerta con comentario obligatorio (RF-50)."""
    usuario = request.usuario
    alerta = get_object_or_404(alertas_visibles(usuario), pk=pk)
    accion = request.POST.get("accion")
    if accion not in RESOLUCIONES:
        return _volver_a_alertas("error", "accion")
    try:
        resolver_alerta(alerta.pk, accion, request.POST.get("comentario"), usuario)
    except ErrorResolucion as error:
        return _volver_a_alertas("error", "comentario" if str(error) == MENSAJE_COMENTARIO else "resuelta")
    except auditoria.ErrorAuditoria as error:
        logger.error("Falló la bitácora al resolver la alerta id=%s: error=%s", alerta.pk, auditoria.tipo_error(error))
        return _volver_a_alertas("error", "auditoria")
    return _volver_a_alertas("aviso", RESOLUCIONES[accion].lower())


def _volver_a_alertas(parametro, valor):
    return redirect(f"{reverse('alertas')}?{urlencode({parametro: valor})}")
