"""Respaldos de los datos de la aplicación (RF-54 a RF-57).

Contenido: respaldo lógico (no pg_dump, que no existe en Vercel). Se
serializan con django.core.serializers las tablas de negocio de MODELOS_RESPALDO,
se comprimen con gzip y se guardan en un bucket privado de Supabase Storage
(SUPABASE_BUCKET_RESPALDOS, por defecto "respaldos"). Se registran el sha256 y
el tamaño del archivo para verificar su integridad al restaurar.

Cifrado (HU-09, informe 6.3): antes de subirlo, el archivo se cifra con
AES-256-GCM (cryptography.hazmat.primitives.ciphers.aead.AESGCM). El archivo
guardado es: nonce aleatorio de 12 bytes + texto cifrado con su etiqueta GCM.
El sha256 y el tamaño registrados son los del archivo cifrado. La clave de 32
bytes viene de la variable de entorno RESPALDO_CLAVE, codificada en base64
urlsafe. Para generarla:

    py -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"

Se configura en Vercel (y en el .env local) y se guarda también fuera del
sistema: sin ella no se puede restaurar ningún respaldo. Sin RESPALDO_CLAVE (o
con una clave inválida, o sin el paquete cryptography) el respaldo queda
FALLIDO con el motivo y no se sube nada en claro.

Programación (HU-09: copia a la medianoche): Vercel Cron llama dos veces al día al
endpoint (vercel.json, "0 3 * * *" y "0 4 * * *" UTC: medianoche de Santiago
en horario de verano y de invierno; el plan Hobby solo admite crons diarios) y el respaldo PROGRAMADO solo se genera si
la hora local de America/Santiago es 00 (o 01 el día del cambio de horario en
que la hora 00 no existe) y aún no hay un PROGRAMADO COMPLETADO ese día local.
Si no, la llamada responde "omitido". El comando `manage.py respaldar` aplica
la misma regla y acepta --forzar.

Fallos (RF-56): el respaldo queda FALLIDO con el detalle del error, se
registra RESPALDO_FALLIDO en la bitácora y se envía una alerta crítica por
correo a SOPORTE_EMAIL (o, si falta, a los Administradores activos).

Restauración (RF-55), limitaciones:
- Solo se restaura el último respaldo COMPLETADO y solo si su sha256 coincide.
- Todo ocurre en una transacción: si algo falla no cambia nada.
- Calificaciones, factores, montos, cargas, reportes y alertas se reemplazan
  por los del respaldo (se pierde lo creado después del respaldo).
- Corredoras y usuarios se restauran por actualización: los que están en el
  respaldo vuelven a su estado respaldado y los creados después se conservan.
  La fila del Administrador que restaura no se modifica, para no dejarlo
  fuera del sistema. Un choque de RUT o correo con un registro creado después
  del respaldo hace fallar la restauración completa.
- La bitácora de auditoría se respalda pero nunca se restaura ni se borra
  (es inmutable, RF-37). Las cuentas de Supabase Auth no forman parte del
  respaldo, ni tampoco los archivos CSV o reportes guardados en Storage.
"""
import base64
import binascii
import gzip
import hashlib
import json
import logging
import os
from datetime import datetime, time, timedelta
from datetime import timezone as dt_timezone

from django.core import serializers
from django.core.mail import send_mail
from django.core.management.color import no_style
from django.db import connection, transaction
from django.utils import timezone

from cargas import almacenamiento

from . import auditoria
from .models import (
    Alerta, ArchivoImportacion, BitacoraAuditoria, CalificacionTributaria, Corredora,
    FactorCalificacion, MontoCalificacion, ReporteCalificacion, ReporteTributario, Respaldo, Usuario,
)

logger = logging.getLogger(__name__)

VERSION_FORMATO = 1
BUCKET_POR_DEFECTO = "respaldos"
CIFRADO = "AES-256-GCM (clave RESPALDO_CLAVE)"
# Respaldos anteriores al cifrado propio: se guardaban sin cifrar (gzip) y
# todavía se pueden restaurar, siempre verificando su sha256.
CIFRADO_ANTERIOR = "AES-256 en reposo (Supabase Storage)"
VARIABLE_CLAVE = "RESPALDO_CLAVE"
LARGO_CLAVE = 32
LARGO_NONCE = 12
LARGO_ETIQUETA = 16
# Datos asociados (no secretos) que también autentica GCM.
DATOS_ASOCIADOS = b"nuam-respaldo-v1"
HORA_PROGRAMADA = 0
LARGO_MAXIMO_ERROR = 2000

# Orden de serialización: primero las tablas referenciadas.
MODELOS_RESPALDO = [
    Corredora, Usuario, ArchivoImportacion, CalificacionTributaria, MontoCalificacion,
    FactorCalificacion, ReporteTributario, ReporteCalificacion, Alerta, BitacoraAuditoria,
]
# Se restauran por actualización, sin borrar a los que no están en el respaldo.
MODELOS_ACTUALIZAR = [Corredora, Usuario]
# Se reemplazan por completo, en este orden de inserción (padres primero).
MODELOS_REEMPLAZAR = [
    ArchivoImportacion, CalificacionTributaria, MontoCalificacion, FactorCalificacion,
    Alerta, ReporteTributario, ReporteCalificacion,
]
# Nunca se restaura (RF-37).
MODELOS_NO_RESTAURAR = [BitacoraAuditoria]

MENSAJE_SIN_RESPALDO = "No hay un respaldo completado para restaurar."
MENSAJE_INTEGRIDAD = "El archivo del respaldo no coincide con su sha256: no se restauró nada."
MENSAJE_FORMATO = "El archivo del respaldo no tiene un formato válido: no se restauró nada."
MENSAJE_FALLO_RESTAURAR = "No se pudo restaurar el respaldo: no se cambió nada."
# Motivos de ErrorCifrado (nunca incluyen la clave).
MENSAJE_SIN_CLAVE = f"Falta la variable de entorno {VARIABLE_CLAVE} (clave AES-256 en base64 urlsafe)"
MENSAJE_CLAVE_INVALIDA = f"La variable {VARIABLE_CLAVE} no es una clave de 32 bytes en base64 urlsafe"
MENSAJE_SIN_CRYPTOGRAPHY = "Falta el paquete cryptography para cifrar o descifrar el respaldo"
SUFIJO_NO_RESPALDADO = ": no se generó ni se subió el respaldo."
SUFIJO_NO_RESTAURADO = ": no se restauró nada."
MENSAJE_DESCIFRADO = (
    "No se pudo descifrar el respaldo (clave distinta o archivo alterado): no se restauró nada."
)


class ErrorRestauracion(Exception):
    """La restauración no se pudo completar; no se cambió nada."""


class ErrorCifrado(Exception):
    """Falta la clave o la dependencia para cifrar o descifrar. El mensaje es
    fijo (no incluye la clave)."""


def clave_respaldo():
    """Clave AES-256 desde RESPALDO_CLAVE (base64 urlsafe, 32 bytes)."""
    texto = os.environ.get(VARIABLE_CLAVE, "").strip()
    if not texto:
        raise ErrorCifrado(MENSAJE_SIN_CLAVE)
    try:
        clave = base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))
    except (binascii.Error, ValueError):
        raise ErrorCifrado(MENSAJE_CLAVE_INVALIDA) from None
    if len(clave) != LARGO_CLAVE:
        raise ErrorCifrado(MENSAJE_CLAVE_INVALIDA)
    return clave


def _aesgcm(clave):
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        raise ErrorCifrado(MENSAJE_SIN_CRYPTOGRAPHY) from None
    return AESGCM(clave)


def cifrar(contenido, clave):
    """nonce aleatorio de 12 bytes + AES-256-GCM(contenido)."""
    nonce = os.urandom(LARGO_NONCE)
    return nonce + _aesgcm(clave).encrypt(nonce, contenido, DATOS_ASOCIADOS)


def descifrar(datos, clave):
    """Descifra y verifica la etiqueta GCM. Lanza ErrorRestauracion si falla."""
    cifrador = _aesgcm(clave)
    if len(datos) < LARGO_NONCE + LARGO_ETIQUETA:
        raise ErrorRestauracion(MENSAJE_FORMATO)
    from cryptography.exceptions import InvalidTag

    try:
        return cifrador.decrypt(datos[:LARGO_NONCE], datos[LARGO_NONCE:], DATOS_ASOCIADOS)
    except InvalidTag:
        raise ErrorRestauracion(MENSAJE_DESCIFRADO) from None


def bucket_respaldos():
    return os.environ.get("SUPABASE_BUCKET_RESPALDOS") or BUCKET_POR_DEFECTO


def _etiqueta(modelo):
    return modelo._meta.label_lower


def generar_contenido():
    """Serializa las tablas de negocio y devuelve el JSON comprimido con gzip."""
    tablas = {}
    for modelo in MODELOS_RESPALDO:
        consulta = modelo._default_manager.order_by("pk") if modelo is not ReporteCalificacion else (
            modelo._default_manager.order_by("reporte_id", "calificacion_id")
        )
        tablas[_etiqueta(modelo)] = json.loads(serializers.serialize("json", consulta))
    documento = {
        "version": VERSION_FORMATO,
        "generado_en": timezone.now().isoformat(),
        "tablas": tablas,
    }
    texto = json.dumps(documento, ensure_ascii=False, separators=(",", ":"))
    return gzip.compress(texto.encode("utf-8"))


def _detalle(error):
    texto = str(error) or type(error).__name__
    if isinstance(error, ErrorCifrado):
        texto += SUFIJO_NO_RESPALDADO
    elif not isinstance(error, almacenamiento.ErrorAlmacenamiento):
        texto = f"{type(error).__name__}: {texto}"
    return texto[:LARGO_MAXIMO_ERROR]


def _datos_evento(respaldo):
    return {
        "respaldo_id": respaldo.pk,
        "tipo": respaldo.tipo,
        "fecha": respaldo.fecha.isoformat(),
        "estado": respaldo.estado,
        "solicitado_por": respaldo.solicitado_por_id,
        "sha256": respaldo.sha256,
        "tamano_bytes": respaldo.tamano_bytes,
        "detalle_error": respaldo.detalle_error,
    }


def _registrar(respaldo, accion):
    """Deja el evento en la bitácora; si falla, solo queda en el log.

    El autor es quien pidió el respaldo; el programado no tiene autor
    (usuario None, se muestra como "Sistema", informe 5.1)."""
    try:
        with transaction.atomic():
            auditoria.registrar_evento(respaldo.solicitado_por, accion, auditoria.ORIGEN_RESPALDOS, nuevo=_datos_evento(respaldo))
    except Exception as error:
        logger.error(
            "No se pudo registrar %s del respaldo id=%s en la bitácora: error=%s",
            accion, respaldo.pk, auditoria.tipo_error(error),
        )


def destinatarios_soporte():
    soporte = os.environ.get("SOPORTE_EMAIL", "").strip()
    if soporte:
        return [correo.strip() for correo in soporte.split(",") if correo.strip()]
    return list(
        Usuario.objects.filter(rol="ADMIN", is_active=True).exclude(email="").values_list("email", flat=True)
    )


def notificar_fallo(respaldo):
    """Alerta crítica por correo (RF-56). Si el correo falla, solo se registra en el log.

    Devuelve True si se envió; en ese caso marca respaldo.soporte_notificado
    (la pantalla muestra "Falló · soporte notificado")."""
    destinatarios = destinatarios_soporte()
    if not destinatarios:
        logger.error("Respaldo id=%s fallido y sin destinatarios para la alerta", respaldo.pk)
        return False
    fecha = timezone.localtime(respaldo.fecha)
    asunto = f"[CRÍTICO] Falló el respaldo NUAM del {fecha:%d-%m-%Y %H:%M}"
    mensaje = (
        f"El respaldo {respaldo.get_tipo_display().lower()} id={respaldo.pk} "
        f"del {fecha:%d-%m-%Y %H:%M} falló.\n\n"
        f"Detalle: {respaldo.detalle_error}\n\n"
        "Revise la pantalla Respaldos del Mantenedor de Calificaciones Tributarias y use «Reintentar»."
    )
    try:
        send_mail(asunto, mensaje, None, destinatarios)
    except Exception as error:
        # Sin traza: un error SMTP puede incluir las direcciones de correo.
        logger.error(
            "No se pudo enviar la alerta del respaldo fallido id=%s: error=%s", respaldo.pk, auditoria.tipo_error(error),
        )
        return False
    respaldo.soporte_notificado = True
    respaldo.save(update_fields=["soporte_notificado"])
    return True


def ejecutar_respaldo(tipo, usuario=None, respaldo=None):
    """Crea (o reintenta, si se entrega respaldo) un respaldo y lo devuelve
    COMPLETADO o FALLIDO. No lanza excepciones por fallos del respaldo."""
    if respaldo is None:
        respaldo = Respaldo.objects.create(tipo=tipo, solicitado_por=usuario, estado="EN_CURSO")
    else:
        respaldo.estado = "EN_CURSO"
        respaldo.fecha = timezone.now()
        respaldo.detalle_error = ""
        respaldo.soporte_notificado = False
        if usuario is not None:
            respaldo.solicitado_por = usuario
        respaldo.save()

    try:
        # La clave se valida antes de serializar: sin clave no se sube nada en claro.
        clave = clave_respaldo()
        _aesgcm(clave)
        contenido = cifrar(generar_contenido(), clave)
        resumen = hashlib.sha256(contenido).hexdigest()
        ruta = f"{respaldo.fecha:%Y/%m}/respaldo_{respaldo.fecha:%Y%m%d_%H%M%S}_{respaldo.pk}.json.gz.enc"
        ruta_storage = almacenamiento.guardar_archivo(
            contenido, ruta, bucket=bucket_respaldos(), tipo_contenido="application/octet-stream",
        )
    except Exception as error:
        logger.error("Falló el respaldo id=%s: error=%s", respaldo.pk, auditoria.tipo_error(error))
        respaldo.estado = "FALLIDO"
        respaldo.detalle_error = _detalle(error)
        respaldo.save(update_fields=["estado", "detalle_error"])
        _registrar(respaldo, auditoria.RESPALDO_FALLIDO)
        notificar_fallo(respaldo)
        return respaldo

    respaldo.estado = "COMPLETADO"
    respaldo.ruta_storage = ruta_storage
    respaldo.sha256 = resumen
    respaldo.tamano_bytes = len(contenido)
    respaldo.cifrado = CIFRADO
    respaldo.save(update_fields=["estado", "ruta_storage", "sha256", "tamano_bytes", "cifrado"])
    _registrar(respaldo, auditoria.RESPALDO)
    return respaldo


def _hora_00_existe(fecha_local):
    """False el día del cambio de horario en que la hora 00 no existe en
    America/Santiago (el reloj salta de 23:59 a 01:00)."""
    zona = timezone.get_current_timezone()
    medianoche = datetime.combine(fecha_local, time(HORA_PROGRAMADA), tzinfo=zona)
    # Ida y vuelta por UTC: una hora inexistente se normaliza (00:00 -> 01:00).
    return medianoche.astimezone(dt_timezone.utc).astimezone(zona).hour == HORA_PROGRAMADA


def motivo_omitir_programado(ahora=None):
    """None si corresponde generar el respaldo PROGRAMADO ahora; si no, el motivo.

    Corresponde a la hora 00 local (o a la 01 si ese día no existió la 00) y
    solo si aún no hay un PROGRAMADO COMPLETADO ese día local.
    """
    local = timezone.localtime(ahora)
    hora_valida = local.hour == HORA_PROGRAMADA or (
        local.hour == HORA_PROGRAMADA + 1 and not _hora_00_existe(local.date())
    )
    if not hora_valida:
        return f"fuera de la hora programada (son las {local:%H:%M} en America/Santiago)"
    # Límites del día local como datetime (usa ix_respaldo_estado_fecha).
    zona = timezone.get_current_timezone()
    inicio = datetime.combine(local.date(), time.min, tzinfo=zona)
    fin = datetime.combine(local.date() + timedelta(days=1), time.min, tzinfo=zona)
    if Respaldo.objects.filter(tipo="PROGRAMADO", estado="COMPLETADO", fecha__gte=inicio, fecha__lt=fin).exists():
        return f"ya existe un respaldo programado completado el {local:%d-%m-%Y}"
    return None


def proximo_programado(ahora=None):
    """Próxima medianoche de America/Santiago (indicador "Próximo respaldo
    automático" de image29). Si ese día no existe la hora 00 (cambio de
    horario) Vercel Cron lo genera a la 01; el indicador sigue mostrando 00:00."""
    manana = timezone.localtime(ahora).date() + timedelta(days=1)
    return datetime.combine(manana, time(HORA_PROGRAMADA), tzinfo=timezone.get_current_timezone())


def ultimo_completado():
    return Respaldo.objects.filter(estado="COMPLETADO").order_by("-fecha", "-pk").first()


def _leer_documento(respaldo):
    cifrado = respaldo.cifrado != CIFRADO_ANTERIOR
    if cifrado:
        try:
            clave = clave_respaldo()
            _aesgcm(clave)
        except ErrorCifrado as error:
            raise ErrorRestauracion(f"{error}{SUFIJO_NO_RESTAURADO}") from None
    try:
        contenido = almacenamiento.leer_archivo(respaldo.ruta_storage)
    except almacenamiento.ErrorAlmacenamiento as error:
        raise ErrorRestauracion(
            "No se pudo leer el archivo del respaldo desde el almacenamiento: no se restauró nada."
        ) from error
    if hashlib.sha256(contenido).hexdigest() != respaldo.sha256:
        raise ErrorRestauracion(MENSAJE_INTEGRIDAD)
    if cifrado:
        contenido = descifrar(contenido, clave)
    try:
        documento = json.loads(gzip.decompress(contenido).decode("utf-8"))
    except (OSError, EOFError, UnicodeDecodeError, ValueError) as error:
        raise ErrorRestauracion(MENSAJE_FORMATO) from error
    if not isinstance(documento, dict) or documento.get("version") != VERSION_FORMATO:
        raise ErrorRestauracion(MENSAJE_FORMATO)
    tablas = documento.get("tablas")
    if not isinstance(tablas, dict) or any(
        not isinstance(tablas.get(_etiqueta(modelo)), list) for modelo in MODELOS_ACTUALIZAR + MODELOS_REEMPLAZAR
    ):
        raise ErrorRestauracion(MENSAJE_FORMATO)
    return tablas


def _guardar(tablas, modelo, omitir_pk=None):
    objetos = serializers.deserialize("python", tablas[_etiqueta(modelo)])
    for objeto in objetos:
        if type(objeto.object) is not modelo:
            raise ErrorRestauracion(MENSAJE_FORMATO)
        if omitir_pk is not None and objeto.object.pk == omitir_pk:
            continue
        objeto.save()


def _reiniciar_secuencias():
    """En PostgreSQL deja las secuencias detrás del mayor id insertado."""
    modelos = [m for m in MODELOS_ACTUALIZAR + MODELOS_REEMPLAZAR if m is not ReporteCalificacion]
    sentencias = connection.ops.sequence_reset_sql(no_style(), modelos)
    if sentencias:
        with connection.cursor() as cursor:
            for sentencia in sentencias:
                cursor.execute(sentencia)


def restaurar_ultimo(usuario):
    """Restaura el último respaldo COMPLETADO (RF-55) y lo devuelve.

    Lanza ErrorRestauracion si no se pudo; en ese caso no cambia nada.
    """
    respaldo = ultimo_completado()
    if respaldo is None:
        raise ErrorRestauracion(MENSAJE_SIN_RESPALDO)
    tablas = _leer_documento(respaldo)
    try:
        with transaction.atomic():
            # Borrado de hijos a padres (respeta PROTECT); la bitácora no se toca.
            for modelo in reversed(MODELOS_REEMPLAZAR):
                modelo._default_manager.all().delete()
            for modelo in MODELOS_ACTUALIZAR:
                _guardar(tablas, modelo, omitir_pk=usuario.pk if modelo is Usuario else None)
            for modelo in MODELOS_REEMPLAZAR:
                _guardar(tablas, modelo)
            _reiniciar_secuencias()
            auditoria.registrar_o_revertir(
                usuario, auditoria.RESTAURAR_RESPALDO, auditoria.ORIGEN_RESPALDOS,
                nuevo={"respaldo_id": respaldo.pk, "fecha": respaldo.fecha.isoformat(), "sha256": respaldo.sha256},
            )
    except ErrorRestauracion:
        raise
    except auditoria.ErrorAuditoria as error:
        raise ErrorRestauracion(auditoria.MENSAJE_ERROR_AUDITORIA) from error
    except Exception as error:
        logger.error("Falló la restauración del respaldo id=%s: error=%s", respaldo.pk, auditoria.tipo_error(error))
        raise ErrorRestauracion(MENSAJE_FALLO_RESTAURAR) from error
    return respaldo


def tamano_legible(cantidad):
    if not cantidad:
        return "—"
    valor = float(cantidad)
    for unidad in ("B", "KB", "MB", "GB"):
        if valor < 1024 or unidad == "GB":
            if unidad == "B":
                return f"{int(valor)} B"
            return f"{valor:.1f} {unidad}".replace(".", ",")
        valor /= 1024
    return f"{valor:.1f} GB"
