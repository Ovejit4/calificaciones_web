from dataclasses import dataclass
from datetime import datetime

from django import forms
from django.db.models import Count, Max, Q
from django.shortcuts import redirect, render
from django.views.decorators.http import require_safe

from calificaciones.acceso import MENSAJE_BLOQUEADA
from calificaciones.forms import ESTADOS_CALIFICACION
from calificaciones.models import ReporteTributario
from calificaciones.permisos import olvidar_sesion_iniciada, sesion_expirada, usuario_vigente
from calificaciones.vistas_mantenedor import calificaciones_visibles, conteos_por_estado

# Mientras no exista un modelo de declaración, cada ejercicio con
# calificaciones de una corredora genera una fila por tipo de declaración.
TIPOS_DECLARACION = ReporteTributario.TIPOS
ESTADOS_DECLARACION = {
    "pendiente": ("Pendiente", ""),
    "en-revision": ("En revisión", "review"),
    "declarada": ("Declarada", "success"),
}


@dataclass(frozen=True)
class Declaracion:
    tipo: str
    documento: str
    periodo: int
    corredora: str
    cantidad: int
    estado: str
    actualizada: datetime

    @property
    def estado_texto(self):
        return ESTADOS_DECLARACION[self.estado][0]

    @property
    def estado_clase(self):
        return ESTADOS_DECLARACION[self.estado][1]


def estado_declaracion(pendientes, en_revision, declaradas, cantidad):
    """Estado derivado de sus calificaciones (RF-42).

    Pendiente si alguna está PENDIENTE; si no, En revisión si alguna está
    EN_REVISION; Declarada si todas están DECLARADO. Un estado distinto de
    los tres (por ejemplo heredado de una carga) cuenta como Pendiente.
    """
    if pendientes:
        return "pendiente"
    if en_revision:
        return "en-revision"
    if declaradas == cantidad:
        return "declarada"
    return "pendiente"


def declaraciones_visibles(usuario):
    """Declaraciones derivadas de las calificaciones visibles (RF-41, RF-42)."""
    grupos = (
        calificaciones_visibles(usuario)
        .values("ejercicio", "corredora_id", "corredora__razon_social")
        .annotate(
            cantidad=Count("pk"),
            pendientes=Count("pk", filter=Q(estado="PENDIENTE")),
            en_revision=Count("pk", filter=Q(estado="EN_REVISION")),
            declaradas=Count("pk", filter=Q(estado="DECLARADO")),
            actualizada=Max("actualizado_en"),
        )
        .order_by("-ejercicio", "corredora__razon_social", "corredora_id")
    )
    declaraciones = []
    for grupo in grupos:
        estado = estado_declaracion(
            grupo["pendientes"], grupo["en_revision"], grupo["declaradas"], grupo["cantidad"],
        )
        for tipo, documento in TIPOS_DECLARACION:
            declaraciones.append(Declaracion(
                tipo=tipo, documento=documento, periodo=grupo["ejercicio"],
                corredora=grupo["corredora__razon_social"], cantidad=grupo["cantidad"],
                estado=estado, actualizada=grupo["actualizada"],
            ))
    return declaraciones


class FiltrosDeclaraciones(forms.Form):
    periodo = forms.ChoiceField(label="Período", required=False)
    estado = forms.ChoiceField(
        label="Estado", required=False,
        choices=[("", "Todos"), *((clave, texto) for clave, (texto, _) in ESTADOS_DECLARACION.items())],
    )

    def __init__(self, datos, periodos):
        super().__init__(datos)
        self.fields["periodo"].choices = [("", "Todos")] + [(str(valor), str(valor)) for valor in periodos]


@require_safe
def acceso(request):
    if usuario_vigente(request):
        return redirect("inicio")
    errores = {
        "credenciales": "Credenciales inválidas",
        "perfil": "No tiene acceso con el perfil seleccionado",
        # El middleware cerró la sesión de un usuario bloqueado por el Administrador.
        "bloqueada": MENSAJE_BLOQUEADA,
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
    todas = declaraciones_visibles(request.usuario)
    periodos = sorted({declaracion.periodo for declaracion in todas}, reverse=True)
    formulario = FiltrosDeclaraciones(request.GET, periodos)
    registros = []
    if formulario.is_valid():
        periodo = formulario.cleaned_data["periodo"]
        estado = formulario.cleaned_data["estado"]
        registros = [
            declaracion for declaracion in todas
            if (not periodo or str(declaracion.periodo) == periodo)
            and (not estado or declaracion.estado == estado)
        ]
    return render(request, "portal/declaraciones.html", {
        "formulario": formulario,
        "declaraciones": registros,
    })
