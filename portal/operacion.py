from django import forms
from django.shortcuts import render
from django.views.decorators.http import require_safe

from calificaciones.forms import clase_estado, texto_estado
from calificaciones.vistas_mantenedor import calificaciones_visibles

from .modulos import texto_busqueda
from .modulos_demo import CORREDORAS
from .operacion_demo import ACCIONES_AUDITORIA, ALERTAS, ESTADOS_RESPALDO, EVENTOS, RESPALDOS


class FiltrosIngreso(forms.Form):
    instrumento = forms.CharField(label="Instrumento", required=False, max_length=50)
    ejercicio = forms.ChoiceField(label="Ejercicio", required=False)

    def __init__(self, datos, registros):
        super().__init__(datos)
        ejercicios = sorted(set(registros.values_list("ejercicio", flat=True)), reverse=True)
        self.fields["ejercicio"].choices = [("", "Todos")] + [(str(valor), str(valor)) for valor in ejercicios]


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
