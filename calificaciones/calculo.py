"""Cálculo de factores a partir de montos (RF-21, RF-22).

########################################################################
#  FÓRMULA PROVISIONAL, PENDIENTE DE CONFIRMACIÓN DE NUAM (D-04).       #
#  Toda la fórmula vive en calcular_factores(): cuando NUAM la          #
#  confirme, solo se cambia esa función (y sus pruebas).                #
########################################################################
"""
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError

MONTO_MIN = 1
MONTO_MAX = 29
NUMEROS_MONTO = range(MONTO_MIN, MONTO_MAX + 1)
# El monto n alimenta el factor n + DESPLAZAMIENTO_FACTOR (monto 1 -> factor 8).
DESPLAZAMIENTO_FACTOR = 7
PRECISION_FACTOR = Decimal("0.00000001")
MENSAJE_SUMA_CERO = "No se puede calcular: la suma de montos es cero"


def validar_numeros_monto(numeros):
    """Los montos van del 1 al 29 (RF-21)."""
    for numero in numeros:
        if not isinstance(numero, int) or isinstance(numero, bool) or not (MONTO_MIN <= numero <= MONTO_MAX):
            raise ValidationError(
                f"El número de monto {numero} debe estar entre {MONTO_MIN} y {MONTO_MAX}."
            )


def calcular_factores(montos) -> dict[int, Decimal]:
    """Fórmula provisional, pendiente de confirmación de NUAM (D-04).

    montos: {numero_monto (1..29): valor}. Los valores None se ignoran
    (monto no ingresado).

    Para cada monto ingresado n:
        factor (n + 7) = monto n / suma de los montos 1..29
    redondeado a 8 decimales con ROUND_HALF_UP. Devuelve solo los factores
    de los montos ingresados (8..36); el factor 37 no lo determina esta
    fórmula.

    No valida las reglas de factores (rango 0..1, suma 8..16 <= 1): eso se
    revisa al guardar con guardar_con_factores, igual que un ingreso manual.

    Lanza ValidationError si un número de monto está fuera de 1..29 o si la
    suma de los montos es cero (MENSAJE_SUMA_CERO).
    """
    validar_numeros_monto(montos)
    ingresados = {
        numero: valor if isinstance(valor, Decimal) else Decimal(str(valor))
        for numero, valor in montos.items()
        if valor is not None
    }
    suma = sum(ingresados.values(), Decimal("0"))
    if suma == 0:
        raise ValidationError(MENSAJE_SUMA_CERO)
    return {
        numero + DESPLAZAMIENTO_FACTOR: (valor / suma).quantize(PRECISION_FACTOR, rounding=ROUND_HALF_UP)
        for numero, valor in sorted(ingresados.items())
    }
