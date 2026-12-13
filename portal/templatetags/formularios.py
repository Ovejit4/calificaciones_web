"""Clases de Bootstrap para los campos de los formularios de Django (solo interfaz).

{{ campo|control }} dibuja el widget con form-select, form-check-input o
form-control según su tipo, conservando sus atributos, aria-invalid y errores.
"""
from django import template

register = template.Library()

CLASES = {
    "select": "form-select",
    "selectmultiple": "form-select",
    "checkbox": "form-check-input",
    "radio": "form-check-input",
}


@register.filter
def control(campo):
    clase = CLASES.get(campo.widget_type, "form-control")
    actual = campo.field.widget.attrs.get("class", "")
    return campo.as_widget(attrs={"class": f"{actual} {clase}".strip()})


@register.filter
def es_casilla(campo):
    return campo.widget_type == "checkbox"


# Filtros que se muestran como botones segmentados (btn-check) en vez de lista.
SEGMENTADOS = {"estado", "periodo"}


@register.filter
def campos_regulares(formulario):
    return [campo for campo in formulario if campo.name not in SEGMENTADOS]


@register.filter
def campos_segmentados(formulario):
    return [campo for campo in formulario if campo.name in SEGMENTADOS]


@register.filter
def miles(numero):
    """Entero con punto de miles, como en el informe (1.248)."""
    try:
        return f"{int(numero):,}".replace(",", ".")
    except (TypeError, ValueError):
        return numero


@register.filter
def rut(valor):
    """RUT con puntos de miles (12345678-5 -> 12.345.678-5); otro formato queda igual."""
    texto = str(valor or "").replace(".", "").strip()
    cuerpo, guion, dv = texto.rpartition("-")
    if not guion or not cuerpo.isdigit():
        return valor
    return f"{miles(cuerpo)}-{dv}"


@register.simple_tag
def campo_acceso():
    """Campo de identificación del acceso: "rut" (informe, image1e) o "correo".

    Transición: mientras calificaciones.acceso no declare CAMPO_ACCESO = "rut"
    (la vista de ingreso todavía lee POST "correo"), se muestra el correo para
    no romper el ingreso. Cuando el backend lea "rut", basta con declarar la
    constante (o eliminar la rama del correo en acceso.html).
    """
    from calificaciones import acceso

    return "rut" if getattr(acceso, "CAMPO_ACCESO", "correo") == "rut" else "correo"
