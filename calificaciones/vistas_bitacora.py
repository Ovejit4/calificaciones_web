"""Consulta y exportación de la bitácora de auditoría (RF-39, RF-40).

Administrador y Auditor filtran por rango de fechas (inclusivo), acción y
nombre o ID de usuario. El resultado se pagina de a 50 y se puede exportar a
CSV con los mismos filtros: esa exportación es el reporte de auditoría del
Auditor, que además ve en pantalla el resumen de eventos por acción.
En pantalla cada evento trae una descripción legible y un resumen de cambios
(bitacora_legible); el CSV conserva el JSON completo y agrega la descripción.
"""
import csv
import json
from datetime import datetime, time, timedelta

from django import forms
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_safe

from . import auditoria, bitacora_legible
from .exportacion import neutralizar_celda
from .models import BitacoraAuditoria

POR_PAGINA = 50
MENSAJE_RANGO = "La fecha final no puede ser anterior a la inicial"
# Autor que se muestra en los eventos automáticos sin usuario (informe 5.1),
# por ejemplo el respaldo programado.
NOMBRE_SISTEMA = "Sistema"
COLUMNAS_CSV = [
    "id", "fecha_hora", "usuario_id", "usuario", "accion", "descripcion", "origen",
    "calificacion_id", "valor_anterior", "valor_nuevo",
]


def inicio_del_dia(fecha):
    """00:00 local (zona del proyecto) del día dado, como datetime consciente.

    Si ese día no existió la 00:00 (en Chile el cambio de horario salta de
    00:00 a 01:00), zoneinfo toma el desfase anterior al salto, que equivale
    a la 01:00 real: el primer instante de ese día local.
    """
    return datetime.combine(fecha, time.min, tzinfo=timezone.get_current_timezone())


class FiltrosBitacora(forms.Form):
    desde = forms.DateField(label="Desde", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    hasta = forms.DateField(label="Hasta", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    accion = forms.ChoiceField(label="Acción", required=False)
    usuario = forms.CharField(label="Nombre o ID de usuario", required=False, max_length=80)

    def __init__(self, datos):
        super().__init__(datos)
        registradas = set(BitacoraAuditoria.objects.values_list("accion", flat=True).distinct())
        acciones = list(auditoria.ACCIONES) + sorted(registradas - set(auditoria.ACCIONES))
        self.fields["accion"].choices = [("", "Todas")] + [
            (accion, bitacora_legible.DESCRIPCIONES.get(accion, accion)) for accion in acciones
        ]

    def clean(self):
        campos = super().clean()
        desde, hasta = campos.get("desde"), campos.get("hasta")
        if desde and hasta and hasta < desde:
            self.add_error("hasta", MENSAJE_RANGO)
        return campos

    def filtrar(self, eventos):
        datos = self.cleaned_data
        # Límites datetime en la zona del proyecto (America/Santiago): desde las
        # 00:00 del día "desde" hasta antes de las 00:00 del día siguiente a
        # "hasta", así el rango incluye ambos días completos y la consulta puede
        # usar el índice ix_bitacora_fecha (fecha_hora__date no lo usa).
        if datos["desde"]:
            eventos = eventos.filter(fecha_hora__gte=inicio_del_dia(datos["desde"]))
        if datos["hasta"]:
            eventos = eventos.filter(fecha_hora__lt=inicio_del_dia(datos["hasta"] + timedelta(days=1)))
        if datos["accion"]:
            eventos = eventos.filter(accion=datos["accion"])
        usuario = datos["usuario"].strip()
        if usuario:
            condicion = Q(usuario__nombre__icontains=usuario)
            if usuario.casefold() in NOMBRE_SISTEMA.casefold():
                condicion |= Q(usuario__isnull=True)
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
            # "Sistema" en los eventos automáticos sin usuario (informe 5.1).
            evento.autor_texto = autor(evento)
            evento.anterior_texto = _json(evento.valor_anterior)
            evento.nuevo_texto = _json(evento.valor_nuevo)
            # D5 (image28): evento.descripcion y evento.cambios / cambios_lista.
            bitacora_legible.anotar(evento)
        resumen = list(eventos.order_by().values("accion").annotate(total=Count("pk")).order_by("-total", "accion"))
        for fila in resumen:
            # P3: texto legible; el código queda en fila["accion"].
            fila["texto"] = bitacora_legible.DESCRIPCIONES.get(fila["accion"], fila["accion"])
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


def autor(evento):
    """Nombre del autor del evento; "Sistema" si fue una operación automática."""
    return evento.usuario.nombre if evento.usuario_id is not None else NOMBRE_SISTEMA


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
            "" if evento.usuario_id is None else evento.usuario_id,
            neutralizar_celda(autor(evento)),
            neutralizar_celda(evento.accion),
            neutralizar_celda(bitacora_legible.describir(evento)),
            neutralizar_celda(evento.origen),
            "" if evento.calificacion_id is None else evento.calificacion_id,
            neutralizar_celda(_json(evento.valor_anterior)),
            neutralizar_celda(_json(evento.valor_nuevo)),
        ])
    return respuesta
