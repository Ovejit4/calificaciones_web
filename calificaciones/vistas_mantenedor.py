"""Mantenedor de calificaciones tributarias (RF-11, RF-12, RF-15 a RF-18, RF-21, RF-22, RF-25).

El middleware RequiereSesion ya revisó el rol contra PERMISOS y dejó el
usuario vigente en request.usuario. Aquí se aplica el ámbito por corredora.
"""
import logging

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, ProtectedError, Subquery
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_safe

from . import auditoria
from .alertas import evaluar_alertas
from .forms import (
    ESTADOS_CALIFICACION, MENSAJE_DUPLICADA, FiltrosCalificaciones, FormularioCalificacion,
    clase_estado, texto_estado,
)
from .models import CalificacionTributaria, FactorCalificacion
from .permisos import puede_ver, registrar_acceso_denegado

logger = logging.getLogger(__name__)

AVISOS = {
    "creada": "Calificación ingresada.",
    "editada": "Calificación actualizada.",
    "eliminada": "Calificación eliminada.",
}
MENSAJE_BITACORA = "No se pudo registrar el cambio en la bitácora. No se guardó ningún cambio."
MENSAJE_EN_REPORTE = "No se puede eliminar: la calificación está incluida en un reporte"


def calificaciones_visibles(usuario):
    """Calificaciones que el usuario puede ver.

    - Corredor: solo las de su corredora. Admin, Analista y Auditor: todas
      (regla vigente mientras D-05 siga abierta).
    - RF-12: si hay versión CORREDOR y BOLSA de la misma clave, solo se
      muestra la CORREDOR.
    """
    registros = CalificacionTributaria.objects.all()
    if usuario.rol == "CORREDOR":
        registros = registros.filter(corredora_id=usuario.corredora_id)
    version_corredor = CalificacionTributaria.objects.filter(
        origen="CORREDOR",
        corredora=OuterRef("corredora"),
        ejercicio=OuterRef("ejercicio"),
        mercado=OuterRef("mercado"),
        instrumento=OuterRef("instrumento"),
        secuencia=OuterRef("secuencia"),
    )
    return registros.exclude(Exists(version_corredor), origen="BOLSA")


def _factor(numero):
    return Subquery(
        FactorCalificacion.objects.filter(calificacion=OuterRef("pk"), numero_factor=numero).values("valor")[:1]
    )


def conteos_por_estado(usuario):
    """Totales por estado dentro del ámbito del usuario (RF-58)."""
    registros = calificaciones_visibles(usuario)
    conteos = {clave: registros.filter(estado=clave).count() for clave in ESTADOS_CALIFICACION}
    return registros.count(), conteos


def obtener_autorizada(request, pk, pagina):
    """Devuelve la calificación si el usuario puede operar sobre ella.
    Un Corredor que pide una de otra corredora recibe 403 y queda registrado (RF-11)."""
    calificacion = get_object_or_404(CalificacionTributaria.objects.select_related("corredora"), pk=pk)
    usuario = request.usuario
    if usuario.rol == "CORREDOR" and calificacion.corredora_id != usuario.corredora_id:
        registrar_acceso_denegado(request, usuario, pagina)
        raise PermissionDenied
    return calificacion


@require_safe
def calificaciones(request):
    usuario = request.usuario
    visibles = calificaciones_visibles(usuario)
    formulario = FiltrosCalificaciones(request.GET, visibles)
    registros = []
    if formulario.is_valid():
        registros = list(
            formulario.filtrar(visibles)
            .select_related("corredora")
            .annotate(factor_8=_factor(8), factor_9=_factor(9))
            .order_by("-ejercicio", "corredora__razon_social", "instrumento", "secuencia", "origen")
        )
        for registro in registros:
            registro.fuente = "Archivo CSV" if registro.archivo_origen_id else "Ingreso manual"
            registro.estado_texto = texto_estado(registro.estado)
            registro.estado_clase = clase_estado(registro.estado)
    return render(request, "portal/calificaciones.html", {
        "formulario": formulario,
        "registros": registros,
        "puede_escribir": puede_ver(usuario.rol, "calificacion_editar"),
        "aviso": AVISOS.get(request.GET.get("aviso")),
    })


def _guardar(request, formulario, calificacion, aviso):
    """Guarda con factores y bitácora en una transacción. Devuelve la
    redirección si todo salió bien o None si el formulario debe mostrarse."""
    usuario = request.usuario
    if usuario.rol == "CORREDOR":
        # La corredora nunca viene del formulario para el Corredor.
        calificacion.corredora = usuario.corredora
    nueva = calificacion.pk is None
    try:
        # Alertas en la misma transacción: si su bitácora falla no queda nada (RF-36, RF-47).
        with transaction.atomic():
            calificacion.guardar_con_factores(
                formulario.factores(), formulario.montos(), usuario=usuario, origen=auditoria.ORIGEN_MANUAL,
            )
            evaluar_alertas(calificacion, usuario, origen=auditoria.ORIGEN_MANUAL)
    except ValidationError as error:
        formulario.add_error(None, error.messages)
    except IntegrityError:
        logger.info("Clave de negocio duplicada al guardar calificación (usuario_id=%s)", usuario.pk)
        formulario.add_error(None, MENSAJE_DUPLICADA)
    except auditoria.ErrorAuditoria:
        logger.exception("Falló la bitácora al guardar calificación (usuario_id=%s)", usuario.pk)
        formulario.add_error(None, MENSAJE_BITACORA)
    else:
        return redirect(f"{reverse('calificaciones')}?aviso={aviso}")
    if nueva:
        # La transacción se revirtió: el objeto no existe en la base de datos.
        calificacion.pk = None
    return None


def _formulario(request, formulario, aviso, contexto):
    """Atiende el envío del formulario de calificación.

    - accion=calcular (RF-22): rellena los factores desde los montos sin
      guardar. Solo para los roles con la pantalla de cálculo (D-07: el
      Corredor ingresa los factores directamente).
    - Cualquier otro envío guarda; los factores, calculados o no, se validan
      otra vez al guardar (RF-25).
    """
    usuario = request.usuario
    puede_calcular = puede_ver(usuario.rol, "calculo")
    contexto.update({"puede_calcular": puede_calcular, "errores_calculo": [], "advertencia_calculo": None})
    if request.method == "POST":
        if request.POST.get("accion") == "calcular":
            if not puede_calcular:
                registrar_acceso_denegado(request, usuario, "calculo")
                raise PermissionDenied
            formulario, errores, advertencia = formulario.calcular()
            contexto.update({
                "errores_calculo": errores, "advertencia_calculo": advertencia, "calculado": not errores,
            })
        elif formulario.is_valid():
            respuesta = _guardar(request, formulario, formulario.save(commit=False), aviso)
            if respuesta:
                return respuesta
    contexto["formulario"] = formulario
    return render(request, "portal/calificacion_formulario.html", contexto)


@require_http_methods(["GET", "HEAD", "POST"])
def calificacion_nueva(request):
    usuario = request.usuario
    datos = request.POST if request.method == "POST" else None
    formulario = FormularioCalificacion(datos, usuario=usuario)
    return _formulario(request, formulario, "creada", {
        "titulo": "Nueva calificación",
        "corredora_fija": usuario.corredora if usuario.rol == "CORREDOR" else None,
    })


@require_http_methods(["GET", "HEAD", "POST"])
def calificacion_editar(request, pk):
    usuario = request.usuario
    calificacion = obtener_autorizada(request, pk, "calificacion_editar")
    datos = request.POST if request.method == "POST" else None
    formulario = FormularioCalificacion(datos, instance=calificacion, usuario=usuario)
    return _formulario(request, formulario, "editada", {
        "titulo": "Editar calificación", "calificacion": calificacion,
        "corredora_fija": calificacion.corredora if usuario.rol == "CORREDOR" else None,
    })


@require_http_methods(["GET", "HEAD", "POST"])
def calificacion_eliminar(request, pk):
    usuario = request.usuario
    calificacion = obtener_autorizada(request, pk, "calificacion_eliminar")
    error = None
    if request.method == "POST":
        try:
            calificacion.eliminar_auditado(usuario=usuario)
        except ProtectedError:
            error = MENSAJE_EN_REPORTE
        except auditoria.ErrorAuditoria:
            logger.exception("Falló la bitácora al eliminar calificación id=%s", calificacion.pk)
            error = MENSAJE_BITACORA
        else:
            return redirect(f"{reverse('calificaciones')}?aviso=eliminada")
    return render(request, "portal/calificacion_eliminar.html", {
        "calificacion": calificacion, "error": error, "estado_texto": texto_estado(calificacion.estado),
    })
