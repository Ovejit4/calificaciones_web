# Integración con Supabase

> Este documento reemplaza la versión anterior, que describía la etapa de demostración con datos ficticios y la integración como pendiente. **La integración con Supabase está implementada.** Este archivo resume qué servicio se usa para qué y enlaza a la documentación detallada.

## Servicios usados

| Servicio de Supabase | Uso en el sistema | Variables | Código |
| --- | --- | --- | --- |
| **PostgreSQL** (Session pooler, SSL) | Base de datos de la aplicación: todas las tablas, restricciones, triggers de la bitácora y sesiones de Django | `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | `calificaciones_web/settings.py`, `calificaciones/migrations/` |
| **Auth** | Validación de correo y contraseña al ingresar | `SUPABASE_URL`, `SUPABASE_KEY` | `calificaciones/acceso.py` |
| **Auth (Admin API)** | Crear cuentas, borrar una cuenta huérfana y enviar el correo para definir o restablecer la contraseña | `SUPABASE_URL`, `SUPABASE_SERVICE_KEY` | `calificaciones/supabase_auth.py` |
| **Storage** (buckets privados) | `cargas-csv`: CSV aprobados; `reportes`: reportes CSV y Excel; `respaldos`: respaldos cifrados | `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `SUPABASE_BUCKET_*` (opcionales) | `cargas/almacenamiento.py` |

La aplicación se comunica con Auth y Storage por su API REST con `urllib` (no usa el SDK de Supabase). La clave de servicio solo se usa en el servidor.

## Vínculo entre la cuenta de Auth y el perfil

- Cada fila de `usuario` tiene `auth_user_id` = `id` de `auth.users`, con la clave foránea `fk_usuario_auth` ON DELETE RESTRICT (migraciones 0008 y 0009).
- El ingreso busca el perfil por RUT o correo, valida la contraseña en Auth con el correo del perfil y exige que el `id` devuelto coincida con `auth_user_id`.
- El rol, la corredora y el estado de la cuenta (activo, bloqueado) están en `usuario`, no en Auth.

## Protección de la base

- Row Level Security activado en todas las tablas sin políticas (migración 0006): la API REST pública no puede leer ni escribir.
- Privilegios revocados a `anon` y `authenticated` (migración 0008).
- Bitácora inmutable por triggers (migración 0003).

## Estado

| Elemento | Estado |
| --- | --- |
| Migraciones 0001 a 0011 | Implementadas. Aplicar con `python manage.py migrate` (ver README) |
| Buckets `cargas-csv`, `reportes`, `respaldos` | Se crean a mano en el panel de Supabase, privados |

## Aplicar las migraciones 0010 y 0011

La 0010 solo agrega índices. La 0011 quita cuatro índices duplicados y agrega restricciones nuevas (`ck_reporte_formato`, `ck_archivo_sha256`, `ck_reporte_sha256`, `ck_respaldo_sha256` y el UNIQUE parcial `uq_alerta_abierta`). Detalle en [modelo-datos.md](modelo-datos.md#migraciones). **Si en la base ya hay filas que no cumplen una restricción nueva, la 0011 falla** y no se aplica. Por eso, antes de migrar, revise los datos en **SQL Editor** de Supabase. Las tres consultas deben devolver **cero filas**:

```sql
-- 1. Reportes con formato distinto de CSV o XLSX (ck_reporte_formato)
SELECT id, formato FROM reporte_tributario WHERE formato NOT IN ('CSV', 'XLSX');

-- 2. Más de una alerta ABIERTA para la misma calificación y factor (uq_alerta_abierta)
SELECT calificacion_id, numero_factor, count(*) AS abiertas
FROM alerta
WHERE estado = 'ABIERTA'
GROUP BY calificacion_id, numero_factor
HAVING count(*) > 1;

-- 3. sha256 que no es vacío ni 64 caracteres hexadecimales en minúsculas (ck_*_sha256)
SELECT 'archivo_importacion' AS tabla, id, sha256 FROM archivo_importacion WHERE sha256 !~ '^([0-9a-f]{64})?$'
UNION ALL
SELECT 'reporte_tributario', id, sha256 FROM reporte_tributario WHERE sha256 !~ '^([0-9a-f]{64})?$'
UNION ALL
SELECT 'respaldo', id, sha256 FROM respaldo WHERE sha256 !~ '^([0-9a-f]{64})?$';
```

Si alguna devuelve filas, corrija esos datos antes de migrar. Por ejemplo, en las alertas duplicadas deje una sola ABIERTA y resuelva las demás desde la pantalla **Alertas**, para que quede el registro en la bitácora. Luego, con el `.env` apuntando a Supabase:

```bash
python manage.py migrate
python manage.py showmigrations calificaciones
```

`showmigrations` debe mostrar `[X]` en `0010_indices_consultas` y `0011_integridad_indices_y_restricciones`.

## Dónde seguir leyendo

| Tema | Documento |
| --- | --- |
| Preparar Supabase paso a paso | [README → Preparar Supabase](../README.md#preparar-supabase) |
| Variables de entorno | [README → Variables de entorno](../README.md#variables-de-entorno) |
| Componentes y flujos | [arquitectura.md](arquitectura.md) |
| Tablas, relaciones y migraciones | [modelo-datos.md](modelo-datos.md) |
| RLS, privilegios y controles de seguridad | [seguridad.md](seguridad.md) |
| Respaldos y rotación de claves | [operacion.md](operacion.md) |
