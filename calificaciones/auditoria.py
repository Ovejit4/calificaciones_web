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
REACTIVACION = "REACTIVACION"
RESTABLECER_CLAVE = "RESTABLECER_CLAVE"
ALTA_CORREDORA = "ALTA_CORREDORA"
MODIFICAR_CORREDORA = "MODIFICAR_CORREDORA"
ELIMINAR_CORREDORA = "ELIMINAR_CORREDORA"
# Reportes tributarios (RF-44 a RF-46)
GENERAR_REPORTE = "GENERAR_REPORTE"
# Alertas por variación de factores (RF-47 a RF-50). VALIDAR_ALERTA se usa al
# resolver una alerta, como Validada o como Corregida (el estado va en valor_nuevo).
ALERTA = "ALERTA"
VALIDAR_ALERTA = "VALIDAR_ALERTA"
# Respaldos (RF-54 a RF-57)
RESPALDO = "RESPALDO"
RESPALDO_FALLIDO = "RESPALDO_FALLIDO"
RESTAURAR_RESPALDO = "RESTAURAR_RESPALDO"

ACCIONES = [
    CREAR, MODIFICAR, ELIMINAR, CARGA_MASIVA, ACCESO_DENEGADO, CAMBIO_ROL,
    ALTA_USUARIO, CAMBIO_CORREDORA, BLOQUEO, DESBLOQUEO, DESACTIVACION, REACTIVACION, RESTABLECER_CLAVE,
    ALTA_CORREDORA, MODIFICAR_CORREDORA, ELIMINAR_CORREDORA, GENERAR_REPORTE,
    ALERTA, VALIDAR_ALERTA, RESPALDO, RESPALDO_FALLIDO, RESTAURAR_RESPALDO,
]
MENSAJE_ERROR_AUDITORIA = "Error de Auditoría: No se puede completar la modificación sin registrar en la bitácora"

# Orígenes
ORIGEN_MANUAL = "Ingreso manual"
ORIGEN_CARGA_MASIVA = "Archivo de carga masiva CSV"
ORIGEN_ADMINISTRACION = "Administración"
ORIGEN_SEGURIDAD = "Seguridad"
ORIGEN_REPORTES = "Reportes tributarios"
ORIGEN_RESPALDOS = "Respaldos"

ORIGENES = [
    ORIGEN_MANUAL, ORIGEN_CARGA_MASIVA, ORIGEN_ADMINISTRACION, ORIGEN_SEGURIDAD, ORIGEN_REPORTES,
    ORIGEN_RESPALDOS,
]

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
    "propietario_id",
]


class ErrorAuditoria(Exception):
    """No se pudo registrar el evento de auditoría; la operación se revirtió."""


def tipo_error(error):
    """Cadena de tipos de una excepción y sus causas, sin sus mensajes.

    Para el log (informe 6.3/6.4, sin datos sensibles): el mensaje de un error
    de PostgreSQL puede traer en DETAIL los valores de la fila (RUT, montos,
    factores), así que en el log solo se deja el tipo, p. ej.
    "ErrorAuditoria<-IntegrityError".
    """
    tipos = []
    vistos = set()
    while error is not None and id(error) not in vistos and len(tipos) < 5:
        vistos.add(id(error))
        tipos.append(type(error).__name__)
        error = error.__cause__ or error.__context__
    return "<-".join(tipos)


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
