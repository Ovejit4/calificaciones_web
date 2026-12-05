from django import forms
from django.shortcuts import redirect, render
from django.views.decorators.http import require_safe

from calificaciones.forms import ESTADOS_CALIFICACION
from calificaciones.permisos import olvidar_sesion_iniciada, sesion_expirada, usuario_vigente
from calificaciones.vistas_mantenedor import conteos_por_estado

from .tributario_demo import DECLARACIONES, DESCARGAS, DOCUMENTOS, ESTADOS_DECLARACION, FORMATOS, PERIODOS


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
    if usuario_vigente(request):
        return redirect("inicio")
    errores = {
        "credenciales": "Credenciales inválidas",
        "perfil": "No tiene acceso con el perfil seleccionado",
    }
    mensaje = errores.get(request.GET.get("error"))
    expirada = sesion_expirada(request)
    if expirada and not mensaje:
        mensaje = "Sesión expirada, ingrese nuevamente"
    respuesta = render(request, "portal/acceso.html", {"mensaje": mensaje})
    if expirada:
        olvidar_sesion_iniciada(respuesta)
    return respuesta


@require_safe
def inicio(request):
    # Conteos reales dentro del ámbito del usuario (RF-58).
    total, conteos = conteos_por_estado(request.usuario)
    return render(request, "portal/inicio.html", {
        "total": total,
        "indicadores": [(clave, texto, conteos[clave]) for clave, (texto, _) in ESTADOS_CALIFICACION.items()],
        "en_revision": conteos["EN_REVISION"],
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
