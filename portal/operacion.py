from django import forms
from django.shortcuts import render
from django.views.decorators.http import require_safe

from .modulos import texto_busqueda
from .modulos_demo import CORREDORAS
from .operacion_demo import ACCIONES_AUDITORIA, ALERTAS, ESTADOS_RESPALDO, EVENTOS, INGRESOS, RESPALDOS


class FiltrosIngreso(forms.Form):
    instrumento = forms.CharField(label="Instrumento", required=False, max_length=50)
    ejercicio = forms.ChoiceField(label="Ejercicio", required=False, choices=[("", "Todos"), ("2025", "2025")])


class FiltrosAlertas(forms.Form):
    instrumento = forms.CharField(label="Instrumento", required=False, max_length=50)
    corredora = forms.ChoiceField(
        label="Corredora", required=False,
        choices=[("", "Todas"), *((corredora.nombre, corredora.nombre) for corredora in CORREDORAS)],
    )


class FiltrosBitacora(forms.Form):
    desde = forms.DateField(label="Desde", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    hasta = forms.DateField(label="Hasta", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    accion = forms.ChoiceField(
        label="Acción", required=False, choices=[("", "Todas"), *((accion, accion) for accion in ACCIONES_AUDITORIA)],
    )
    usuario = forms.CharField(label="Nombre o ID de usuario", required=False, max_length=80)

    def clean(self):
        campos = super().clean()
        desde, hasta = campos.get("desde"), campos.get("hasta")
        if desde and hasta and hasta < desde:
            self.add_error("hasta", "La fecha final debe ser igual o posterior a la inicial.")
        return campos


class FiltrosRespaldos(forms.Form):
    estado = forms.ChoiceField(
        label="Estado", required=False, choices=[("", "Todos"), *((estado, estado) for estado in ESTADOS_RESPALDO)],
    )


@require_safe
def calculo(request):
    formulario = FiltrosIngreso(request.GET)
    registros = []
    if formulario.is_valid():
        instrumento = texto_busqueda(formulario.cleaned_data["instrumento"])
        ejercicio = formulario.cleaned_data["ejercicio"]
        registros = [
            ingreso for ingreso in INGRESOS
            if instrumento in texto_busqueda(ingreso.instrumento)
            and (not ejercicio or ejercicio == ingreso.ejercicio)
        ]
    return render(request, "portal/calculo.html", {"formulario": formulario, "registros": registros})


@require_safe
def alertas(request):
    formulario = FiltrosAlertas(request.GET)
    registros = []
    if formulario.is_valid():
        instrumento = texto_busqueda(formulario.cleaned_data["instrumento"])
        corredora = formulario.cleaned_data["corredora"]
        registros = [
            alerta for alerta in ALERTAS
            if instrumento in texto_busqueda(alerta.instrumento)
            and (not corredora or corredora == alerta.corredora)
        ]
    return render(request, "portal/alertas.html", {"formulario": formulario, "registros": registros})


@require_safe
def bitacora(request):
    formulario = FiltrosBitacora(request.GET)
    registros = []
    if formulario.is_valid():
        datos = formulario.cleaned_data
        desde, hasta = datos["desde"], datos["hasta"]
        accion = datos["accion"]
        usuario = texto_busqueda(datos["usuario"])
        registros = [
            evento for evento in EVENTOS
            if (not desde or desde <= evento.fecha.date())
            and (not hasta or evento.fecha.date() <= hasta)
            and (not accion or accion == evento.accion)
            and (usuario in texto_busqueda(evento.usuario) or usuario in texto_busqueda(evento.usuario_id))
        ]
    return render(request, "portal/bitacora.html", {"formulario": formulario, "registros": registros})


@require_safe
def respaldos(request):
    formulario = FiltrosRespaldos(request.GET)
    registros = []
    if formulario.is_valid():
        estado = formulario.cleaned_data["estado"]
        registros = [respaldo for respaldo in RESPALDOS if not estado or estado == respaldo.estado]
    return render(request, "portal/respaldos.html", {"formulario": formulario, "registros": registros})
