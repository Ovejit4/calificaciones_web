"""Reglas de negocio reutilizables: RUT chileno y factores de calificación."""

import re
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError


# Cuerpo de 1 a 8 dígitos (con o sin puntos de miles), guion opcional y DV.
_PATRON_RUT = re.compile(r"^(\d{1,2}(?:\.?\d{3}){2}|\d{1,6})-?([\dkK])$")

FACTOR_MIN = 8
FACTOR_MAX = 37
SUMA_DESDE = 8
SUMA_HASTA = 16
DECIMALES_FACTOR = 8
# Mercado de la calificación: la misma regla en el formulario, el modelo y la
# carga masiva CSV (hasta 50 caracteres, sin vacíos).
MERCADO_MAX_CARACTERES = 50
# Texto del proyecto 1 (RF-24).
MENSAJE_SUMA_FACTORES = "La suma de los factores tributarios del 8 al 16 no puede exceder el 100% (1.00)"


def _calcular_dv(cuerpo):
    """Dígito verificador por módulo 11."""
    suma = 0
    peso = 2
    for digito in reversed(cuerpo):
        suma += int(digito) * peso
        peso = 2 if peso == 7 else peso + 1
    resto = 11 - (suma % 11)
    if resto == 11:
        return "0"
    if resto == 10:
        return "K"
    return str(resto)


def normalizar_rut(rut):
    """Devuelve el RUT como '12345678-5' (sin puntos, DV en mayúscula).

    Lanza ValidationError("RUT inválido") si el formato o el DV no son válidos.
    """
    if not isinstance(rut, str):
        raise ValidationError("RUT inválido")
    match = _PATRON_RUT.match(rut.strip())
    if not match:
        raise ValidationError("RUT inválido")
    cuerpo = match.group(1).replace(".", "").lstrip("0")
    dv = match.group(2).upper()
    if not cuerpo or _calcular_dv(cuerpo) != dv:
        raise ValidationError("RUT inválido")
    return f"{cuerpo}-{dv}"


def validar_rut(rut):
    """Validator de Django para campos RUT."""
    normalizar_rut(rut)


def validar_factores(factores):
    """Valida un diccionario {numero_factor: valor}.

    - RN-06: los números de factor van del 8 al 37.
    - RF-23: cada factor está entre 0 y 1 con hasta 8 decimales.
    - RF-24: la suma de los factores 8 al 16 no puede superar 1 (100%): MENSAJE_SUMA_FACTORES.
    Se usa aritmética Decimal exacta (los float se convierten vía str).
    """
    suma = Decimal("0")
    for numero, valor in factores.items():
        if not isinstance(numero, int) or isinstance(numero, bool) or not (
            FACTOR_MIN <= numero <= FACTOR_MAX
        ):
            raise ValidationError(
                f"El número de factor {numero} debe estar entre {FACTOR_MIN} y {FACTOR_MAX}."
            )
        try:
            decimal = valor if isinstance(valor, Decimal) else Decimal(str(valor))
        except (InvalidOperation, ValueError):
            raise ValidationError(f"El factor {numero} no es un número válido.")
        if not decimal.is_finite():
            raise ValidationError(f"El factor {numero} no es un número válido.")
        if decimal < 0 or decimal > 1:
            raise ValidationError(f"El factor {numero} debe estar entre 0 y 1.")
        # normalize() quita ceros a la derecha: 0.500000000 sigue siendo válido.
        if decimal.normalize().as_tuple().exponent < -DECIMALES_FACTOR:
            raise ValidationError(
                f"El factor {numero} admite como máximo {DECIMALES_FACTOR} decimales."
            )
        if SUMA_DESDE <= numero <= SUMA_HASTA:
            suma += decimal

    if suma > 1:
        raise ValidationError(MENSAJE_SUMA_FACTORES)
