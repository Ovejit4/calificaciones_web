"""Catálogo inicial de demostración: mercados e instrumentos.

Es la ÚNICA fuente de datos: de aquí salen los desplegables dependientes del
formulario (Mercado → Instrumento) y la validación en Django. Es una lista
chica de códigos bursátiles para la demostración, no un catálogo oficial: la
elegibilidad tributaria de los instrumentos de cada plaza queda pendiente de
confirmación de NUAM.

El valor que se guarda en el campo «mercado» es el que ya usan los datos, las
cargas CSV y los filtros ("Santiago", "Lima"); para Colombia se usa "Colombia".
En «instrumento» se guarda solo el código.
"""

# (valor guardado en «mercado», etiqueta que ve el usuario, [(código, nombre)])
MERCADOS = (
    ("Santiago", "Chile — Bolsa de Santiago", (
        ("FALABELLA", "Falabella"),
        ("COPEC", "Empresas Copec"),
        ("SQM-B", "SQM, serie B"),
        ("ENTEL", "Entel"),
        ("EMBONOR-B", "Coca-Cola Embonor, serie B"),
    )),
    ("Lima", "Perú — Bolsa de Valores de Lima", (
        ("FERREYC1", "Ferreycorp"),
        ("ALICORC1", "Alicorp"),
        ("INRETC1", "InRetail Perú"),
    )),
    ("Colombia", "Colombia — Bolsa de Valores de Colombia", (
        ("ECOPETROL", "Ecopetrol"),
    )),
)

_POR_VALOR = {valor: (etiqueta, instrumentos) for valor, etiqueta, instrumentos in MERCADOS}


def opciones_mercado():
    """[(valor, etiqueta)] para el desplegable «Mercado»."""
    return [(valor, etiqueta) for valor, etiqueta, _ in MERCADOS]


def etiqueta_mercado(mercado):
    return _POR_VALOR[mercado][0] if mercado in _POR_VALOR else mercado


def catalogo_de(mercado):
    """Tupla de (código, nombre) del mercado (valor guardado exacto), o () si no está."""
    return _POR_VALOR[mercado][1] if mercado in _POR_VALOR else ()


def opciones_instrumento(mercado):
    """[(código, "código — nombre")] para el desplegable «Instrumento»."""
    return [(codigo, f"{codigo} — {nombre}") for codigo, nombre in catalogo_de(mercado)]


def catalogo_para_formulario():
    """{valor de mercado: [{codigo, texto}]} para el JavaScript del formulario."""
    return {
        valor: [{"codigo": codigo, "texto": f"{codigo} — {nombre}"} for codigo, nombre in instrumentos]
        for valor, _, instrumentos in MERCADOS
    }


def mensaje_par_invalido(mercado, codigo):
    """Texto de error si el par mercado–instrumento no está en el catálogo; None si es válido."""
    if mercado not in _POR_VALOR:
        return "Selecciona un mercado de la lista."
    if codigo not in {c for c, _ in catalogo_de(mercado)}:
        lista = ", ".join(c for c, _ in catalogo_de(mercado))
        return f"«{codigo}» no está en el catálogo de {etiqueta_mercado(mercado)}. Elige uno de la lista: {lista}."
    return None
