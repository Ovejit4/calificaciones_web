"""Mantenedor de calificaciones tributarias (RF-11, RF-12, RF-15 a RF-18, RF-21, RF-22, RF-25).

El middleware RequiereSesion ya revisó el rol contra PERMISOS y dejó el
usuario vigente en request.usuario. Aquí se aplica el ámbito por corredora.
"""
import logging
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Prefetch, ProtectedError, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_safe

from . import auditoria
from .alertas import evaluar_alertas, notificar_alertas, pendientes_de_notificar
from .forms import (
    ESTADOS_CALIFICACION, MENSAJE_DUPLICADA, FiltrosCalificaciones, FormularioCalificacion, FormularioVersion,
    clase_estado, datos_version, texto_estado,
)
from .models import CalificacionTributaria, FactorCalificacion
from .validadores import FACTOR_MAX, FACTOR_MIN, SUMA_DESDE, SUMA_HASTA
from .permisos import MENSAJE_403_REGISTRO, MENSAJE_403_ROL, puede_ver, registrar_acceso_denegado

logger = logging.getLogger(__name__)

# I5: resultado de la alerta por variación de factores al guardar.
AVISO_ALERTA = "Se generó una alerta por variación de factores y se notificó por correo."
AVISO_ALERTA_CORREO_FALLIDO = "Anomalía detectada en los cálculos, pero el correo de notificación falló"
AVISOS = {
    "creada": "Calificación ingresada.",
    "editada": "Calificación actualizada.",
    "eliminada": "Calificación eliminada.",
    "creada_alerta": f"Calificación ingresada. {AVISO_ALERTA}",
    "editada_alerta": f"Calificación actualizada. {AVISO_ALERTA}",
    "creada_alerta_correo_fallido": f"Calificación ingresada. {AVISO_ALERTA_CORREO_FALLIDO}",
    "editada_alerta_correo_fallido": f"Calificación actualizada. {AVISO_ALERTA_CORREO_FALLIDO}",
}
# RF-36: mismo mensaje en todas las vistas cuando falla la bitácora.
MENSAJE_BITACORA = auditoria.MENSAJE_ERROR_AUDITORIA
MENSAJE_EN_REPORTE = "No se puede eliminar: la calificación está incluida en un reporte"
POR_PAGINA = 50
ORIGEN_BOLSA = "BOLSA"


# Roles que pueden ver las versiones privadas de un Corredor (aparte de su dueño).
# Decisión conservadora (mínimo privilegio) pendiente de confirmar con el docente:
# Analista y Auditor trabajan sobre lo compartido y no ven personalizaciones ajenas.
ROLES_VEN_PRIVADAS = frozenset({"ADMIN"})
# Roles que pueden modificar una versión privada ajena (acceso administrativo).
ROLES_EDITAN_PRIVADAS = frozenset({"ADMIN"})


def _misma_clave(*, solo_compartidas=False, propietario=None, origen_fijo=None):
    """Registros que comparten la clave de negocio (sin origen) con el de la fila externa."""
    consulta = CalificacionTributaria.objects.filter(
        corredora=OuterRef("corredora"),
        ejercicio=OuterRef("ejercicio"),
        mercado=OuterRef("mercado"),
        instrumento=OuterRef("instrumento"),
        secuencia=OuterRef("secuencia"),
    )
    if origen_fijo:
        consulta = consulta.filter(origen=origen_fijo)
    if solo_compartidas:
        consulta = consulta.filter(propietario__isnull=True)
    if propietario is not None:
        consulta = consulta.filter(propietario=propietario)
    return consulta


def calificaciones_visibles(usuario):
    """Calificaciones que el usuario puede ver (aislamiento por usuario).

    - Corredor: de su corredora, y solo lo compartido (base de la Bolsa y
      registros de Admin/Analista/CSV) más SUS versiones privadas. Una versión
      privada propia reemplaza a la compartida de la misma clave. Nunca ve las
      privadas de otro Corredor, ni de su misma corredora.
    - Administrador: todo. Analista y Auditor: todo lo compartido (ROLES_VEN_PRIVADAS).
    - RF-12: si hay versión CORREDOR compartida y BOLSA de la misma clave, solo
      se muestra la CORREDOR.
    """
    registros = CalificacionTributaria.objects.all()
    if usuario.rol == "CORREDOR":
        registros = registros.filter(corredora_id=usuario.corredora_id).filter(
            Q(propietario=usuario) | Q(propietario__isnull=True)
        ).exclude(
            Exists(_misma_clave(propietario=usuario)), propietario__isnull=True,
        )
    elif usuario.rol not in ROLES_VEN_PRIVADAS:
        registros = registros.filter(propietario__isnull=True)
    version_corredor = _misma_clave(solo_compartidas=True, origen_fijo="CORREDOR")
    return registros.exclude(Exists(version_corredor), origen="BOLSA")


def anotar_factores(registro):
    """P3 (HU-01): deja en la fila factor_8, factor_9, suma_8_16 (None si no
    tiene factores del 8 al 16) y factores_detalle = [(numero, valor o None)]
    del 8 al 37. Usa los factores ya precargados (prefetch_related)."""
    valores = {factor.numero_factor: factor.valor for factor in registro.factores.all()}
    registro.factor_8 = valores.get(8)
    registro.factor_9 = valores.get(9)
    en_suma = [valor for numero, valor in valores.items() if SUMA_DESDE <= numero <= SUMA_HASTA]
    registro.suma_8_16 = sum(en_suma, Decimal("0")) if en_suma else None
    registro.factores_detalle = [(numero, valores.get(numero)) for numero in range(FACTOR_MIN, FACTOR_MAX + 1)]
    return registro


def conteos_por_estado(usuario):
    """Totales por estado dentro del ámbito del usuario (RF-58)."""
    registros = calificaciones_visibles(usuario)
    conteos = {clave: registros.filter(estado=clave).count() for clave in ESTADOS_CALIFICACION}
    return registros.count(), conteos


def puede_modificar(usuario, calificacion):
    """Una versión privada solo la modifica su dueño (o el Administrador); un
    registro compartido, cualquier rol con escritura (el Corredor lo personaliza
    creando su versión, no lo modifica)."""
    if calificacion.propietario_id is None:
        return usuario.rol != "CORREDOR"
    return calificacion.propietario_id == usuario.pk or usuario.rol in ROLES_EDITAN_PRIVADAS


def obtener_autorizada(request, pk, pagina):
    """Devuelve la calificación si el usuario puede acceder a ella.

    Un Corredor que pide una de otra corredora, o una versión privada de otra
    persona, recibe 403 y queda registrado (RF-11). Quien no puede ver las
    privadas de otros (Analista, Auditor) recibe 403 igual. La verificación usa
    la identidad de la sesión, nunca datos enviados por el cliente."""
    calificacion = get_object_or_404(CalificacionTributaria.objects.select_related("corredora"), pk=pk)
    usuario = request.usuario
    ajena = usuario.rol == "CORREDOR" and calificacion.corredora_id != usuario.corredora_id
    privada_ajena = calificacion.propietario_id not in (None, usuario.pk) and usuario.rol not in ROLES_VEN_PRIVADAS
    if ajena or privada_ajena:
        registrar_acceso_denegado(request, usuario, pagina)
        raise PermissionDenied(MENSAJE_403_REGISTRO)
    return calificacion


@require_safe
def calificaciones(request):
    usuario = request.usuario
    visibles = calificaciones_visibles(usuario)
    formulario = FiltrosCalificaciones(request.GET, visibles)
    registros = []
    pagina = None
    if formulario.is_valid():
        consulta = (
            formulario.filtrar(visibles)
            .select_related("corredora")
            .prefetch_related(Prefetch("factores", queryset=FactorCalificacion.objects.only(
                "calificacion_id", "numero_factor", "valor",
            )))
            .order_by("-ejercicio", "corredora__razon_social", "instrumento", "secuencia", "origen", "pk")
        )
        # P3: 50 por página; el prefetch de factores solo trae los de la página.
        pagina = Paginator(consulta, POR_PAGINA).get_page(request.GET.get("pagina"))
        registros = list(pagina.object_list)
        for registro in registros:
            anotar_factores(registro)
            registro.fuente = "Archivo CSV" if registro.archivo_origen_id else "Ingreso manual"
            registro.estado_texto = texto_estado(registro.estado)
            registro.estado_clase = clase_estado(registro.estado)
            registro.es_bolsa = registro.origen == ORIGEN_BOLSA
            # Un Corredor no modifica lo compartido: crea su versión privada.
            registro.crear_version = registro.es_bolsa or (usuario.rol == "CORREDOR" and registro.propietario_id is None)
            registro.es_privada = registro.propietario_id is not None
    filtros = request.GET.copy()
    for clave in ("pagina", "aviso"):
        filtros.pop(clave, None)
    return render(request, "portal/calificaciones.html", {
        "formulario": formulario,
        "registros": registros,
        "pagina": pagina,
        "total": pagina.paginator.count if pagina else 0,
        "filtros": filtros.urlencode(),
        "puede_escribir": puede_ver(usuario.rol, "calificacion_editar"),
        "aviso": AVISOS.get(request.GET.get("aviso")),
    })


def _guardar(request, formulario, calificacion, aviso, factores=None, referencia=None):
    """Guarda con factores y bitácora en una transacción. Devuelve la
    redirección si todo salió bien o None si el formulario debe mostrarse.

    factores: si se indica, reemplaza a formulario.factores() (la versión de
    un registro de la Bolsa los copia en el servidor). referencia: datos extra
    para valor_nuevo de la bitácora."""
    usuario = request.usuario
    if usuario.rol == "CORREDOR":
        # La corredora y el dueño nunca vienen del formulario para el Corredor:
        # su alta o su modificación es siempre una versión privada suya.
        calificacion.corredora = usuario.corredora
        calificacion.propietario = usuario
        calificacion.origen = "CORREDOR"
    nueva = calificacion.pk is None
    try:
        # Alertas en la misma transacción: si su bitácora falla no queda nada (RF-36, RF-47).
        with transaction.atomic():
            calificacion.guardar_con_factores(
                formulario.factores() if factores is None else factores, formulario.montos(),
                usuario=usuario, origen=auditoria.ORIGEN_MANUAL, referencia=referencia,
            )
            # El correo se envía después del commit (abajo) para informar su resultado.
            alertas = evaluar_alertas(calificacion, usuario, origen=auditoria.ORIGEN_MANUAL, notificar=False)
    except ValidationError as error:
        formulario.add_error(None, error.messages)
    except IntegrityError:
        logger.info("Clave de negocio duplicada al guardar calificación (usuario_id=%s)", usuario.pk)
        formulario.add_error(None, MENSAJE_DUPLICADA)
    except auditoria.ErrorAuditoria as error:
        logger.error(
            "Falló la bitácora al guardar calificación (usuario_id=%s): error=%s", usuario.pk, auditoria.tipo_error(error),
        )
        formulario.add_error(None, MENSAJE_BITACORA)
    else:
        if alertas:
            pendientes = pendientes_de_notificar(alertas)
            aviso += "_alerta" if not pendientes or notificar_alertas(pendientes) else "_alerta_correo_fallido"
        return redirect(f"{reverse('calificaciones')}?aviso={aviso}")
    if nueva:
        # La transacción se revirtió: el objeto no existe en la base de datos.
        calificacion.pk = None
    return None


def _formulario(request, formulario, aviso, contexto, factores=None, referencia=None):
    """Atiende el envío del formulario de calificación.

    - accion=calcular (RF-22): rellena los factores desde los montos sin
      guardar. Solo para los roles con la pantalla de cálculo (el
      Corredor no escribe factores: ve los guardados, deshabilitados).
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
                raise PermissionDenied(MENSAJE_403_ROL)
            formulario, errores, advertencia = formulario.calcular()
            contexto.update({
                "errores_calculo": errores, "advertencia_calculo": advertencia, "calculado": not errores,
            })
        elif formulario.is_valid():
            respuesta = _guardar(
                request, formulario, formulario.save(commit=False), aviso, factores=factores, referencia=referencia,
            )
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
    if calificacion.origen == ORIGEN_BOLSA or (usuario.rol == "CORREDOR" and calificacion.propietario_id is None):
        # image20: los registros de la Bolsa no se editan; se crea una versión.
        # Un Corredor tampoco modifica lo compartido: personaliza creando su versión privada.
        return redirect("calificacion_version", calificacion.pk)
    datos = request.POST if request.method == "POST" else None
    formulario = FormularioCalificacion(datos, instance=calificacion, usuario=usuario)
    return _formulario(request, formulario, "editada", {
        "titulo": "Editar calificación", "calificacion": calificacion,
        "corredora_fija": calificacion.corredora if usuario.rol == "CORREDOR" else None,
    })


@require_http_methods(["GET", "HEAD", "POST"])
def calificacion_version(request, pk):
    """P2 (image20): "Crear versión" de un registro de la Bolsa.

    Abre el formulario de alta con los datos generales, montos y factores del
    registro BOLSA y origen CORREDOR. El Corredor la crea para su corredora
    (obtener_autorizada ya exige que el registro sea de ella); Admin y
    Analista eligen la corredora como en el alta.

    La clave de negocio (corredora, ejercicio, mercado, instrumento,
    secuencia, origen) incluye el origen: la versión CORREDOR no choca con
    el registro BOLSA, solo con otra versión CORREDOR ya existente, y en ese
    caso el formulario muestra MENSAJE_DUPLICADA.

    Factores: Admin y Analista pueden ajustarlos antes de guardar. El
    Corredor no escribe factores (decisión del líder): los ve de solo
    lectura y el servidor copia los del registro BOLSA, ignorando lo que
    envíe. Copiar los factores ya vigentes no es escribir factores nuevos.

    La bitácora registra un CREAR con "version_de_bolsa_id" en valor_nuevo.
    """
    usuario = request.usuario
    bolsa = obtener_autorizada(request, pk, "calificacion_version")
    if bolsa.origen != ORIGEN_BOLSA and not (usuario.rol == "CORREDOR" and bolsa.propietario_id is None):
        return redirect("calificacion_editar", bolsa.pk)
    datos = request.POST if request.method == "POST" else None
    formulario = FormularioVersion(datos, initial=datos_version(bolsa), usuario=usuario)
    factores = None
    if formulario.factores_bloqueados:
        factores = {factor.numero_factor: factor.valor for factor in bolsa.factores.all()}
    return _formulario(request, formulario, "creada", {
        "titulo": "Crear versión de la corredora", "version_de": bolsa,
        "corredora_fija": usuario.corredora if usuario.rol == "CORREDOR" else None,
    }, factores=factores, referencia={"version_de_bolsa_id": bolsa.pk})


@require_http_methods(["GET", "HEAD", "POST"])
def calificacion_eliminar(request, pk):
    usuario = request.usuario
    calificacion = obtener_autorizada(request, pk, "calificacion_eliminar")
    if calificacion.origen == ORIGEN_BOLSA or not puede_modificar(usuario, calificacion):
        # RF-12 e informe 5.2: los registros de la Bolsa se conservan; se
        # corrigen creando una versión de la corredora (image20).
        registrar_acceso_denegado(request, usuario, "calificacion_eliminar")
        raise PermissionDenied(MENSAJE_403_ROL)
    error = None
    if request.method == "POST":
        try:
            calificacion.eliminar_auditado(usuario=usuario)
        except ProtectedError:
            error = MENSAJE_EN_REPORTE
        except auditoria.ErrorAuditoria as falla:
            logger.error(
                "Falló la bitácora al eliminar calificación id=%s: error=%s", calificacion.pk, auditoria.tipo_error(falla),
            )
            error = MENSAJE_BITACORA
        else:
            return redirect(f"{reverse('calificaciones')}?aviso=eliminada")
    return render(request, "portal/calificacion_eliminar.html", {
        "calificacion": calificacion, "error": error, "estado_texto": texto_estado(calificacion.estado),
    })
