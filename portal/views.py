from collections import Counter

from django import forms
from django.shortcuts import render
from django.views.decorators.http import require_safe

from .demostracion import CALIFICACIONES, ESTADOS
from .tributario_demo import DECLARACIONES, DESCARGAS, DOCUMENTOS, ESTADOS_DECLARACION, FORMATOS, PERIODOS


def opciones_filtro(atributo):
    valores = sorted({getattr(registro, atributo) for registro in CALIFICACIONES})
    return [(str(valor), str(valor)) for valor in valores]


class FormularioConsulta(forms.Form):
    ejercicio = forms.ChoiceField(
        label="Ejercicio", required=False, choices=[("", "Todos"), *opciones_filtro("ejercicio")],
    )
    mercado = forms.ChoiceField(
        label="Mercado", required=False, choices=[("", "Todos"), *opciones_filtro("mercado")],
    )
    origen = forms.ChoiceField(
        label="Origen", required=False, choices=[("", "Todos"), *opciones_filtro("origen")],
    )
    corredora = forms.ChoiceField(
        label="Corredora", required=False, choices=[("", "Todas"), *opciones_filtro("corredora")],
    )
    estado = forms.ChoiceField(
        label="Estado", required=False,
        choices=[("", "Todos"), *((clave, texto) for clave, (texto, _) in ESTADOS.items())],
    )


class FiltrosDeclaraciones(forms.Form):
    periodo = forms.ChoiceField(
        label="Período", required=False, choices=[("", "Todos"), *((valor, valor) for valor in PERIODOS)],
    )
    estado = forms.ChoiceField(
        label="Estado", required=False,
        choices=[("", "Todos"), *((clave, texto) for clave, (texto, _) in ESTADOS_DECLARACION.items())],
    )


class SeleccionReporte(forms.Form):
    reporte = forms.ChoiceField(label="Reporte", choices=DOCUMENTOS.items(), initial="dj-1949")
    periodo = forms.ChoiceField(
        label="Período anual", choices=[(valor, valor) for valor in PERIODOS], initial=PERIODOS[0],
    )
    formato = forms.ChoiceField(
        label="Formato", choices=[("excel", "Excel (formato SII)"), ("pdf", "PDF")], initial="excel",
    )


@require_safe
def acceso(request):
    return render(request, "portal/acceso.html")


@require_safe
def inicio(request):
    conteos = Counter(registro.estado for registro in CALIFICACIONES)
    return render(request, "portal/inicio.html", {
        "total": len(CALIFICACIONES),
        "indicadores": [(clave, texto, conteos[clave]) for clave, (texto, _) in ESTADOS.items()],
        "en_revision": conteos["en-revision"],
    })


@require_safe
def calificaciones(request):
    formulario = FormularioConsulta(request.GET)
    registros = []
    if formulario.is_valid():
        filtros = [(campo, valor) for campo, valor in formulario.cleaned_data.items() if valor]
        registros = [
            registro for registro in CALIFICACIONES
            if all(str(getattr(registro, campo)) == valor for campo, valor in filtros)
        ]
    return render(request, "portal/calificaciones.html", {
        "formulario": formulario,
        "registros": registros,
    })


@require_safe
def declaraciones(request):
    formulario = FiltrosDeclaraciones(request.GET)
    registros = []
    if formulario.is_valid():
        periodo = formulario.cleaned_data["periodo"]
        estado = formulario.cleaned_data["estado"]
        registros = [
            declaracion for declaracion in DECLARACIONES
            if (not periodo or str(declaracion.periodo) == periodo)
            and (not estado or declaracion.estado == estado)
        ]
    return render(request, "portal/declaraciones.html", {
        "formulario": formulario,
        "declaraciones": registros,
    })


@require_safe
def reportes(request):
    formulario = SeleccionReporte(request.GET or None)
    seleccion = None
    if formulario.is_valid():
        campos = formulario.cleaned_data
        cantidad = sum(
            declaracion.cantidad for declaracion in DECLARACIONES
            if declaracion.tipo == campos["reporte"] and str(declaracion.periodo) == campos["periodo"]
        )
        seleccion = {
            "documento": DOCUMENTOS[campos["reporte"]],
            "periodo": campos["periodo"],
            "formato": FORMATOS[campos["formato"]],
            "cantidad": cantidad,
        }
    return render(request, "portal/reportes.html", {
        "formulario": formulario,
        "seleccion": seleccion,
        "descargas": DESCARGAS,
    })
