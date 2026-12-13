"""Activa Row Level Security en todas las tablas públicas de la aplicación.

En Supabase, una tabla del esquema public sin RLS se puede leer y escribir
con la clave pública (anon) a través de la API REST, sin pasar por Django.
Sin políticas, RLS bloquea esa API; Django se conecta como dueño de las
tablas y no se ve afectado. Solo aplica en PostgreSQL.
"""
from django.db import migrations

TABLAS = [
    "alerta",
    "respaldo",
    "django_session",
    "django_content_type",
    "django_migrations",
    "archivo_importacion",
    "bitacora_auditoria",
    "calificacion_tributaria",
    "corredora",
    "factor_calificacion",
    "monto_calificacion",
    "reporte_calificacion",
    "reporte_tributario",
    "usuario",
]


def activar(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for tabla in TABLAS:
            cursor.execute(f'ALTER TABLE IF EXISTS "{tabla}" ENABLE ROW LEVEL SECURITY')


def desactivar(apps, schema_editor):
    # No se desactiva RLS al revertir: dejar las tablas expuestas no es seguro.
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("calificaciones", "0005_alerta_respaldo"),
        ("sessions", "0001_initial"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(activar, desactivar)]
