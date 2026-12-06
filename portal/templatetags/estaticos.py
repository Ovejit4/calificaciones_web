"""URL de archivos estáticos con versión para evitar CSS/JS antiguos en caché.

{% estatico 'portal/base.css' %} -> /static/portal/base.css?v=<fecha de modificación>
Cuando un archivo cambia, cambia su URL y el navegador descarga la versión nueva.
"""
import os

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@register.simple_tag
def estatico(ruta):
    url = static(ruta)
    encontrado = finders.find(ruta)
    if encontrado:
        try:
            return f"{url}?v={int(os.path.getmtime(encontrado))}"
        except OSError:
            pass
    return url
