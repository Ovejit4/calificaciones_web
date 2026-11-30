import csv
import unicodedata
from dataclasses import dataclass, field
from io import StringIO
from pathlib import PurePath


CAMPOS_REFERENCIA = (
    "Ejercicio",
    "Mercado",
    "Instrumento",
    "Fecha",
    "Secuencia",
    "Número de dividendo",
    "Tipo sociedad",
    "Valor histórico",
    *(f"Factor {numero}" for numero in range(8, 38)),
)
LIMITE_BYTES = 1024 * 1024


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


@dataclass
class Prevalidacion:
    columnas: list[Columna] = field(default_factory=list)
    error_archivo: str = ""

    @property
    def tiene_errores(self):
        return bool(self.error_archivo or any(columna.error for columna in self.columnas))


def leer_encabezado(contenido):
    candidatos = []
    for delimitador in (",", ";"):
        lector = csv.reader(StringIO(contenido, newline=""), delimiter=delimitador, strict=True)
        try:
            encabezado = next(lector, [])
        except csv.Error:
            continue
        candidatos.append((delimitador, encabezado))

    multiples = [candidato for candidato in candidatos if len(candidato[1]) > 1]
    if len(multiples) > 1:
        raise ValueError("La fila de encabezados mezcla coma y punto y coma como separadores.")
    if not candidatos:
        raise ValueError("No se pudo leer la fila de encabezados del CSV.")
    return (multiples or candidatos)[0]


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
        _, encabezado = leer_encabezado(contenido)
    except ValueError as error:
        return Prevalidacion(error_archivo=str(error))
    if not encabezado:
        return Prevalidacion(error_archivo="La primera fila debe contener los encabezados.")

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
    return resultado
