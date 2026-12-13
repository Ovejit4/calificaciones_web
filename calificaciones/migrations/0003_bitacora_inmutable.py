"""RF-37: la bitácora de auditoría es inmutable.

Crea triggers que rechazan UPDATE y DELETE sobre bitacora_auditoria.
Funciona en SQLite (pruebas locales) y PostgreSQL (Supabase).
"""

from django.db import migrations

SQLITE_CREAR = [
    """
    CREATE TRIGGER IF NOT EXISTS bitacora_auditoria_no_update
    BEFORE UPDATE ON bitacora_auditoria
    BEGIN
        SELECT RAISE(ABORT, 'La bitacora de auditoria es inmutable: UPDATE no permitido');
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS bitacora_auditoria_no_delete
    BEFORE DELETE ON bitacora_auditoria
    BEGIN
        SELECT RAISE(ABORT, 'La bitacora de auditoria es inmutable: DELETE no permitido');
    END;
    """,
]

SQLITE_BORRAR = [
    "DROP TRIGGER IF EXISTS bitacora_auditoria_no_update;",
    "DROP TRIGGER IF EXISTS bitacora_auditoria_no_delete;",
]

POSTGRES_CREAR = [
    """
    CREATE OR REPLACE FUNCTION bitacora_auditoria_inmutable() RETURNS trigger AS $$
    BEGIN
        RAISE EXCEPTION 'La bitacora de auditoria es inmutable: % no permitido', TG_OP;
    END;
    $$ LANGUAGE plpgsql;
    """,
    "DROP TRIGGER IF EXISTS bitacora_auditoria_no_update_delete ON bitacora_auditoria;",
    """
    CREATE TRIGGER bitacora_auditoria_no_update_delete
    BEFORE UPDATE OR DELETE ON bitacora_auditoria
    FOR EACH ROW EXECUTE FUNCTION bitacora_auditoria_inmutable();
    """,
    # TRUNCATE no dispara triggers de fila; se bloquea con uno de sentencia.
    "DROP TRIGGER IF EXISTS bitacora_auditoria_no_truncate ON bitacora_auditoria;",
    """
    CREATE TRIGGER bitacora_auditoria_no_truncate
    BEFORE TRUNCATE ON bitacora_auditoria
    FOR EACH STATEMENT EXECUTE FUNCTION bitacora_auditoria_inmutable();
    """,
]

POSTGRES_BORRAR = [
    "DROP TRIGGER IF EXISTS bitacora_auditoria_no_update_delete ON bitacora_auditoria;",
    "DROP TRIGGER IF EXISTS bitacora_auditoria_no_truncate ON bitacora_auditoria;",
    "DROP FUNCTION IF EXISTS bitacora_auditoria_inmutable();",
]

SENTENCIAS = {
    "sqlite": (SQLITE_CREAR, SQLITE_BORRAR),
    "postgresql": (POSTGRES_CREAR, POSTGRES_BORRAR),
}


def _ejecutar(schema_editor, indice):
    vendor = schema_editor.connection.vendor
    if vendor not in SENTENCIAS:
        raise RuntimeError(f"RF-37: motor de base de datos no soportado: {vendor}")
    for sql in SENTENCIAS[vendor][indice]:
        # params=None: sin interpolación, el '%' de RAISE EXCEPTION llega tal cual.
        schema_editor.execute(sql, params=None)


def crear_triggers(apps, schema_editor):
    _ejecutar(schema_editor, 0)


def borrar_triggers(apps, schema_editor):
    _ejecutar(schema_editor, 1)


class Migration(migrations.Migration):

    dependencies = [
        ("calificaciones", "0002_alter_calificaciontributaria_rut_inversionista_and_more"),
    ]

    operations = [
        migrations.RunPython(crear_triggers, borrar_triggers),
    ]
