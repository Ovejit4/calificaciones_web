"""Endurece la base en Supabase (I9, I10). Solo PostgreSQL; idempotente.

1. Quita a los roles anon y authenticated (API REST pública de Supabase) todo
   privilegio sobre tablas, secuencias y funciones del esquema public, también
   para los objetos que se creen después (privilegios por defecto del rol que
   ejecuta la migración). Django no usa esos roles. Solo si los roles existen.
2. Crea la clave foránea fk_usuario_auth usuario.auth_user_id -> auth.users(id)
   ON DELETE RESTRICT, si existe auth.users y aún no hay una FK de usuario
   hacia auth.users. Si el rol de la migración no tiene REFERENCES sobre
   auth.users, se omite con un aviso (no se detiene el despliegue).
3. Elimina el trigger duplicado tr_bitacora_solo_insertar y su función
   bloquear_cambios_bitacora(), si existen. Se mantienen los de 0003.
4. Fija search_path vacío en la función de trigger de 0003 (su cuerpo no usa
   nombres de tablas: solo RAISE y TG_OP) y le quita EXECUTE a PUBLIC, anon y
   authenticated. Un trigger no exige EXECUTE a quien dispara la operación.

En SQLite no hace nada. Al revertir no se devuelve ningún privilegio.
"""
from django.db import migrations

ROLES_API = ("anon", "authenticated")
FUNCION_INMUTABLE = "public.bitacora_auditoria_inmutable()"
FUNCION_DUPLICADA = "public.bloquear_cambios_bitacora()"
TRIGGER_DUPLICADO = "tr_bitacora_solo_insertar"


def sql_revocar(rol):
    return [
        f'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM "{rol}"',
        f'REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM "{rol}"',
        f'REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM "{rol}"',
        f'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM "{rol}"',
        f'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM "{rol}"',
        f'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM "{rol}"',
    ]


SQL_FK_AUTH = (
    "ALTER TABLE public.usuario ADD CONSTRAINT fk_usuario_auth "
    "FOREIGN KEY (auth_user_id) REFERENCES auth.users (id) ON DELETE RESTRICT"
)


def _uno(cursor, sql, params=None):
    cursor.execute(sql, params)
    fila = cursor.fetchone()
    return fila[0] if fila else None


def endurecer(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        # 1. Roles de la API pública de Supabase.
        roles = [rol for rol in ROLES_API if _uno(cursor, "SELECT 1 FROM pg_roles WHERE rolname = %s", [rol])]
        for rol in roles:
            for sql in sql_revocar(rol):
                cursor.execute(sql)

        # 2. FK hacia auth.users (solo en Supabase).
        if _uno(cursor, "SELECT to_regclass('auth.users') IS NOT NULL"):
            existente = _uno(
                cursor,
                "SELECT conname FROM pg_constraint WHERE contype = 'f' "
                "AND conrelid = 'public.usuario'::regclass AND confrelid = 'auth.users'::regclass",
            )
            if existente is None:
                if _uno(cursor, "SELECT has_table_privilege(current_user, 'auth.users', 'REFERENCES')"):
                    cursor.execute(SQL_FK_AUTH)
                else:
                    print("\n  Aviso 0008: sin privilegio REFERENCES sobre auth.users; no se creó fk_usuario_auth.")

        # 3. Trigger y función duplicados (creados a mano fuera de las migraciones).
        cursor.execute(
            "SELECT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE NOT t.tgisinternal AND t.tgname = %s AND n.nspname = 'public'",
            [TRIGGER_DUPLICADO],
        )
        for (tabla,) in cursor.fetchall():
            cursor.execute(f'DROP TRIGGER IF EXISTS {TRIGGER_DUPLICADO} ON public."{tabla}"')
        cursor.execute(f"DROP FUNCTION IF EXISTS {FUNCION_DUPLICADA}")

        # 4. Función de trigger de 0003.
        if _uno(cursor, "SELECT to_regprocedure(%s) IS NOT NULL", [FUNCION_INMUTABLE]):
            cursor.execute(f"ALTER FUNCTION {FUNCION_INMUTABLE} SET search_path = ''")
            cursor.execute(f"REVOKE EXECUTE ON FUNCTION {FUNCION_INMUTABLE} FROM PUBLIC")
            for rol in roles:
                cursor.execute(f'REVOKE EXECUTE ON FUNCTION {FUNCION_INMUTABLE} FROM "{rol}"')


class Migration(migrations.Migration):
    dependencies = [
        ("calificaciones", "0007_dominios_y_bitacora_sin_usuario"),
    ]

    # No se devuelven privilegios al revertir: dejar la API expuesta no es seguro.
    operations = [migrations.RunPython(endurecer, migrations.RunPython.noop)]
