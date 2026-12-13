"""Alertas por variación de factores entre ejercicios (RF-47 a RF-50).

- evaluar_alertas: después de guardar una calificación (ingreso manual o
  carga CSV) compara cada factor con el de la misma calificación del
  ejercicio anterior. Debe llamarse DENTRO de la transacción del guardado:
  si la bitácora falla se revierten juntos la calificación y las alertas
  (RF-36).
- notificar_alertas: avisa por correo a los Analistas (RF-48). Se ejecuta
  después del commit: en la carga CSV con transaction.on_commit; en el
  ingreso manual la vista la llama justo después de la transacción para
  informar el resultado (I5). Un fallo del correo nunca revierte el guardado.
- resolver_alerta: el Analista o el Administrador la marca Validada o
  Corregida con un comentario obligatorio (RF-50).

Reglas:
- La calificación del ejercicio anterior es la de la misma corredora,
  mercado, instrumento, secuencia y origen con ejercicio - 1.
- Se comparan todos los factores presentes en cualquiera de las dos; un
  factor ausente cuenta como 0.
- Desviación = |actual - anterior| / anterior. Si el anterior es 0 hay alerta
  cuando el actual no es 0, y la desviación es el valor actual.
- Umbral: settings.ALERTA_UMBRAL_DESVIACION, 0.50 = 50 % (D-10 resuelta).
- Una sola alerta ABIERTA por calificación y factor: si ya existe se
  actualiza con los valores nuevos.
- Con alguna alerta la calificación queda EN_REVISION. Al resolver las
  alertas el estado NO cambia solo: lo decide el Analista editando la
  calificación.
- Las alertas ABIERTAS cuyo factor vuelve a quedar bajo el umbral no se
  cierran solas: se marcan Corregidas desde la pantalla de alertas.
"""
import logging
from decimal import Decimal

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from . import auditoria
from .models import Alerta, CalificacionTributaria, Usuario

logger = logging.getLogger(__name__)

ESTADO_EN_REVISION = "EN_REVISION"
UMBRAL_POR_DEFECTO = Decimal("0.50")  # 50 % (D-10)
# Alerta.desviacion es Decimal(12, 8): una desviación mayor se guarda en el máximo.
DESVIACION_MAXIMA = Decimal("9999.99999999")
DECIMALES_DESVIACION = Decimal("0.00000001")

ACCION_VALIDAR = "validar"
ACCION_CORREGIR = "corregir"
RESOLUCIONES = {ACCION_VALIDAR: "VALIDADA", ACCION_CORREGIR: "CORREGIDA"}
MENSAJE_COMENTARIO = "El comentario es obligatorio para resolver la alerta."
MENSAJE_YA_RESUELTA = "La alerta ya fue resuelta."
ASUNTO_CORREO = "NUAM: nuevas alertas de variación de factores"


class ErrorResolucion(Exception):
    """La alerta no se pudo resolver por un dato del usuario."""


def umbral():
    return Decimal(str(getattr(settings, "ALERTA_UMBRAL_DESVIACION", UMBRAL_POR_DEFECTO)))


def calificacion_anterior(calificacion):
    return CalificacionTributaria.objects.filter(
        corredora_id=calificacion.corredora_id,
        mercado=calificacion.mercado,
        instrumento=calificacion.instrumento,
        secuencia=calificacion.secuencia,
        origen=calificacion.origen,
        propietario_id=calificacion.propietario_id,
        ejercicio=calificacion.ejercicio - 1,
    ).first()


def calcular_desviacion(anterior, actual):
    """Devuelve la desviación o None si no corresponde alerta por ser iguales."""
    anterior, actual = Decimal(anterior), Decimal(actual)
    if anterior == 0:
        desviacion = actual
    else:
        desviacion = abs(actual - anterior) / anterior
    return min(desviacion, DESVIACION_MAXIMA).quantize(DECIMALES_DESVIACION)


def supera_umbral(anterior, actual, limite):
    if anterior == 0:
        return actual != 0
    return abs(actual - anterior) / anterior > limite


def _factores(calificacion):
    return dict(calificacion.factores.values_list("numero_factor", "valor"))


def evaluar_alertas(calificacion, usuario, origen=auditoria.ORIGEN_MANUAL, notificar=True):
    """Crea o actualiza las alertas de la calificación recién guardada.

    Devuelve la lista de alertas abiertas creadas o actualizadas. Si hubo
    alguna, deja la calificación EN_REVISION y registra un evento ALERTA en
    la bitácora; si ese registro falla lanza auditoria.ErrorAuditoria para
    que la transacción del guardado se revierta completa.
    """
    anterior = calificacion_anterior(calificacion)
    if anterior is None:
        return []
    limite = umbral()
    factores_anteriores = _factores(anterior)
    factores_actuales = _factores(calificacion)
    cero = Decimal("0")
    alertas = []
    with transaction.atomic():
        for numero in sorted(set(factores_anteriores) | set(factores_actuales)):
            valor_anterior = factores_anteriores.get(numero, cero)
            valor_actual = factores_actuales.get(numero, cero)
            if not supera_umbral(valor_anterior, valor_actual, limite):
                continue
            desviacion = calcular_desviacion(valor_anterior, valor_actual)
            alerta = (
                Alerta.objects.select_for_update()
                .filter(calificacion=calificacion, numero_factor=numero, estado="ABIERTA")
                .first()
            )
            if alerta is None:
                alerta = Alerta(
                    calificacion=calificacion, numero_factor=numero, estado="ABIERTA", creado_por=usuario,
                )
            elif (alerta.valor_anterior, alerta.valor_actual) != (valor_anterior, valor_actual):
                # Cambiaron los valores: se vuelve a avisar.
                alerta.notificada_en = None
            alerta.calificacion_anterior = anterior
            alerta.valor_anterior = valor_anterior
            alerta.valor_actual = valor_actual
            alerta.desviacion = desviacion
            alerta.actualizado_por = usuario
            alerta.save()
            alertas.append(alerta)

        if not alertas:
            return []

        estado_anterior = calificacion.estado
        if estado_anterior != ESTADO_EN_REVISION:
            # Sin volver a llamar a guardar_con_factores (no duplica el evento MODIFICAR).
            CalificacionTributaria.objects.filter(pk=calificacion.pk).update(
                estado=ESTADO_EN_REVISION, actualizado_por=usuario, actualizado_en=timezone.now(),
            )
            calificacion.estado = ESTADO_EN_REVISION
        auditoria.registrar_o_revertir(
            usuario,
            auditoria.ALERTA,
            origen,
            calificacion_id=calificacion.pk,
            anterior={"estado": estado_anterior},
            nuevo={
                "estado": ESTADO_EN_REVISION,
                "calificacion_anterior_id": anterior.pk,
                "umbral": str(limite),
                "alertas": [
                    {
                        "id": alerta.pk,
                        "factor": alerta.numero_factor,
                        "valor_anterior": str(alerta.valor_anterior),
                        "valor_actual": str(alerta.valor_actual),
                        "desviacion": str(alerta.desviacion),
                    }
                    for alerta in alertas
                ],
            },
        )

    pendientes = [alerta.pk for alerta in alertas if alerta.notificada_en is None]
    if pendientes and notificar:
        transaction.on_commit(lambda: notificar_alertas(pendientes))
    return alertas


def pendientes_de_notificar(alertas):
    return [alerta.pk for alerta in alertas if alerta.notificada_en is None]


def correo_configurado():
    """Con el backend SMTP hace falta EMAIL_HOST; otros backends (consola,
    memoria en las pruebas) no necesitan configuración."""
    backend = getattr(settings, "EMAIL_BACKEND", "")
    return backend != "django.core.mail.backends.smtp.EmailBackend" or bool(settings.EMAIL_HOST)


def destinatarios(corredora_id):
    """Analistas activos de la corredora; si no hay, todos los Analistas activos."""
    analistas = Usuario.objects.filter(rol="ANALISTA", is_active=True, bloqueado=False).exclude(email="")
    de_la_corredora = list(analistas.filter(corredora_id=corredora_id).values_list("email", flat=True))
    return de_la_corredora or list(analistas.values_list("email", flat=True))


def _cuerpo(alertas):
    lineas = ["Se detectaron variaciones de factores respecto del ejercicio anterior:", ""]
    for alerta in alertas:
        calificacion = alerta.calificacion
        lineas.append(
            f"- {calificacion.instrumento} (ejercicio {calificacion.ejercicio}, {calificacion.corredora}): "
            f"factor {alerta.numero_factor} pasó de {alerta.valor_anterior} a {alerta.valor_actual} "
            f"({alerta.desviacion * 100:.2f} %)."
        )
    lineas += ["", "Revíselas en la pantalla Alertas del portal."]
    return "\n".join(lineas)


def notificar_alertas(alerta_ids):
    """Envía un correo por corredora con sus alertas abiertas sin notificar.

    Devuelve True si se avisó de todas y False si algún aviso no se envió
    (correo sin configurar, sin destinatarios o error de envío). Nunca lanza
    excepciones: los fallos se registran en el log."""
    enviadas = True
    try:
        if not correo_configurado():
            logger.warning("Correo no configurado: no se notificaron las alertas %s", alerta_ids)
            return False
        alertas = list(
            Alerta.objects.filter(pk__in=alerta_ids, estado="ABIERTA", notificada_en__isnull=True)
            .select_related("calificacion__corredora")
            .order_by("calificacion__corredora_id", "calificacion_id", "numero_factor")
        )
        por_corredora = {}
        for alerta in alertas:
            por_corredora.setdefault(alerta.calificacion.corredora_id, []).append(alerta)
        for corredora_id, grupo in por_corredora.items():
            correos = destinatarios(corredora_id)
            if not correos:
                logger.warning("No hay Analistas activos para notificar las alertas %s", [a.pk for a in grupo])
                enviadas = False
                continue
            try:
                send_mail(ASUNTO_CORREO, _cuerpo(grupo), None, correos, fail_silently=False)
            except Exception as error:
                # Sin traza: un error SMTP puede incluir las direcciones de correo.
                logger.error(
                    "No se pudo enviar el correo de las alertas %s: error=%s",
                    [a.pk for a in grupo], auditoria.tipo_error(error),
                )
                enviadas = False
                continue
            Alerta.objects.filter(pk__in=[a.pk for a in grupo]).update(notificada_en=timezone.now())
    except Exception as error:
        logger.error("Falló la notificación de las alertas %s: error=%s", alerta_ids, auditoria.tipo_error(error))
        return False
    return enviadas


def resolver_alerta(alerta_id, accion, comentario, usuario, origen=auditoria.ORIGEN_MANUAL):
    """Marca la alerta Validada o Corregida y deja el evento VALIDAR_ALERTA.

    Lanza ErrorResolucion si falta el comentario o la alerta ya no está
    ABIERTA, y auditoria.ErrorAuditoria si la bitácora falla (no queda nada).
    El estado de la calificación no se cambia aquí.
    """
    estado = RESOLUCIONES[accion]
    comentario = (comentario or "").strip()
    if not comentario:
        raise ErrorResolucion(MENSAJE_COMENTARIO)
    with transaction.atomic():
        alerta = Alerta.objects.select_for_update().get(pk=alerta_id)
        if alerta.estado != "ABIERTA":
            raise ErrorResolucion(MENSAJE_YA_RESUELTA)
        alerta.estado = estado
        alerta.comentario = comentario
        alerta.resuelta_por = usuario
        alerta.resuelta_en = timezone.now()
        alerta.actualizado_por = usuario
        alerta.save()
        auditoria.registrar_o_revertir(
            usuario,
            auditoria.VALIDAR_ALERTA,
            origen,
            calificacion_id=alerta.calificacion_id,
            anterior={"alerta_id": alerta.pk, "estado": "ABIERTA"},
            nuevo={
                "alerta_id": alerta.pk,
                "factor": alerta.numero_factor,
                "estado": estado,
                "comentario": comentario,
            },
        )
    return alerta
