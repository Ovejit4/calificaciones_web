"""Crea un respaldo programado de los datos de la aplicación (RF-54).

Hace lo mismo que el endpoint /respaldos/programado/ que llama Vercel Cron.
"""
from django.core.management.base import BaseCommand, CommandError

from calificaciones.respaldos import ejecutar_respaldo


class Command(BaseCommand):
    help = "Crea un respaldo programado de los datos de la aplicación (RF-54)."

    def handle(self, *args, **opciones):
        respaldo = ejecutar_respaldo("PROGRAMADO")
        if respaldo.estado != "COMPLETADO":
            raise CommandError(f"El respaldo id={respaldo.pk} falló: {respaldo.detalle_error}")
        self.stdout.write(self.style.SUCCESS(
            f"Respaldo id={respaldo.pk} completado: {respaldo.ruta_storage} "
            f"({respaldo.tamano_bytes} bytes, sha256 {respaldo.sha256})"
        ))
