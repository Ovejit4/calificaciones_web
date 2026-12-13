"""Comprobación de salud: la usa el bot de GitHub Actions para mantener activos
el sitio y la base de datos (el plan gratuito de Supabase pausa un proyecto sin
actividad). Es pública y solo responde "ok" tras ejecutar una consulta trivial;
no devuelve datos de la aplicación."""
import logging

from django.db import connection
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

logger = logging.getLogger(__name__)


@never_cache
@require_safe
def salud(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception as error:
        logger.error("Comprobación de salud fallida: %s", type(error).__name__)
        return JsonResponse({"estado": "error"}, status=503)
    return JsonResponse({"estado": "ok"})
