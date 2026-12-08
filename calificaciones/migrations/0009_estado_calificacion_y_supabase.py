"""Segunda auditoría: dominio del estado, etiquetas de respaldo y ajustes de Supabase.

1. M1: CheckConstraint ck_calificacion_estado (PENDIENTE, EN_REVISION,
   DECLARADO). El código solo usa esos tres estados.
2. D6: etiquetas de Respaldo.estado ("Correcto", "Falló") y la marca
   soporte_notificado (se envió el correo de alerta). Los valores guardados
   no cambian.
3. Solo PostgreSQL e idempotente (en SQLite no hace nada):
   a. fk_usuario_auth: si la FK usuario.auth_user_id -> auth.users existe con
      una acción ON DELETE distinta de RESTRICT (en Supabase quedó NO ACTION),
      se elimina y se vuelve a crear con ON DELETE RESTRICT. Si el rol de la
      migración no tiene REFERENCES sobre auth.users se deja como está.
   b. Bucket de reportes: si existe storage.buckets y el bucket tiene una
      lista de tipos MIME permitidos, se agrega el de Excel (.xlsx) sin quitar
      los existentes. Con la lista vacía (NULL) el bucket ya acepta todo.
Al revertir el paso 3 no se deshace nada.
"""
import os

from django.db import migrations, models

FK_AUTH = "fk_usuario_auth"
SQL_FK_AUTH = (
    f"ALTER TABLE public.usuario ADD CONSTRAINT {FK_AUTH} "
    "FOREIGN KEY (auth_user_id) REFERENCES auth.users (id) ON DELETE RESTRICT"
)
MIME_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
BUCKET_REPORTES_POR_DEFECTO = "reportes"


def _uno(cursor, sql, params=None):
    cursor.execute(sql, params)
    fila = cursor.fetchone()
    return fila[0] if fila else None


def _fk_restrict(cursor):
    if not _uno(cursor, "SELECT to_regclass('auth.users') IS NOT NULL"):
        return
    cursor.execute(
        "SELECT conname, confdeltype FROM pg_constraint WHERE contype = 'f' "
        "AND conrelid = 'public.usuario'::regclass AND confrelid = 'auth.users'::regclass"
    )
    existentes = cursor.fetchall()
    por_cambiar = [nombre for nombre, accion in existentes if accion != "r"]
    if not por_cambiar:
        return  # No existe (la crea 0008) o ya es RESTRICT.
    if not _uno(cursor, "SELECT has_table_privilege(current_user, 'auth.users', 'REFERENCES')"):
        print(f"\n  Aviso 0009: sin privilegio REFERENCES sobre auth.users; {FK_AUTH} no se modificó.")
        return
    # Todo dentro de la transacción de la migración: si el ADD falla, el DROP se revierte.
    for nombre in por_cambiar:
        cursor.execute(f'ALTER TABLE public.usuario DROP CONSTRAINT "{nombre}"')
    if not any(accion == "r" for _, accion in existentes):
        cursor.execute(SQL_FK_AUTH)


def _mime_xlsx_en_bucket(cursor):
    if not _uno(cursor, "SELECT to_regclass('storage.buckets') IS NOT NULL"):
        return
    bucket = os.environ.get("SUPABASE_BUCKET_REPORTES") or BUCKET_REPORTES_POR_DEFECTO
    cursor.execute("SELECT allowed_mime_types FROM storage.buckets WHERE id = %s", [bucket])
    fila = cursor.fetchone()
    if fila is None or fila[0] is None or MIME_XLSX in fila[0]:
        return
    if not _uno(cursor, "SELECT has_table_privilege(current_user, 'storage.buckets', 'UPDATE')"):
        print(f"\n  Aviso 0009: sin privilegio UPDATE sobre storage.buckets; agregue {MIME_XLSX} al bucket {bucket}.")
        return
    cursor.execute(
        "UPDATE storage.buckets SET allowed_mime_types = array_append(allowed_mime_types, %s) "
        "WHERE id = %s AND NOT (%s = ANY (allowed_mime_types))",
        [MIME_XLSX, bucket, MIME_XLSX],
    )


def ajustar_supabase(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        _fk_restrict(cursor)
        _mime_xlsx_en_bucket(cursor)


class Migration(migrations.Migration):

    dependencies = [
        ('calificaciones', '0008_endurecer_supabase'),
    ]

    operations = [
        migrations.AddField(
            model_name='respaldo',
            name='soporte_notificado',
            field=models.BooleanField(default=False),
        ),
        migrations.AlterField(
            model_name='respaldo',
            name='estado',
            field=models.CharField(choices=[('EN_CURSO', 'En curso'), ('COMPLETADO', 'Correcto'), ('FALLIDO', 'Falló')], default='EN_CURSO', max_length=10),
        ),
        migrations.AddConstraint(
            model_name='calificaciontributaria',
            constraint=models.CheckConstraint(condition=models.Q(('estado__in', ['PENDIENTE', 'EN_REVISION', 'DECLARADO'])), name='ck_calificacion_estado'),
        ),
        migrations.RunPython(ajustar_supabase, migrations.RunPython.noop),
    ]
