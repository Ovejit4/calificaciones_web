import csv
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal
from io import StringIO
from pathlib import PurePath
from urllib.parse import quote

from django.core.exceptions import ValidationError

from calificaciones.validadores import MERCADO_MAX_CARACTERES, normalizar_rut


CAMPOS_REFERENCIA = (
    "Ejercicio",
    "Mercado",
    "Instrumento",
    "Fecha",
    "Secuencia",
    "Número de dividendo",
    "Tipo sociedad",
    "Valor histórico",
    "RUT inversionista",
    *(f"Factor {numero}" for numero in range(8, 38)),
)
LIMITE_BYTES = 1024 * 1024
MAX_COLUMNAS = 100
MAX_FILAS_VISTA_PREVIA = 10
MAX_ERRORES_DETALLADOS = 100
DECIMAL = re.compile(r"[+-]?[0-9]+(?:[.,]([0-9]+))?")
ENTERO_CORTO = re.compile(r"[0-9]{1,10}")


def normalizar_encabezado(etiqueta):
    descompuesto = unicodedata.normalize("NFKD", etiqueta.casefold())
    sin_tildes = "".join(letra for letra in descompuesto if not unicodedata.combining(letra))
    return " ".join(sin_tildes.split())


ETIQUETAS_POR_CLAVE = {
    normalizar_encabezado(etiqueta): etiqueta for etiqueta in CAMPOS_REFERENCIA
}


@dataclass
class Columna:
    etiqueta: str
    campo: str = ""
    error: str = ""


def mensaje_formato(linea, columna, campo, detalle=""):
    """Texto del proyecto 1 para un dato con error en una celda del CSV:
    "Formato de dato inválido en la fila X, columna Y", más el campo y el
    detalle, p. ej. "... columna 9 (Factor 8): se espera un número decimal"."""
    texto = f"Formato de dato inválido en la fila {linea}, columna {columna}"
    if campo:
        texto += f" ({campo})"
    detalle = detalle.strip().rstrip(".")
    if detalle:
        # Minúscula inicial, salvo siglas como "RUT".
        if not detalle[1:2].isupper():
            detalle = detalle[:1].lower() + detalle[1:]
        texto += ": " + detalle
    return texto


@dataclass
class ErrorFila:
    linea: int
    columna: int | None
    campo: str
    mensaje: str


@dataclass
class FilaVistaPrevia:
    linea: int
    valores: list[str]
    tiene_errores: bool


@dataclass
class Prevalidacion:
    columnas: list[Columna] = field(default_factory=list)
    error_archivo: str = ""
    filas: list[FilaVistaPrevia] = field(default_factory=list)
    errores_filas: list[ErrorFila] = field(default_factory=list)
    cantidad_errores_filas: int = 0
    filas_revisadas: int = 0
    filas_con_errores: int = 0

    @property
    def tiene_errores(self):
        return bool(
            self.error_archivo
            or self.cantidad_errores_filas
            or any(columna.error for columna in self.columnas)
        )

    @property
    def enlace_reporte(self):
        lineas = [self.error_archivo] if self.error_archivo else []
        for numero, columna in enumerate(self.columnas, start=1):
            if columna.error:
                lineas.append(f"Encabezado, columna {numero}: {columna.error}")
        for error in self.errores_filas:
            # Los errores de celda ya traen la fila y la columna en el mensaje.
            lineas.append(error.mensaje if error.columna is not None else f"Línea {error.linea}: {error.mensaje}")
        omitidos = self.cantidad_errores_filas - len(self.errores_filas)
        if omitidos:
            lineas.append(f"Errores adicionales sin detalle: {omitidos}.")
        return "data:text/plain;charset=utf-8," + quote("\n".join(lineas))


def leer_encabezado(contenido):
    candidatos = []
    for delimitador in (",", ";"):
        lector = csv.reader(StringIO(contenido, newline=""), delimiter=delimitador, strict=True)
        try:
            encabezado = next(lector, [])
        except csv.Error:
            continue
        candidatos.append((lector, encabezado))

    multiples = [candidato for candidato in candidatos if len(candidato[1]) > 1]
    if len(multiples) > 1:
        raise ValueError("La fila de encabezados mezcla coma y punto y coma como separadores.")
    if not candidatos:
        raise ValueError("No se pudo leer la fila de encabezados del CSV.")
    return (multiples or candidatos)[0]


def error_de_campo(campo, valor):
    valor = valor.strip()
    if not valor:
        return ""
    if campo == "Ejercicio" and not re.fullmatch(r"[0-9]{4}", valor):
        return "Se esperan cuatro dígitos."
    if campo == "Mercado" and len(valor) > MERCADO_MAX_CARACTERES:
        return f"Se permiten hasta {MERCADO_MAX_CARACTERES} caracteres."
    if campo == "Instrumento" and len(valor) > 50:
        return "Se permiten hasta 50 caracteres."
    if campo == "Tipo sociedad" and valor not in {"A", "C"}:
        return "Se espera A o C."
    if campo in {"Secuencia", "Número de dividendo"} and not ENTERO_CORTO.fullmatch(valor):
        return "Se esperan hasta diez dígitos."
    if campo == "RUT inversionista":
        try:
            normalizar_rut(valor)
        except ValidationError:
            return "RUT inválido."
    if campo == "Valor histórico" or campo.startswith("Factor "):
        numero = DECIMAL.fullmatch(valor)
        if not numero:
            return "Se espera un número decimal."
        if campo.startswith("Factor "):
            if len(numero[1] or "") > 8:
                return "Se permiten hasta ocho decimales."
            if not 0 <= Decimal(valor.replace(",", ".")) <= 1:
                return "El factor debe estar entre 0 y 1."
    return ""


def revisar_filas(lector, resultado):
    ancho = len(resultado.columnas)
    while True:
        linea = lector.line_num + 1
        try:
            valores = next(lector)
        except StopIteration:
            break
        except csv.Error:
            resultado.error_archivo = (
                f"No se pudo leer el registro que comienza en la línea {linea}. "
                "La revisión del archivo se detuvo."
            )
            return
        if not valores:
            continue
        errores = []
        if len(valores) != ancho:
            mensaje = f"Se esperaban {ancho} columnas y se encontraron {len(valores)}."
            errores.append(ErrorFila(linea, None, "", mensaje))
        elif not any(valor.strip() for valor in valores):
            errores.append(ErrorFila(linea, None, "", "La fila no contiene datos."))
        else:
            for numero, (columna, valor) in enumerate(zip(resultado.columnas, valores), start=1):
                mensaje = error_de_campo(columna.campo, valor)
                if mensaje:
                    errores.append(
                        ErrorFila(linea, numero, columna.campo, mensaje_formato(linea, numero, columna.campo, mensaje))
                    )
        resultado.filas_revisadas += 1
        if errores:
            resultado.filas_con_errores += 1
            resultado.cantidad_errores_filas += len(errores)
            espacio = MAX_ERRORES_DETALLADOS - len(resultado.errores_filas)
            resultado.errores_filas.extend(errores[:espacio])
        if len(resultado.filas) < MAX_FILAS_VISTA_PREVIA:
            muestra = valores[:ancho] + [""] * max(0, ancho - len(valores))
            resultado.filas.append(FilaVistaPrevia(linea, muestra, bool(errores)))

    if not resultado.filas_revisadas:
        resultado.error_archivo = "El CSV contiene encabezados, pero no tiene filas de datos."


def prevalidar_csv(archivo):
    if PurePath(archivo.name).suffix.lower() != ".csv":
        return Prevalidacion(error_archivo="Selecciona un archivo con extensión .csv.")
    if archivo.size > LIMITE_BYTES:
        return Prevalidacion(error_archivo="El archivo supera el límite de 1 MiB de la vista previa.")

    try:
        contenido = archivo.read(LIMITE_BYTES + 1).decode("utf-8-sig")
    except UnicodeDecodeError:
        return Prevalidacion(error_archivo="El archivo debe estar codificado en UTF-8.")
    if "\x00" in contenido:
        return Prevalidacion(error_archivo="El archivo contiene caracteres nulos y no se puede leer como CSV.")

    try:
        lector, encabezado = leer_encabezado(contenido)
    except ValueError as error:
        return Prevalidacion(error_archivo=str(error))
    if not encabezado:
        return Prevalidacion(error_archivo="La primera fila debe contener los encabezados.")
    if len(encabezado) > MAX_COLUMNAS:
        return Prevalidacion(error_archivo=f"La vista previa admite hasta {MAX_COLUMNAS} columnas.")

    resultado = Prevalidacion()
    vistas = set()
    for etiqueta in encabezado:
        clave = normalizar_encabezado(etiqueta)
        campo = ETIQUETAS_POR_CLAVE.get(clave, "")
        columna = Columna(etiqueta, campo)
        if not clave:
            columna.error = "Encabezado vacío."
        elif clave in vistas:
            columna.error = "Encabezado repetido."
        elif not campo:
            columna.error = "Campo fuera del esquema de referencia."
        vistas.add(clave)
        resultado.columnas.append(columna)
    if not resultado.tiene_errores:
        revisar_filas(lector, resultado)
    return resultado
