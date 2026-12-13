"""Utilidades comunes para exportar CSV (informe 6.3).

Una hoja de cálculo interpreta como fórmula una celda que empieza con =, +,
-, @, tabulador o retorno de carro (inyección CSV/fórmulas). Al exportar, toda
celda de texto se neutraliza anteponiendo un apóstrofo. Los valores numéricos
(int, Decimal, float) no pasan por aquí para no alterar un negativo legítimo.
"""

import re
from decimal import Decimal

INICIOS_PELIGROSOS = ("=", "+", "-", "@", "\t", "\r")
# Número literal (entero o decimal, con signo menos opcional): no es fórmula.
NUMERO_LITERAL = re.compile(r"-?\d+(\.\d+)?")


def neutralizar_celda(valor):
    """Devuelve el texto de la celda, con un apóstrofo delante si una hoja de
    cálculo pudiera interpretarlo como fórmula."""
    texto = "" if valor is None else str(valor)
    if texto[:1] in INICIOS_PELIGROSOS:
        return "'" + texto
    return texto


def celda_csv(valor):
    """Celda para un CSV con columnas de texto y numéricas.

    Los números (int, float, Decimal, o texto que es un número literal como
    "-3" o "0.25") se dejan tal cual; cualquier otro texto se neutraliza.
    """
    if isinstance(valor, (int, float, Decimal)) and not isinstance(valor, bool):
        return valor
    texto = "" if valor is None else str(valor)
    if NUMERO_LITERAL.fullmatch(texto):
        return texto
    return neutralizar_celda(texto)
