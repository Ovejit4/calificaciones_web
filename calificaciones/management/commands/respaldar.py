"""Crea el respaldo programado de los datos de la aplicación (RF-54, HU-09).

Aplica la misma regla que el endpoint /respaldos/programado/ que llama Vercel
Cron: solo genera el respaldo a la hora 00 de America/Santiago y si aún no
hay un respaldo programado completado ese día. Con --forzar lo genera siempre.
"""
from django.core.management.base import BaseCommand, CommandError

from calificaciones import respaldos


class Command(BaseCommand):
    help = "Crea el respaldo programado de los datos de la aplicación (RF-54)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--forzar", action="store_true",
            help="Genera el respaldo aunque no sea la hora 00 o ya exista uno programado hoy.",
        )

    def handle(self, *args, **opciones):
        if not opciones["forzar"]:
            motivo = respaldos.motivo_omitir_programado()
            if motivo is not None:
                self.stdout.write(f"Respaldo omitido: {motivo}. Use --forzar para generarlo igual.")
                return
        respaldo = respaldos.ejecutar_respaldo("PROGRAMADO")
        if respaldo.estado != "COMPLETADO":
            raise CommandError(f"El respaldo id={respaldo.pk} falló: {respaldo.detalle_error}")
        self.stdout.write(self.style.SUCCESS(
            f"Respaldo id={respaldo.pk} completado: {respaldo.ruta_storage} "
            f"({respaldo.tamano_bytes} bytes, sha256 {respaldo.sha256})"
        ))
