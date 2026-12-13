"""Informe 5.1 y M1.

- BitacoraAuditoria.usuario admite NULL: las operaciones automáticas (respaldo
  programado) quedan sin autor y se muestran como "Sistema". En PostgreSQL es
  un ALTER COLUMN ... DROP NOT NULL, que no dispara los triggers de fila que
  hacen inmutable la bitácora (0003) ni cambia filas.
- CheckConstraint de dominio para rol, origen, estados y tipos.

En SQLite, AlterField reconstruye bitacora_auditoria (crea una tabla nueva y
borra la anterior), y con ella se pierden los triggers de 0003: se vuelven a
crear al final. En PostgreSQL la tabla no se reconstruye y no se hace nada.
"""
import importlib

import django.db.models.deletion
from django.db import migrations, models

_inmutable = importlib.import_module("calificaciones.migrations.0003_bitacora_inmutable")


def recrear_triggers_sqlite(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        for sql in _inmutable.SQLITE_CREAR:
            schema_editor.execute(sql, params=None)


class Migration(migrations.Migration):

    dependencies = [
        ('calificaciones', '0006_activar_rls'),
    ]

    operations = [
        # Solo al revertir (se ejecuta al final): repone los triggers que borra
        # la reconstrucción de la tabla en SQLite.
        migrations.RunPython(migrations.RunPython.noop, recrear_triggers_sqlite),
        migrations.AlterField(
            model_name='bitacoraauditoria',
            name='usuario',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='eventos', to='calificaciones.usuario'),
        ),
        migrations.AddConstraint(
            model_name='alerta',
            constraint=models.CheckConstraint(condition=models.Q(('estado__in', ['ABIERTA', 'VALIDADA', 'CORREGIDA'])), name='ck_alerta_estado'),
        ),
        migrations.AddConstraint(
            model_name='archivoimportacion',
            constraint=models.CheckConstraint(condition=models.Q(('estado__in', ['PENDIENTE', 'COMPLETADO', 'FALLIDO'])), name='ck_archivo_estado'),
        ),
        migrations.AddConstraint(
            model_name='calificaciontributaria',
            constraint=models.CheckConstraint(condition=models.Q(('origen__in', ['CORREDOR', 'BOLSA'])), name='ck_calificacion_origen'),
        ),
        migrations.AddConstraint(
            model_name='reportetributario',
            constraint=models.CheckConstraint(condition=models.Q(('tipo__in', ['DJ1949', 'DJ1922', 'CERT70'])), name='ck_reporte_tipo'),
        ),
        migrations.AddConstraint(
            model_name='reportetributario',
            constraint=models.CheckConstraint(condition=models.Q(('estado_archivo__in', ['PENDIENTE', 'COMPLETADO', 'FALLIDO'])), name='ck_reporte_estado_archivo'),
        ),
        migrations.AddConstraint(
            model_name='respaldo',
            constraint=models.CheckConstraint(condition=models.Q(('estado__in', ['EN_CURSO', 'COMPLETADO', 'FALLIDO'])), name='ck_respaldo_estado'),
        ),
        migrations.AddConstraint(
            model_name='respaldo',
            constraint=models.CheckConstraint(condition=models.Q(('tipo__in', ['PROGRAMADO', 'MANUAL'])), name='ck_respaldo_tipo'),
        ),
        migrations.AddConstraint(
            model_name='usuario',
            constraint=models.CheckConstraint(condition=models.Q(('rol__in', ['ADMIN', 'ANALISTA', 'CORREDOR', 'AUDITOR'])), name='ck_usuario_rol'),
        ),
        migrations.RunPython(recrear_triggers_sqlite, migrations.RunPython.noop),
    ]
