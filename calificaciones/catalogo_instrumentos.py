"""Catálogo inicial de instrumentos para la demostración.

Es una lista explícita y chica de códigos bursátiles de la Bolsa de Santiago.
No es un catálogo oficial: el alcance tributario definitivo (qué instrumentos
y mercados se habilitan) queda pendiente de confirmación de NUAM. Por eso solo
el mercado de Santiago tiene opciones; los demás todavía no tienen catálogo.

Las altas manuales deben usar un código de esta lista para el mercado elegido.
Los valores históricos (cargas CSV, registros de prueba) no se tocan.
"""

# (código que se guarda en el campo «instrumento», nombre que se muestra)
SANTIAGO = (
    ("FALABELLA", "Falabella"),
    ("COPEC", "Empresas Copec"),
    ("SQM-B", "SQM, serie B"),
    ("ENTEL", "Entel"),
    ("EMBONOR-B", "Coca-Cola Embonor, serie B"),
)

# Clave: nombre del mercado como se guarda hoy ("Santiago") sin distinguir
# mayúsculas, más la forma larga. Solo se usa para buscar el catálogo; el valor
# guardado en la calificación no se modifica.
_CATALOGOS = {
    "santiago": SANTIAGO,
    "bolsa de santiago": SANTIAGO,
}


def _clave(mercado):
    return (mercado or "").strip().casefold()


def catalogo_de(mercado):
    """Tupla de (código, nombre) del mercado, o () si todavía no tiene catálogo."""
    return _CATALOGOS.get(_clave(mercado), ())


def mercado_con_catalogo(mercado):
    return bool(catalogo_de(mercado))


def catalogo_para_formulario():
    """{mercado en minúsculas: [{codigo, nombre}]} para el selector del formulario."""
    return {
        clave: [{"codigo": codigo, "nombre": nombre} for codigo, nombre in opciones]
        for clave, opciones in _CATALOGOS.items()
    }


def mensaje_instrumento_invalido(mercado, codigo):
    """Texto de error si el código no es válido para el mercado; None si es válido."""
    opciones = catalogo_de(mercado)
    if not opciones:
        return (
            f"Todavía no hay un catálogo de instrumentos habilitado para el mercado «{mercado}» "
            "en la demostración."
        )
    if codigo not in {c for c, _ in opciones}:
        lista = ", ".join(c for c, _ in opciones)
        return f"«{codigo}» no está en el catálogo de {mercado}. Elige uno de la lista: {lista}."
    return None
