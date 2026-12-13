"""Formato es-CL de números y matriz de permisos por rol (solo interfaz).

{{ valor|factor_cl }}  -> "0,1520" (coma decimal, 4 a 8 decimales, como el informe)
{{ valor|monto_cl }}   -> "1.250.000" (punto de miles, coma decimal si hay centavos)
{% permisos_por_rol as matriz %} -> tabla "Permisos por rol" (informe, image26)
leída de calificaciones.permisos.PERMISOS.
"""
from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()

MIN_DECIMALES_FACTOR = 4
MAX_DECIMALES_FACTOR = 8


def _decimal(valor):
    if valor is None or valor == "":
        return None
    if isinstance(valor, Decimal):
        return valor
    try:
        return Decimal(str(valor).strip().replace(",", "."))
    except (InvalidOperation, ValueError):
        return None


def _miles(entero):
    return f"{int(entero):,}".replace(",", ".")


@register.filter
def factor_cl(valor):
    """Factor con coma decimal y entre 4 y 8 decimales (sin ceros sobrantes)."""
    numero = _decimal(valor)
    if numero is None or not numero.is_finite():
        return valor
    texto = f"{numero.quantize(Decimal(1).scaleb(-MAX_DECIMALES_FACTOR)):f}"
    entero, _, decimales = texto.partition(".")
    decimales = decimales.rstrip("0").ljust(MIN_DECIMALES_FACTOR, "0")
    return f"{entero},{decimales}"


@register.filter
def monto_cl(valor):
    """Monto con punto de miles; coma decimal solo si tiene centavos."""
    numero = _decimal(valor)
    if numero is None or not numero.is_finite():
        return valor
    signo = "-" if numero < 0 else ""
    texto = f"{abs(numero):f}"
    entero, _, decimales = texto.partition(".")
    decimales = decimales.rstrip("0")
    return f"{signo}{_miles(entero or 0)}" + (f",{decimales}" if decimales else "")


# Filas del informe (image26): acción, página(s) de PERMISOS que la habilitan
# (con varias, el rol debe tenerlas todas) y precisión opcional por rol.
# Los ✓/— salen de PERMISOS en cada render, no de esta lista.
FILAS_PERMISOS = [
    ("Consultar calificaciones", "calificaciones",
     {"ADMIN": "todas", "CORREDOR": "solo las suyas", "AUDITOR": "solo lectura"}),
    ("Crear, editar y eliminar", ("calificacion_nueva", "calificacion_editar", "calificacion_eliminar"),
     {"CORREDOR": "solo las suyas"}),
    ("Ingresar y calcular factores", "calculo", {}),
    ("Carga masiva CSV", "carga", {}),
    ("Alertas de variación", "alertas", {}),
    ("Reportes", "reportes", {}),
    ("Bitácora", "bitacora", {}),
    ("Usuarios, roles y respaldos", ("usuarios", "respaldos"), {}),
]


@register.simple_tag
def permisos_por_rol():
    from calificaciones.models import ROLES_USUARIO
    from calificaciones.permisos import puede_ver

    filas = []
    for accion, paginas, notas in FILAS_PERMISOS:
        if isinstance(paginas, str):
            paginas = (paginas,)
        celdas = []
        for rol, _ in ROLES_USUARIO:
            permitido = all(puede_ver(rol, pagina) for pagina in paginas)
            celdas.append({"permitido": permitido, "nota": notas.get(rol, "") if permitido else ""})
        filas.append({"accion": accion, "celdas": celdas})
    return {"roles": ROLES_USUARIO, "filas": filas}


@register.filter
def es_texto(valor):
    return isinstance(valor, str)
