"""Consulta y exportación de la bitácora de auditoría (RF-39, RF-40).

Administrador y Auditor filtran por rango de fechas (inclusivo), acción y
nombre o ID de usuario. El resultado se pagina de a 50 y se puede exportar a
CSV con los mismos filtros: esa exportación es el reporte de auditoría del
Auditor, que además ve en pantalla el resumen de eventos por acción.
"""
import csv
import json

from django import forms
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_safe

from . import auditoria
from .models import BitacoraAuditoria

POR_PAGINA = 50
MENSAJE_RANGO = "La fecha final no puede ser anterior a la inicial"
COLUMNAS_CSV = [
    "id", "fecha_hora", "usuario_id", "usuario", "accion", "origen",
    "calificacion_id", "valor_anterior", "valor_nuevo",
]


class FiltrosBitacora(forms.Form):
    desde = forms.DateField(label="Desde", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    hasta = forms.DateField(label="Hasta", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    accion = forms.ChoiceField(label="Acción", required=False)
    usuario = forms.CharField(label="Nombre o ID de usuario", required=False, max_length=80)

    def __init__(self, datos):
        super().__init__(datos)
        registradas = set(BitacoraAuditoria.objects.values_list("accion", flat=True).distinct())
        acciones = list(auditoria.ACCIONES) + sorted(registradas - set(auditoria.ACCIONES))
        self.fields["accion"].choices = [("", "Todas")] + [(accion, accion) for accion in acciones]

    def clean(self):
        campos = super().clean()
        desde, hasta = campos.get("desde"), campos.get("hasta")
        if desde and hasta and hasta < desde:
            self.add_error("hasta", MENSAJE_RANGO)
        return campos

    def filtrar(self, eventos):
        datos = self.cleaned_data
        # __date usa la zona horaria del proyecto: el rango incluye ambos días completos.
        if datos["desde"]:
            eventos = eventos.filter(fecha_hora__date__gte=datos["desde"])
        if datos["hasta"]:
            eventos = eventos.filter(fecha_hora__date__lte=datos["hasta"])
        if datos["accion"]:
            eventos = eventos.filter(accion=datos["accion"])
        usuario = datos["usuario"].strip()
        if usuario:
            condicion = Q(usuario__nombre__icontains=usuario)
            if usuario.isdigit():
                condicion |= Q(usuario_id=int(usuario))
            eventos = eventos.filter(condicion)
        return eventos


def _eventos_filtrados(request):
    formulario = FiltrosBitacora(request.GET)
    if not formulario.is_valid():
        return formulario, None
    eventos = formulario.filtrar(BitacoraAuditoria.objects.select_related("usuario"))
    return formulario, eventos.order_by("-fecha_hora", "-pk")


def _json(valor):
    return "" if valor is None else json.dumps(valor, ensure_ascii=False, sort_keys=True)


@require_safe
def bitacora(request):
    formulario, eventos = _eventos_filtrados(request)
    pagina = None
    resumen = []
    total = 0
    if eventos is not None:
        pagina = Paginator(eventos, POR_PAGINA).get_page(request.GET.get("pagina"))
        for evento in pagina:
            evento.anterior_texto = _json(evento.valor_anterior)
            evento.nuevo_texto = _json(evento.valor_nuevo)
        resumen = list(eventos.order_by().values("accion").annotate(total=Count("pk")).order_by("-total", "accion"))
        total = pagina.paginator.count
    filtros = request.GET.copy()
    filtros.pop("pagina", None)
    return render(request, "portal/bitacora.html", {
        "formulario": formulario,
        "pagina": pagina,
        "resumen": resumen,
        "total": total,
        "filtros": filtros.urlencode(),
    })


def _celda(valor):
    """Evita que una hoja de cálculo interprete el texto como fórmula."""
    texto = "" if valor is None else str(valor)
    if texto[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + texto
    return texto


@require_safe
def bitacora_exportar(request):
    formulario, eventos = _eventos_filtrados(request)
    if eventos is None:
        respuesta = render(request, "portal/bitacora.html", {
            "formulario": formulario, "pagina": None, "resumen": [], "total": 0, "filtros": "",
        })
        respuesta.status_code = 400
        return respuesta
    nombre = f"reporte_auditoria_{timezone.localtime():%Y%m%d_%H%M}.csv"
    respuesta = HttpResponse(content_type="text/csv; charset=utf-8")
    respuesta["Content-Disposition"] = f'attachment; filename="{nombre}"'
    respuesta.write("﻿")  # BOM: Excel reconoce UTF-8
    escritor = csv.writer(respuesta)
    escritor.writerow(COLUMNAS_CSV)
    for evento in eventos.iterator():
        escritor.writerow([
            evento.pk,
            timezone.localtime(evento.fecha_hora).isoformat(timespec="seconds"),
            evento.usuario_id,
            _celda(evento.usuario.nombre),
            _celda(evento.accion),
            _celda(evento.origen),
            "" if evento.calificacion_id is None else evento.calificacion_id,
            _json(evento.valor_anterior),
            _json(evento.valor_nuevo),
        ])
    return respuesta
