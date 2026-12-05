"""Bitácora de auditoría (RF-34 a RF-37).

Toda operación que cambia una calificación deja un evento en BitacoraAuditoria
dentro de la misma transacción. Si el evento no se puede registrar, la
operación completa se revierte (RF-36). Los eventos no se pueden modificar ni
borrar: lo impiden triggers en la base de datos (RF-37, migración 0003).
"""

# Acciones
CREAR = "CREAR"
MODIFICAR = "MODIFICAR"
ELIMINAR = "ELIMINAR"
CARGA_MASIVA = "CARGA_MASIVA"
ACCESO_DENEGADO = "ACCESO_DENEGADO"
CAMBIO_ROL = "CAMBIO_ROL"
# Administración de usuarios y corredoras (RF-38, RF-51, RF-53)
ALTA_USUARIO = "ALTA_USUARIO"
CAMBIO_CORREDORA = "CAMBIO_CORREDORA"
BLOQUEO = "BLOQUEO"
DESBLOQUEO = "DESBLOQUEO"
DESACTIVACION = "DESACTIVACION"
RESTABLECER_CLAVE = "RESTABLECER_CLAVE"
ALTA_CORREDORA = "ALTA_CORREDORA"
MODIFICAR_CORREDORA = "MODIFICAR_CORREDORA"
ELIMINAR_CORREDORA = "ELIMINAR_CORREDORA"

ACCIONES = [
    CREAR, MODIFICAR, ELIMINAR, CARGA_MASIVA, ACCESO_DENEGADO, CAMBIO_ROL,
    ALTA_USUARIO, CAMBIO_CORREDORA, BLOQUEO, DESBLOQUEO, DESACTIVACION, RESTABLECER_CLAVE,
    ALTA_CORREDORA, MODIFICAR_CORREDORA, ELIMINAR_CORREDORA,
]
MENSAJE_ERROR_AUDITORIA = "No se pudo auditar la operación, no se guardó nada"

# Orígenes
ORIGEN_MANUAL = "Ingreso manual"
ORIGEN_CARGA_MASIVA = "Archivo de carga masiva CSV"
ORIGEN_ADMINISTRACION = "Administración"
ORIGEN_SEGURIDAD = "Seguridad"

ORIGENES = [ORIGEN_MANUAL, ORIGEN_CARGA_MASIVA, ORIGEN_ADMINISTRACION, ORIGEN_SEGURIDAD]

# Campos de la calificación que se guardan en la instantánea
CAMPOS_CALIFICACION = [
    "id",
    "corredora_id",
    "ejercicio",
    "instrumento",
    "secuencia",
    "mercado",
    "origen",
    "estado",
    "rut_inversionista",
    "archivo_origen_id",
]


class ErrorAuditoria(Exception):
    """No se pudo registrar el evento de auditoría; la operación se revirtió."""


def registrar_evento(usuario, accion, origen, calificacion_id=None, anterior=None, nuevo=None):
    """Crea un evento en la bitácora. Si falla, la excepción se propaga."""
    from .models import BitacoraAuditoria

    return BitacoraAuditoria.objects.create(
        usuario=usuario,
        accion=accion,
        origen=origen,
        calificacion_id=calificacion_id,
        valor_anterior=anterior,
        valor_nuevo=nuevo,
    )


def registrar_o_revertir(usuario, accion, origen, **datos):
    """Registra el evento; si falla lanza ErrorAuditoria para que la
    transacción que lo envuelve se revierta (RF-36, RF-38)."""
    try:
        return registrar_evento(usuario, accion, origen, **datos)
    except Exception as exc:
        raise ErrorAuditoria(MENSAJE_ERROR_AUDITORIA) from exc


def instantanea(calificacion):
    """Foto serializable a JSON de la calificación con sus factores y montos."""
    datos = {campo: getattr(calificacion, campo) for campo in CAMPOS_CALIFICACION}
    datos["factores"] = {
        str(numero): str(valor)
        for numero, valor in calificacion.factores.order_by("numero_factor").values_list(
            "numero_factor", "valor"
        )
    }
    datos["montos"] = {
        str(numero): str(valor)
        for numero, valor in calificacion.montos.order_by("numero_monto").values_list(
            "numero_monto", "valor"
        )
    }
    return datos
