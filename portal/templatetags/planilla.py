"""Presentación de montos y factores como planilla (solo interfaz).

Agrupa los campos ya definidos en FormularioCalificacion en filas
"monto n / factor n+7" sin cambiar nombres, validaciones ni lógica.
"""
from django import template

from calificaciones.calculo import DESPLAZAMIENTO_FACTOR, NUMEROS_MONTO
from calificaciones.validadores import FACTOR_MAX, FACTOR_MIN, SUMA_DESDE, SUMA_HASTA

register = template.Library()


def _celda(formulario, nombre, columna, etiqueta, fila):
    if nombre not in formulario.fields:
        return None
    campo = formulario[nombre]
    atributos = {
        "class": "planilla-input",
        "aria-label": etiqueta,
        "data-columna": columna,
        "data-fila": str(fila),
        "spellcheck": "false",
    }
    if campo.errors:
        atributos["aria-describedby"] = f"error-{nombre}"
    return {
        "nombre": nombre,
        "etiqueta": etiqueta,
        "widget": campo.as_widget(attrs=atributos),
        "errores": campo.errors,
        # El formulario deshabilita los factores para el Corredor: solo lectura.
        "deshabilitado": campo.field.disabled,
    }


@register.simple_tag
def planilla(formulario):
    """Devuelve {"filas": [...], "errores": [...]} para la tabla de montos y factores.

    Una fila por factor 8..37; el monto n va en la fila del factor n+7, y la
    fila del factor 37 no tiene monto.
    """
    filas = []
    errores = []
    for indice, numero_factor in enumerate(range(FACTOR_MIN, FACTOR_MAX + 1)):
        numero_monto = numero_factor - DESPLAZAMIENTO_FACTOR
        monto = None
        if numero_monto in NUMEROS_MONTO:
            monto = _celda(formulario, f"monto_{numero_monto}", "monto", f"Monto {numero_monto}", indice)
        factor = _celda(formulario, f"factor_{numero_factor}", "factor", f"Factor {numero_factor}", indice)
        fila = {
            "numero_monto": numero_monto if monto else None,
            "numero_factor": numero_factor,
            "monto": monto,
            "factor": factor,
            "en_suma": SUMA_DESDE <= numero_factor <= SUMA_HASTA,
        }
        filas.append(fila)
        for celda in (monto, factor):
            if celda and celda["errores"]:
                errores.append(celda)
    # Los errores se listan primero los montos y luego los factores.
    errores.sort(key=lambda celda: (not celda["nombre"].startswith("monto_"), int(celda["nombre"].split("_")[1])))
    # Para el Corredor todos los factores vienen deshabilitados (los define el Analista).
    factores = [fila["factor"] for fila in filas if fila["factor"]]
    solo_lectura = bool(factores) and all(celda["deshabilitado"] for celda in factores)
    return {
        "filas": filas, "errores": errores, "suma_desde": SUMA_DESDE, "suma_hasta": SUMA_HASTA,
        "factores_solo_lectura": solo_lectura,
    }
