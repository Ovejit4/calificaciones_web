from collections import Counter

from django import forms
from django.shortcuts import render
from django.views.decorators.http import require_safe

from .demostracion import CALIFICACIONES, ESTADOS
from .tributario_demo import DECLARACIONES, DESCARGAS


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
    return render(request, "portal/declaraciones.html", {"declaraciones": DECLARACIONES})


@require_safe
def reportes(request):
    return render(request, "portal/reportes.html", {"descargas": DESCARGAS})
