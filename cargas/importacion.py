"""Carga masiva de calificaciones desde CSV (RF-29 a RF-33, RF-35).

- analizar_lote: valida el lote completo y cuenta altas y actualizaciones
  comparando por clave de negocio (corredora, ejercicio, mercado,
  instrumento, secuencia, origen). No guarda nada.
- preparar_archivo: guarda el CSV aprobado en el almacenamiento y registra un
  ArchivoImportacion PENDIENTE.
- importar_archivo: vuelve a leer y validar el lote y lo importa en una sola
  transacción. Si una fila falla no queda nada y el archivo queda FALLIDO.

La corredora del lote es siempre la del usuario autenticado (RF-32) y el
origen es "CORREDOR" (D-09). Las columnas que el modelo aún no guarda (Fecha,
Número de dividendo, Tipo sociedad, Valor histórico) solo se validan.
"""
import hashlib
import logging
from dataclasses import dataclass, field
from decimal import Decimal
from urllib.parse import quote

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.utils import timezone

from calificaciones import auditoria
from calificaciones.alertas import evaluar_alertas
from calificaciones.models import ArchivoImportacion, CalificacionTributaria
from calificaciones.validadores import normalizar_rut, validar_factores

from . import almacenamiento
from .csv_carga import (
    MAX_ERRORES_DETALLADOS, ErrorFila, leer_encabezado, mensaje_formato, normalizar_encabezado, prevalidar_csv,
)

logger = logging.getLogger(__name__)

ORIGEN_LOTE = "CORREDOR"
ESTADO_INICIAL = "PENDIENTE"
COLUMNAS_OBLIGATORIAS = ("Ejercicio", "Mercado", "Instrumento", "Secuencia", "RUT inversionista")
SECUENCIA_MAXIMA = 2_147_483_647
MENSAJE_YA_CARGADO = "Este archivo ya fue cargado."
MENSAJE_BITACORA = auditoria.MENSAJE_ERROR_AUDITORIA  # RF-36: mismo mensaje en todas las vistas


@dataclass
class RegistroLote:
    linea: int
    ejercicio: int
    mercado: str
    instrumento: str
    secuencia: int
    rut_inversionista: str
    factores: dict  # {numero: Decimal o None (celda vacía: elimina el factor)}

    @property
    def clave(self):
        return (self.ejercicio, self.mercado, self.instrumento, self.secuencia)


@dataclass
class Analisis:
    error_general: str = ""
    errores: list[ErrorFila] = field(default_factory=list)
    cantidad_errores: int = 0
    registros: list[RegistroLote] = field(default_factory=list)
    altas: int = 0
    actualizaciones: int = 0

    @property
    def tiene_errores(self):
        return bool(self.error_general or self.cantidad_errores)

    def agregar_error(self, linea, columna, campo, mensaje):
        if columna is not None and not mensaje.startswith("Formato de dato inválido"):
            mensaje = mensaje_formato(linea, columna, campo, mensaje)
        self.cantidad_errores += 1
        if len(self.errores) < MAX_ERRORES_DETALLADOS:
            self.errores.append(ErrorFila(linea, columna, campo, mensaje))

    def lineas_reporte(self):
        lineas = [self.error_general] if self.error_general else []
        for error in self.errores:
            # Los errores de celda ya traen la fila y la columna en el mensaje.
            lineas.append(error.mensaje if error.columna is not None else f"Línea {error.linea}: {error.mensaje}")
        omitidos = self.cantidad_errores - len(self.errores)
        if omitidos:
            lineas.append(f"Errores adicionales sin detalle: {omitidos}.")
        return lineas

    @property
    def enlace_reporte(self):
        return "data:text/plain;charset=utf-8," + quote("\n".join(self.lineas_reporte()))

    def reporte_json(self):
        """Contenido de ArchivoImportacion.reporte_errores."""
        return {
            "error_general": self.error_general,
            "cantidad_errores": self.cantidad_errores,
            "errores": [
                {"linea": e.linea, "columna": e.columna, "campo": e.campo, "mensaje": e.mensaje}
                for e in self.errores
            ],
        }


@dataclass
class ResultadoImportacion:
    analisis: Analisis
    completado: bool = False
    mensaje: str = ""
    altas: int = 0
    actualizaciones: int = 0


class _LoteRechazado(Exception):
    pass


def calcular_sha256(contenido):
    return hashlib.sha256(contenido).hexdigest()


def _decimal(valor):
    return Decimal(valor.strip().replace(",", "."))


def _desde_prevalidacion(prevalidacion):
    """Traslada los errores de formato de prevalidar_csv al análisis."""
    analisis = Analisis(error_general=prevalidacion.error_archivo)
    errores_encabezado = [
        f"columna {numero}: {columna.error}"
        for numero, columna in enumerate(prevalidacion.columnas, start=1)
        if columna.error
    ]
    if errores_encabezado and not analisis.error_general:
        analisis.error_general = "Encabezados con errores: " + "; ".join(errores_encabezado) + "."
    analisis.errores = list(prevalidacion.errores_filas)
    analisis.cantidad_errores = prevalidacion.cantidad_errores_filas
    return analisis


def _factores_vigentes(calificacion):
    if calificacion is None:
        return {}
    return {f.numero_factor: f.valor for f in calificacion.factores.all()}


def analizar_lote(contenido: bytes, corredora) -> Analisis:
    """Valida el lote completo para la corredora indicada. No guarda nada."""
    prevalidacion = prevalidar_csv(ContentFile(contenido, name="lote.csv"))
    if prevalidacion.tiene_errores:
        return _desde_prevalidacion(prevalidacion)

    analisis = Analisis()
    campos = [columna.campo for columna in prevalidacion.columnas]
    faltantes = [campo for campo in COLUMNAS_OBLIGATORIAS if campo not in campos]
    if faltantes:
        analisis.error_general = "Faltan columnas obligatorias para importar: " + ", ".join(faltantes) + "."
        return analisis

    posicion = {campo: indice for indice, campo in enumerate(campos)}
    columnas_factor = [
        (indice, int(campo.removeprefix("Factor ")))
        for indice, campo in enumerate(campos) if campo.startswith("Factor ")
    ]
    lector, _ = leer_encabezado(contenido.decode("utf-8-sig"))
    lineas_por_clave = {}
    while True:
        linea = lector.line_num + 1
        try:
            valores = next(lector)
        except StopIteration:
            break
        if not valores:
            continue
        valor = {campo: valores[indice].strip() for campo, indice in posicion.items()}
        vacios = [campo for campo in COLUMNAS_OBLIGATORIAS if not valor[campo]]
        for campo in vacios:
            analisis.agregar_error(linea, posicion[campo] + 1, campo, "Dato obligatorio para importar.")
        if vacios:
            continue
        secuencia = int(valor["Secuencia"])
        if secuencia > SECUENCIA_MAXIMA:
            analisis.agregar_error(
                linea, posicion["Secuencia"] + 1, "Secuencia", "La secuencia supera el máximo permitido."
            )
            continue
        registro = RegistroLote(
            linea=linea,
            ejercicio=int(valor["Ejercicio"]),
            mercado=valor["Mercado"],
            instrumento=valor["Instrumento"],
            secuencia=secuencia,
            rut_inversionista=normalizar_rut(valor["RUT inversionista"]),
            factores={
                numero: (_decimal(valores[indice]) if valores[indice].strip() else None)
                for indice, numero in columnas_factor
            },
        )
        if registro.clave in lineas_por_clave:
            analisis.agregar_error(
                linea, None, "",
                f"La clave de negocio se repite en el archivo (ya aparece en la línea {lineas_por_clave[registro.clave]}).",
            )
            continue
        lineas_por_clave[registro.clave] = linea
        analisis.registros.append(registro)

    existentes = {}
    if analisis.registros:
        consulta = CalificacionTributaria.objects.filter(
            corredora=corredora,
            propietario__isnull=True,
            origen=ORIGEN_LOTE,
            ejercicio__in={registro.ejercicio for registro in analisis.registros},
        ).prefetch_related("factores")
        existentes = {
            (c.ejercicio, c.mercado, c.instrumento, c.secuencia): c for c in consulta
        }

    for registro in analisis.registros:
        existente = existentes.get(registro.clave)
        # Las reglas de factores se revisan sobre el conjunto final (lo guardado
        # más los cambios), igual que guardar_con_factores.
        finales = _factores_vigentes(existente)
        for numero, valor in registro.factores.items():
            if valor is None:
                finales.pop(numero, None)
            else:
                finales[numero] = valor
        try:
            validar_factores(finales)
        except ValidationError as error:
            analisis.agregar_error(registro.linea, None, "", " ".join(error.messages))
            continue
        if existente is None:
            analisis.altas += 1
        else:
            analisis.actualizaciones += 1

    if analisis.tiene_errores:
        analisis.registros = []
        analisis.altas = analisis.actualizaciones = 0
    return analisis


def archivo_ya_cargado(corredora, sha256, excluir=None):
    consulta = ArchivoImportacion.objects.filter(corredora=corredora, sha256=sha256, estado="COMPLETADO")
    if excluir is not None:
        consulta = consulta.exclude(pk=excluir)
    return consulta.exists()


def preparar_archivo(contenido: bytes, usuario) -> ArchivoImportacion:
    """Guarda el CSV aprobado y deja un ArchivoImportacion PENDIENTE.

    Lanza almacenamiento.ErrorAlmacenamiento si no se pudo guardar (en ese
    caso no se crea ningún registro). Si ya hay uno PENDIENTE con el mismo
    contenido para la corredora, se reutiliza.
    """
    sha256 = calcular_sha256(contenido)
    pendiente = ArchivoImportacion.objects.filter(
        corredora_id=usuario.corredora_id, sha256=sha256, estado="PENDIENTE",
    ).order_by("-pk").first()
    if pendiente is not None:
        return pendiente
    ruta = f"{usuario.corredora_id}/{timezone.localdate().isoformat()}/{sha256}.csv"
    ruta_storage = almacenamiento.guardar_archivo(contenido, ruta)
    return ArchivoImportacion.objects.create(
        corredora_id=usuario.corredora_id,
        ruta_storage=ruta_storage,
        sha256=sha256,
        estado="PENDIENTE",
        creado_por=usuario,
        actualizado_por=usuario,
    )


def _marcar_fallido(archivo, analisis, usuario):
    """Se ejecuta fuera de la transacción revertida para que el registro quede."""
    ArchivoImportacion.objects.filter(pk=archivo.pk, estado="PENDIENTE").update(
        estado="FALLIDO",
        reporte_errores=analisis.reporte_json(),
        actualizado_por=usuario,
        actualizado_en=timezone.now(),
    )


def importar_archivo(archivo, usuario) -> ResultadoImportacion:
    """Relee, revalida e importa el lote en una sola transacción (RF-31).

    Puede lanzar almacenamiento.ErrorAlmacenamiento (el archivo sigue
    PENDIENTE) o auditoria.ErrorAuditoria (se revierte todo el lote y el
    archivo sigue PENDIENTE para reintentar).
    """
    if archivo.estado == "COMPLETADO" or archivo_ya_cargado(archivo.corredora_id, archivo.sha256, archivo.pk):
        return ResultadoImportacion(Analisis(), mensaje=MENSAJE_YA_CARGADO)
    if archivo.estado != "PENDIENTE":
        return ResultadoImportacion(
            Analisis(), mensaje="Este archivo ya fue procesado con errores. Corrígelo y súbelo de nuevo.",
        )

    contenido = almacenamiento.leer_archivo(archivo.ruta_storage)
    if calcular_sha256(contenido) != archivo.sha256:
        analisis = Analisis(error_general="El archivo almacenado no coincide con el archivo prevalidado.")
    else:
        analisis = analizar_lote(contenido, archivo.corredora_id)
    if analisis.tiene_errores:
        _marcar_fallido(archivo, analisis, usuario)
        return ResultadoImportacion(analisis, mensaje="El lote tiene errores. No se importó ninguna fila.")

    altas = actualizaciones = 0
    guardadas = []
    try:
        with transaction.atomic():
            bloqueado = ArchivoImportacion.objects.select_for_update().get(pk=archivo.pk)
            if bloqueado.estado != "PENDIENTE" or archivo_ya_cargado(bloqueado.corredora_id, bloqueado.sha256, bloqueado.pk):
                return ResultadoImportacion(Analisis(), mensaje=MENSAJE_YA_CARGADO)
            for registro in analisis.registros:
                calificacion = CalificacionTributaria.objects.filter(
                    corredora_id=bloqueado.corredora_id,
                    propietario__isnull=True,
                    origen=ORIGEN_LOTE,
                    ejercicio=registro.ejercicio,
                    mercado=registro.mercado,
                    instrumento=registro.instrumento,
                    secuencia=registro.secuencia,
                ).first()
                nueva = calificacion is None
                if nueva:
                    calificacion = CalificacionTributaria(
                        corredora_id=bloqueado.corredora_id,
                        origen=ORIGEN_LOTE,
                        ejercicio=registro.ejercicio,
                        mercado=registro.mercado,
                        instrumento=registro.instrumento,
                        secuencia=registro.secuencia,
                        estado=ESTADO_INICIAL,
                    )
                calificacion.rut_inversionista = registro.rut_inversionista
                calificacion.archivo_origen = bloqueado
                try:
                    calificacion.guardar_con_factores(
                        registro.factores, None, usuario=usuario, origen=auditoria.ORIGEN_CARGA_MASIVA,
                    )
                except ValidationError as error:
                    analisis.agregar_error(registro.linea, None, "", " ".join(error.messages))
                    continue
                except IntegrityError:
                    analisis.agregar_error(
                        registro.linea, None, "", "No se pudo guardar: la clave de negocio ya existe.",
                    )
                    continue
                guardadas.append(calificacion)
                if nueva:
                    altas += 1
                else:
                    actualizaciones += 1
            if analisis.tiene_errores:
                raise _LoteRechazado
            # Alertas (RF-47) cuando ya está guardado todo el lote: si el archivo
            # trae dos ejercicios del mismo instrumento se compara con el nuevo.
            # Un fallo de la bitácora revierte el lote completo.
            for calificacion in guardadas:
                evaluar_alertas(calificacion, usuario, origen=auditoria.ORIGEN_CARGA_MASIVA)

            bloqueado.estado = "COMPLETADO"
            bloqueado.reporte_errores = None
            bloqueado.actualizado_por = usuario
            bloqueado.save()
            try:
                auditoria.registrar_evento(
                    usuario,
                    auditoria.CARGA_MASIVA,
                    auditoria.ORIGEN_CARGA_MASIVA,
                    nuevo={
                        "archivo_id": bloqueado.pk,
                        "sha256": bloqueado.sha256,
                        "altas": altas,
                        "actualizaciones": actualizaciones,
                    },
                )
            except Exception as error:
                raise auditoria.ErrorAuditoria(MENSAJE_BITACORA) from error
    except _LoteRechazado:
        _marcar_fallido(archivo, analisis, usuario)
        return ResultadoImportacion(analisis, mensaje="El lote tiene errores. No se importó ninguna fila.")

    logger.info(
        "Carga masiva completada: archivo_id=%s usuario_id=%s altas=%s actualizaciones=%s",
        archivo.pk, usuario.pk, altas, actualizaciones,
    )
    return ResultadoImportacion(
        analisis, completado=True, mensaje="Carga completada.", altas=altas, actualizaciones=actualizaciones,
    )
