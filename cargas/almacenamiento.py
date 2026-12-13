"""Almacenamiento de los archivos de carga masiva (RF-33).

Los CSV se guardan en un bucket privado de Supabase Storage. Variables:
- SUPABASE_URL: URL del proyecto (la misma que usa calificaciones/acceso.py).
- SUPABASE_SERVICE_KEY: clave de servicio; si falta se usa SUPABASE_KEY.
- SUPABASE_BUCKET_CARGAS: bucket privado (por defecto "cargas-csv").
  Otros módulos pueden indicar su propio bucket con el parámetro bucket de
  guardar_archivo (por ejemplo los reportes tributarios, RF-45).

Si Supabase no está configurado y DEBUG=True, los archivos se guardan en
BASE_DIR/almacenamiento_local (ignorada por git). Con DEBUG=False y sin
configuración, se lanza ErrorAlmacenamiento y no se guarda nada.
"""
import logging
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from django.conf import settings

logger = logging.getLogger(__name__)

BUCKET_POR_DEFECTO = "cargas-csv"
PREFIJO_LOCAL = "local:"
CARPETA_LOCAL = "almacenamiento_local"
MENSAJE_SIN_CONFIGURAR = (
    "El almacenamiento de archivos no está configurado. No se guardó nada."
)
MENSAJE_FALLO = "No se pudo guardar el archivo en el almacenamiento. No se guardó nada."
MENSAJE_FALLO_LECTURA = "No se pudo leer el archivo desde el almacenamiento. No se guardó nada."


class ErrorAlmacenamiento(Exception):
    """El archivo no se pudo guardar o leer."""


def _configuracion(bucket=None):
    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    clave = os.environ.get("SUPABASE_SERVICE_KEY") or os.environ.get("SUPABASE_KEY", "")
    bucket = bucket or os.environ.get("SUPABASE_BUCKET_CARGAS") or BUCKET_POR_DEFECTO
    if url and clave:
        return url, clave, bucket
    return None


def _url_objeto(url, bucket, ruta, autenticado=False):
    tramo = "object/authenticated" if autenticado else "object"
    return f"{url}/storage/v1/{tramo}/{quote(bucket)}/{quote(ruta)}"


def _ruta_local(ruta):
    base = (Path(settings.BASE_DIR) / CARPETA_LOCAL).resolve()
    destino = (base / ruta).resolve()
    if base not in destino.parents:
        raise ErrorAlmacenamiento(MENSAJE_FALLO)
    return destino


def guardar_archivo(contenido: bytes, ruta: str, bucket: str | None = None, tipo_contenido: str = "text/csv") -> str:
    """Guarda el contenido y devuelve la referencia para ruta_storage.

    bucket: bucket privado de destino; si se omite, el de las cargas CSV.
    """
    configuracion = _configuracion(bucket)
    if configuracion is None:
        if not settings.DEBUG:
            logger.error("Carga masiva sin almacenamiento: faltan SUPABASE_URL o la clave")
            raise ErrorAlmacenamiento(MENSAJE_SIN_CONFIGURAR)
        destino = _ruta_local(ruta)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(contenido)
        return PREFIJO_LOCAL + ruta

    url, clave, bucket = configuracion
    peticion = Request(
        _url_objeto(url, bucket, ruta),
        data=contenido,
        method="POST",
        headers={
            "apikey": clave,
            "Authorization": f"Bearer {clave}",
            "Content-Type": tipo_contenido,
            "x-upsert": "true",
        },
    )
    try:
        with urlopen(peticion, timeout=20):
            pass
    except HTTPError as error:
        logger.error("Supabase Storage rechazó el archivo, código: %s", error.code)
        raise ErrorAlmacenamiento(MENSAJE_FALLO) from error
    except URLError as error:
        logger.error("No se pudo conectar con Supabase Storage: %s", error.reason)
        raise ErrorAlmacenamiento(MENSAJE_FALLO) from error
    return f"{bucket}/{ruta}"


def leer_archivo(ruta_storage: str) -> bytes:
    """Lee un archivo guardado con guardar_archivo."""
    if ruta_storage.startswith(PREFIJO_LOCAL):
        try:
            return _ruta_local(ruta_storage[len(PREFIJO_LOCAL):]).read_bytes()
        except OSError as error:
            raise ErrorAlmacenamiento(MENSAJE_FALLO_LECTURA) from error

    configuracion = _configuracion()
    if configuracion is None:
        raise ErrorAlmacenamiento(MENSAJE_SIN_CONFIGURAR)
    url, clave, _ = configuracion
    bucket, _, ruta = ruta_storage.partition("/")
    peticion = Request(
        _url_objeto(url, bucket, ruta, autenticado=True),
        headers={"apikey": clave, "Authorization": f"Bearer {clave}"},
    )
    try:
        with urlopen(peticion, timeout=20) as respuesta:
            return respuesta.read()
    except HTTPError as error:
        logger.error("Supabase Storage no entregó el archivo, código: %s", error.code)
        raise ErrorAlmacenamiento(MENSAJE_FALLO_LECTURA) from error
    except URLError as error:
        logger.error("No se pudo conectar con Supabase Storage: %s", error.reason)
        raise ErrorAlmacenamiento(MENSAJE_FALLO_LECTURA) from error
