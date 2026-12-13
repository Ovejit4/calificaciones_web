"""Generación de reportes tributarios DJ 1949, DJ 1922 y Certificado 70 (RF-44 a RF-46).

########################################################################
#  FORMATO PROVISIONAL (D-16): el formato oficial del SII no está       #
#  confirmado. Cada tipo tiene su propia función generadora; cuando     #
#  se confirme el formato, se cambia solo la función de ese tipo y      #
#  COLUMNAS / validar_estructura.                                       #
########################################################################

Reglas vigentes:
- Elegibles: calificaciones visibles para el usuario (mismo ámbito y regla
  CORREDOR sobre BOLSA del mantenedor) cuyo ejercicio es el período pedido
  y cuyo estado es distinto de PENDIENTE.
- Se genera un reporte por corredora: si las elegibles son de varias
  corredoras, cada una tiene su archivo, su ReporteTributario y su hash. Así
  el Corredor solo ve y descarga los reportes de su corredora.
- Cada reporte se valida (columnas y valores), se guarda en el bucket
  privado de reportes, se registra con sus calificaciones
  (ReporteCalificacion) y deja un evento GENERAR_REPORTE en la bitácora, todo
  en una transacción. Si falla la validación o el almacenamiento, queda un
  ReporteTributario FALLIDO con el detalle del error y sin calificaciones.
- Formatos (I6 / HU-07): CSV y Excel (.xlsx, "formato SII": encabezados en
  negrita, anchos de columna y números como números). El Excel usa openpyxl,
  que se importa solo al generarlo.
- Filtro opcional por RUT de inversionista: limita las elegibles a ese RUT y
  queda guardado en ReporteTributario.rut_inversionista.
"""
import csv
import hashlib
import io
import logging
import os
import uuid
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from itertools import groupby

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from cargas import almacenamiento

from . import auditoria
from .exportacion import celda_csv, neutralizar_celda
from .models import FORMATOS_REPORTE, ReporteCalificacion, ReporteTributario
from .validadores import DECIMALES_FACTOR, FACTOR_MAX, FACTOR_MIN, normalizar_rut, validar_rut
from .vistas_mantenedor import calificaciones_visibles

logger = logging.getLogger(__name__)

TIPOS = dict(ReporteTributario.TIPOS)
FORMATO_CSV = "CSV"
FORMATO_XLSX = "XLSX"
FORMATOS = dict(FORMATOS_REPORTE)  # {FORMATO_CSV: "CSV", FORMATO_XLSX: "Excel (formato SII)"}
MIME_CSV = "text/csv"
MIME_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# Formato -> (tipo MIME del archivo, extensión).
ARCHIVOS = {FORMATO_CSV: (MIME_CSV, "csv"), FORMATO_XLSX: (MIME_XLSX, "xlsx")}
# Excel: formato de celda de los factores (hasta 8 decimales).
FORMATO_NUMERO_FACTOR = "0.00000000"
ANCHO_MINIMO_COLUMNA = 10
ANCHO_MAXIMO_COLUMNA = 40
ESTADO_NO_ELEGIBLE = "PENDIENTE"
BUCKET_REPORTES_POR_DEFECTO = "reportes"

# Bitácora: acción y origen de los reportes. Viven en auditoria para que el
# filtro de la bitácora los ofrezca.
GENERAR_REPORTE = auditoria.GENERAR_REPORTE
ORIGEN_REPORTES = auditoria.ORIGEN_REPORTES

COLUMNAS_BASE = ["RUT corredora", "RUT inversionista", "Ejercicio", "Instrumento", "Secuencia"]
COLUMNAS_FACTORES = [f"Factor {numero}" for numero in range(FACTOR_MIN, FACTOR_MAX + 1)]
# Formato provisional (D-16), igual para los tres tipos mientras no se confirme.
COLUMNAS = COLUMNAS_BASE + COLUMNAS_FACTORES

# Texto del proyecto 1. No se genera archivo; las Pendientes no son elegibles.
MENSAJE_SIN_ELEGIBLES = "No existen registros tributarios consolidados para el período seleccionado"


class ErrorReporte(Exception):
    """El reporte no cumple la estructura esperada."""


@dataclass
class ResultadoGeneracion:
    completados: list = field(default_factory=list)
    fallidos: list = field(default_factory=list)
    aviso: str = ""


def bucket_reportes():
    return os.environ.get("SUPABASE_BUCKET_REPORTES") or BUCKET_REPORTES_POR_DEFECTO


def reportes_visibles(usuario):
    """Corredor: solo los reportes de su corredora. Admin, Analista y Auditor: todos."""
    registros = ReporteTributario.objects.select_related("corredora", "generado_por")
    if usuario.rol == "CORREDOR":
        registros = registros.filter(corredora_id=usuario.corredora_id)
    return registros


def puede_ver_reporte(usuario, reporte):
    return usuario.rol != "CORREDOR" or reporte.corredora_id == usuario.corredora_id


def calificaciones_elegibles(usuario, periodo, rut_inversionista=""):
    """Calificaciones visibles del período con estado distinto de PENDIENTE.
    Con rut_inversionista (ya normalizado), solo las de ese inversionista."""
    # Los reportes oficiales solo usan registros compartidos: una personalización
    # privada de un Corredor nunca entra en un reporte de la corredora.
    elegibles = (
        calificaciones_visibles(usuario)
        .filter(ejercicio=periodo, propietario__isnull=True)
        .exclude(estado=ESTADO_NO_ELEGIBLE)
    )
    if rut_inversionista:
        elegibles = elegibles.filter(rut_inversionista=normalizar_rut(rut_inversionista))
    return elegibles


# --- Generadores por tipo: formato provisional (D-16) ---------------------

def _filas_provisionales(calificaciones):
    filas = []
    for calificacion in calificaciones:
        factores = {f.numero_factor: f.valor for f in calificacion.factores.all()}
        filas.append([
            calificacion.corredora.rut,
            calificacion.rut_inversionista,
            str(calificacion.ejercicio),
            calificacion.instrumento,
            str(calificacion.secuencia),
            *(
                "" if factores.get(numero) is None else format(factores[numero], "f")
                for numero in range(FACTOR_MIN, FACTOR_MAX + 1)
            ),
        ])
    return filas


def generar_dj1949(calificaciones):
    """DJ 1949. Formato provisional (D-16): una fila por calificación."""
    return list(COLUMNAS), _filas_provisionales(calificaciones)


def generar_dj1922(calificaciones):
    """DJ 1922. Formato provisional (D-16): una fila por calificación."""
    return list(COLUMNAS), _filas_provisionales(calificaciones)


def generar_cert70(calificaciones):
    """Certificado 70. Formato provisional (D-16): una fila por calificación."""
    return list(COLUMNAS), _filas_provisionales(calificaciones)


GENERADORES = {
    "DJ1949": generar_dj1949,
    "DJ1922": generar_dj1922,
    "CERT70": generar_cert70,
}


# --- Validación y archivo --------------------------------------------------

def validar_estructura(columnas, filas, periodo):
    """RF-45: revisa columnas y valores antes de guardar. Lanza ErrorReporte."""
    if list(columnas) != COLUMNAS:
        raise ErrorReporte("Las columnas del reporte no corresponden al formato esperado.")
    if not filas:
        raise ErrorReporte("El reporte no tiene filas.")
    for linea, fila in enumerate(filas, start=2):
        if len(fila) != len(COLUMNAS):
            raise ErrorReporte(f"Fila {linea}: tiene {len(fila)} columnas y se esperaban {len(COLUMNAS)}.")
        valores = dict(zip(COLUMNAS, fila))
        for columna in ("RUT corredora", "RUT inversionista"):
            try:
                validar_rut(valores[columna])
            except ValidationError:
                raise ErrorReporte(f"Fila {linea}: {columna} inválido.")
        if valores["Ejercicio"] != str(periodo):
            raise ErrorReporte(f"Fila {linea}: el ejercicio no corresponde al período {periodo}.")
        if not valores["Instrumento"].strip():
            raise ErrorReporte(f"Fila {linea}: falta el instrumento.")
        if not valores["Secuencia"].lstrip("-").isdigit():
            raise ErrorReporte(f"Fila {linea}: la secuencia no es un número entero.")
        for columna in COLUMNAS_FACTORES:
            texto = valores[columna]
            if texto == "":
                continue
            try:
                valor = Decimal(texto)
            except InvalidOperation:
                raise ErrorReporte(f"Fila {linea}: {columna} no es un número.")
            if not valor.is_finite() or valor < 0 or valor > 1 or (
                valor.normalize().as_tuple().exponent < -DECIMALES_FACTOR
            ):
                raise ErrorReporte(f"Fila {linea}: {columna} fuera de rango (0 a 1, hasta 8 decimales).")


def contenido_csv(columnas, filas):
    """CSV del reporte. Cada celda de texto se neutraliza contra la inyección de
    fórmulas (informe 6.3); los números (ejercicio, secuencia, factores) quedan igual."""
    salida = io.StringIO(newline="")
    escritor = csv.writer(salida, lineterminator="\r\n")
    escritor.writerow([celda_csv(columna) for columna in columnas])
    escritor.writerows([celda_csv(celda) for celda in fila] for fila in filas)
    return salida.getvalue().encode("utf-8")


COLUMNAS_ENTERAS = {"Ejercicio", "Secuencia"}


def _celda_xlsx(columna, texto):
    """Valor de una celda del Excel: los números como número y el texto
    neutralizado contra la inyección de fórmulas (informe 6.3)."""
    if columna in COLUMNAS_ENTERAS:
        return int(texto)
    if columna in COLUMNAS_FACTORES:
        return None if texto == "" else Decimal(texto)
    return neutralizar_celda(texto)


def contenido_xlsx(columnas, filas):
    """Excel del reporte (formato SII): una hoja con encabezados en negrita,
    anchos de columna según el contenido, enteros y factores como números
    (factores con formato 0.00000000) y el texto neutralizado."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font
        from openpyxl.utils import get_column_letter
    except ImportError as error:
        raise ErrorReporte("No está disponible la generación de Excel (falta openpyxl).") from error

    libro = Workbook()
    hoja = libro.active
    hoja.title = "Reporte"
    hoja.append([neutralizar_celda(columna) for columna in columnas])
    for celda in hoja[1]:
        celda.font = Font(bold=True)
    for fila in filas:
        hoja.append([_celda_xlsx(columna, texto) for columna, texto in zip(columnas, fila)])
    for indice, columna in enumerate(columnas, start=1):
        letra = get_column_letter(indice)
        if columna in COLUMNAS_FACTORES:
            for (celda,) in hoja.iter_rows(min_row=2, min_col=indice, max_col=indice):
                celda.number_format = FORMATO_NUMERO_FACTOR
        largo = max([len(columna)] + [len(str(fila[indice - 1])) for fila in filas])
        hoja.column_dimensions[letra].width = min(max(largo + 2, ANCHO_MINIMO_COLUMNA), ANCHO_MAXIMO_COLUMNA)
    hoja.freeze_panes = "A2"
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


GENERADORES_ARCHIVO = {FORMATO_CSV: contenido_csv, FORMATO_XLSX: contenido_xlsx}


def tipo_mime(formato):
    return ARCHIVOS.get(formato, ARCHIVOS[FORMATO_CSV])[0]


def extension(formato):
    return ARCHIVOS.get(formato, ARCHIVOS[FORMATO_CSV])[1]


def _ruta(reporte_tipo, periodo, corredora_id, formato=FORMATO_CSV):
    marca = timezone.now().strftime("%Y%m%d%H%M%S")
    return (
        f"reportes/{corredora_id}/{periodo}/{reporte_tipo}-{marca}-{uuid.uuid4().hex[:8]}.{extension(formato)}"
    )


def _registrar_fallido(usuario, tipo, periodo, formato, corredora, detalle, rut_inversionista=""):
    return ReporteTributario.objects.create(
        tipo=tipo, periodo=periodo, formato=formato, corredora=corredora, generado_por=usuario,
        rut_inversionista=rut_inversionista,
        creado_por=usuario, actualizado_por=usuario, estado_archivo="FALLIDO", detalle_error=detalle,
    )


def _generar_para_corredora(usuario, tipo, periodo, formato, corredora, calificaciones, rut_inversionista=""):
    columnas, filas = GENERADORES[tipo](calificaciones)
    validar_estructura(columnas, filas, periodo)
    contenido = GENERADORES_ARCHIVO[formato](columnas, filas)
    sha256 = hashlib.sha256(contenido).hexdigest()

    with transaction.atomic():
        reporte = ReporteTributario.objects.create(
            tipo=tipo, periodo=periodo, formato=formato, corredora=corredora, generado_por=usuario,
            rut_inversionista=rut_inversionista,
            creado_por=usuario, actualizado_por=usuario, sha256=sha256, estado_archivo="PENDIENTE",
        )
        ReporteCalificacion.objects.bulk_create([
            ReporteCalificacion(
                reporte=reporte, calificacion=calificacion, creado_por=usuario, actualizado_por=usuario,
            )
            for calificacion in calificaciones
        ])
        reporte.ruta_storage = almacenamiento.guardar_archivo(
            contenido, _ruta(tipo, periodo, corredora.pk, formato), bucket=bucket_reportes(),
            tipo_contenido=tipo_mime(formato),
        )
        reporte.estado_archivo = "COMPLETADO"
        reporte.save(update_fields=["ruta_storage", "estado_archivo", "actualizado_en"])
        try:
            auditoria.registrar_evento(
                usuario, GENERAR_REPORTE, ORIGEN_REPORTES,
                nuevo={
                    "reporte_id": reporte.pk, "tipo": tipo, "periodo": periodo, "formato": formato,
                    "corredora_id": corredora.pk, "sha256": sha256,
                    "rut_inversionista": rut_inversionista,
                    "calificaciones": [calificacion.pk for calificacion in calificaciones],
                },
            )
        except Exception as exc:
            raise auditoria.ErrorAuditoria(auditoria.MENSAJE_ERROR_AUDITORIA) from exc
    return reporte


def generar_reportes(usuario, tipo, periodo, formato=FORMATO_CSV, rut_inversionista=""):
    """Genera un reporte por corredora con las calificaciones elegibles
    (si se indica rut_inversionista, solo las de ese inversionista).

    Devuelve ResultadoGeneracion. Si no hay elegibles, no genera nada y deja
    el aviso MENSAJE_SIN_ELEGIBLES. Lanza auditoria.ErrorAuditoria si no se
    pudo registrar el evento (ese reporte no queda guardado).
    """
    if tipo not in GENERADORES:
        raise ValueError(f"Tipo de reporte desconocido: {tipo}")
    if formato not in FORMATOS:
        raise ValueError(f"Formato de reporte desconocido: {formato}")
    rut_inversionista = normalizar_rut(rut_inversionista) if rut_inversionista else ""
    elegibles = list(
        calificaciones_elegibles(usuario, periodo, rut_inversionista)
        .select_related("corredora")
        .prefetch_related("factores")
        .order_by("corredora__razon_social", "corredora_id", "instrumento", "secuencia", "rut_inversionista", "pk")
    )
    resultado = ResultadoGeneracion()
    if not elegibles:
        resultado.aviso = MENSAJE_SIN_ELEGIBLES
        return resultado

    for _, grupo in groupby(elegibles, key=lambda calificacion: calificacion.corredora_id):
        calificaciones = list(grupo)
        corredora = calificaciones[0].corredora
        try:
            reporte = _generar_para_corredora(
                usuario, tipo, periodo, formato, corredora, calificaciones, rut_inversionista,
            )
        except (ErrorReporte, almacenamiento.ErrorAlmacenamiento) as error:
            logger.error(
                "Reporte %s %s no generado para corredora_id=%s: %s", tipo, periodo, corredora.pk, error,
            )
            resultado.fallidos.append(
                _registrar_fallido(usuario, tipo, periodo, formato, corredora, str(error), rut_inversionista)
            )
        else:
            resultado.completados.append(reporte)
    return resultado


def leer_reporte(reporte):
    """Lee el archivo del reporte y verifica su hash. Lanza ErrorAlmacenamiento."""
    contenido = almacenamiento.leer_archivo(reporte.ruta_storage)
    if hashlib.sha256(contenido).hexdigest() != reporte.sha256:
        logger.error("El hash del reporte id=%s no coincide con el archivo guardado", reporte.pk)
        raise almacenamiento.ErrorAlmacenamiento("El archivo del reporte no coincide con el registrado.")
    return contenido
