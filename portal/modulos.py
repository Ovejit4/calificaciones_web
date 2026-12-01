from unicodedata import combining, normalize

from django import forms
from django.shortcuts import render
from django.views.decorators.http import require_safe

from .modulos_demo import CORREDORAS, MERCADOS, PERMISOS_DEMO, ROLES, USUARIOS


def texto_busqueda(valor):
    return "".join(letra for letra in normalize("NFD", valor.casefold()) if not combining(letra))


def rut_compacto(valor):
    return "".join(letra for letra in valor.casefold() if letra.isalnum())


def coincide_nombre_o_rut(consulta, nombre, rut):
    if texto_busqueda(consulta) in texto_busqueda(nombre):
        return True
    compacto = rut_compacto(consulta)
    return bool(compacto and compacto in rut_compacto(rut))


class FiltrosUsuarios(forms.Form):
    buscar = forms.CharField(label="Nombre o RUT", required=False, max_length=80)
    rol = forms.ChoiceField(label="Rol", required=False, choices=[("", "Todos"), *[(rol, rol) for rol in ROLES]])
    estado = forms.ChoiceField(
        label="Estado", required=False, choices=[("", "Todos"), ("Activo", "Activo"), ("Bloqueado", "Bloqueado")],
    )


class FiltrosCorredoras(forms.Form):
    buscar = forms.CharField(label="Nombre o RUT", required=False, max_length=80)
    mercado = forms.ChoiceField(
        label="Mercado", required=False, choices=[("", "Todos"), *[(mercado, mercado) for mercado in MERCADOS]],
    )


@require_safe
def usuarios(request):
    formulario = FiltrosUsuarios(request.GET)
    registros = []
    if formulario.is_valid():
        buscar, rol, estado = (formulario.cleaned_data[campo] for campo in ("buscar", "rol", "estado"))
        registros = [
            usuario for usuario in USUARIOS
            if coincide_nombre_o_rut(buscar, usuario.nombre, usuario.rut)
            and (not rol or usuario.rol == rol)
            and (not estado or usuario.estado == estado)
        ]
    return render(request, "portal/usuarios.html", {
        "formulario": formulario, "registros": registros, "permisos": PERMISOS_DEMO,
    })


@require_safe
def corredoras(request):
    formulario = FiltrosCorredoras(request.GET)
    registros = []
    if formulario.is_valid():
        buscar = formulario.cleaned_data["buscar"]
        mercado = formulario.cleaned_data["mercado"]
        registros = [
            corredora for corredora in CORREDORAS
            if coincide_nombre_o_rut(buscar, corredora.nombre, corredora.rut)
            and (not mercado or corredora.mercado == mercado)
        ]
    return render(request, "portal/corredoras.html", {"formulario": formulario, "registros": registros})
