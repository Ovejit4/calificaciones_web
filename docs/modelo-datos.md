# Modelo de datos

Base de datos PostgreSQL de Supabase. Los modelos están en `calificaciones/models.py` y las tablas se crean con las migraciones de `calificaciones/migrations/`. Los nombres de tabla se fijan con `db_table`, así coinciden con los del informe.

## Diagrama entidad-relación

Convenciones del diagrama:

- `||--o{` uno a muchos (el lado «uno» es obligatorio); `|o--o{` uno a muchos con clave foránea opcional (admite NULL).
- La línea punteada (`..`) es una referencia sin clave foránea.
- Las tablas que heredan de la clase abstracta `Trazabilidad` tienen `creado_en`, `creado_por_id`, `actualizado_en` y `actualizado_por_id`. Para no repetir 18 líneas, la relación con `USUARIO` de esas dos columnas se dibuja una vez por tabla con la etiqueta «creado_por / actualizado_por».

```mermaid
erDiagram
    AUTH_USERS ||--o| USUARIO : "auth_user_id (fk_usuario_auth, RESTRICT)"
    CORREDORA ||--o{ USUARIO : "corredora_id (PROTECT)"
    CORREDORA ||--o{ ARCHIVO_IMPORTACION : "corredora_id (PROTECT)"
    CORREDORA ||--o{ CALIFICACION_TRIBUTARIA : "corredora_id (PROTECT)"
    CORREDORA ||--o{ REPORTE_TRIBUTARIO : "corredora_id (PROTECT)"
    ARCHIVO_IMPORTACION |o--o{ CALIFICACION_TRIBUTARIA : "archivo_origen_id (PROTECT)"
    CALIFICACION_TRIBUTARIA ||--o{ FACTOR_CALIFICACION : "calificacion_id (CASCADE)"
    CALIFICACION_TRIBUTARIA ||--o{ MONTO_CALIFICACION : "calificacion_id (CASCADE)"
    CALIFICACION_TRIBUTARIA ||--o{ REPORTE_CALIFICACION : "calificacion_id (PROTECT)"
    REPORTE_TRIBUTARIO ||--o{ REPORTE_CALIFICACION : "reporte_id (CASCADE)"
    CALIFICACION_TRIBUTARIA ||--o{ ALERTA : "calificacion_id (CASCADE)"
    CALIFICACION_TRIBUTARIA |o--o{ ALERTA : "calificacion_anterior_id (SET NULL)"
    CALIFICACION_TRIBUTARIA |o..o{ BITACORA_AUDITORIA : "calificacion_id (sin FK)"
    USUARIO ||--o{ REPORTE_TRIBUTARIO : "generado_por_id (PROTECT)"
    USUARIO |o--o{ ALERTA : "resuelta_por_id (SET NULL)"
    USUARIO |o--o{ BITACORA_AUDITORIA : "usuario_id (PROTECT, NULL = Sistema)"
    USUARIO |o--o{ RESPALDO : "solicitado_por_id (SET NULL)"
    USUARIO |o--o{ USUARIO : "creado_por / actualizado_por"
    USUARIO |o--o{ CORREDORA : "creado_por / actualizado_por"
    USUARIO |o--o{ ARCHIVO_IMPORTACION : "creado_por / actualizado_por"
    USUARIO |o--o{ CALIFICACION_TRIBUTARIA : "creado_por / actualizado_por"
    USUARIO |o--o{ FACTOR_CALIFICACION : "creado_por / actualizado_por"
    USUARIO |o--o{ MONTO_CALIFICACION : "creado_por / actualizado_por"
    USUARIO |o--o{ REPORTE_TRIBUTARIO : "creado_por / actualizado_por"
    USUARIO |o--o{ REPORTE_CALIFICACION : "creado_por / actualizado_por"
    USUARIO |o--o{ ALERTA : "creado_por / actualizado_por"

    AUTH_USERS {
        uuid id PK "esquema auth de Supabase"
    }
    CORREDORA {
        bigint id PK
        varchar rut UK "12"
        varchar razon_social "150"
        varchar mercado "50"
    }
    USUARIO {
        bigint id PK
        uuid auth_user_id UK, FK
        varchar rut UK "12"
        varchar nombre "100"
        varchar email UK "254"
        varchar rol "ADMIN ANALISTA CORREDOR AUDITOR"
        bigint corredora_id FK
        boolean is_active
        boolean bloqueado
        smallint intentos_fallidos
        timestamptz bloqueado_hasta
    }
    ARCHIVO_IMPORTACION {
        bigint id PK
        bigint corredora_id FK
        varchar ruta_storage "500"
        varchar sha256 "64"
        varchar estado "PENDIENTE COMPLETADO FALLIDO"
        jsonb reporte_errores
    }
    CALIFICACION_TRIBUTARIA {
        bigint id PK
        bigint corredora_id FK
        smallint ejercicio
        varchar instrumento "50"
        integer secuencia
        varchar mercado "50"
        varchar origen "CORREDOR BOLSA"
        varchar estado "PENDIENTE EN_REVISION DECLARADO"
        varchar rut_inversionista "12"
        bigint archivo_origen_id FK
    }
    FACTOR_CALIFICACION {
        bigint id PK
        bigint calificacion_id FK
        smallint numero_factor "8 a 37"
        numeric valor "9,8 entre 0 y 1"
    }
    MONTO_CALIFICACION {
        bigint id PK
        bigint calificacion_id FK
        smallint numero_monto "1 a 29"
        numeric valor "18,2"
    }
    REPORTE_TRIBUTARIO {
        bigint id PK
        varchar tipo "DJ1949 DJ1922 CERT70"
        smallint periodo
        varchar formato "CSV XLSX"
        timestamptz fecha_generacion
        varchar rut_inversionista "12, opcional"
        bigint corredora_id FK
        bigint generado_por_id FK
        varchar ruta_storage "500"
        varchar sha256 "64"
        varchar estado_archivo "PENDIENTE COMPLETADO FALLIDO"
        text detalle_error
    }
    REPORTE_CALIFICACION {
        bigint reporte_id PK, FK
        bigint calificacion_id PK, FK
    }
    ALERTA {
        bigint id PK
        bigint calificacion_id FK
        bigint calificacion_anterior_id FK
        smallint numero_factor
        numeric valor_anterior "9,8"
        numeric valor_actual "9,8"
        numeric desviacion "12,8"
        varchar estado "ABIERTA VALIDADA CORREGIDA"
        bigint resuelta_por_id FK
        timestamptz resuelta_en
        text comentario
        timestamptz notificada_en
    }
    BITACORA_AUDITORIA {
        bigint id PK
        timestamptz fecha_hora
        varchar accion "30"
        varchar origen "30"
        jsonb valor_anterior
        jsonb valor_nuevo
        bigint usuario_id FK
        bigint calificacion_id "sin FK"
    }
    RESPALDO {
        bigint id PK
        timestamptz fecha
        varchar tipo "PROGRAMADO MANUAL"
        varchar estado "EN_CURSO COMPLETADO FALLIDO"
        varchar ruta_storage "500"
        varchar sha256 "64"
        bigint tamano_bytes
        varchar cifrado "60"
        text detalle_error
        bigint solicitado_por_id FK
        boolean soporte_notificado
    }
    DJANGO_SESSION {
        varchar session_key PK "40"
        text session_data
        timestamptz expire_date
    }
```

Además de las tablas de negocio existen `django_session` (sesiones del sitio, 15 minutos), `django_content_type` y `django_migrations` (internas de Django). No tienen relaciones con las tablas de negocio; las tres tienen RLS activado (migración 0006).

## Diccionario de datos

Tipos en PostgreSQL: `CharField` → `varchar(n)`, `DateTimeField` → `timestamp with time zone`, `PositiveSmallIntegerField` → `smallint` con `CHECK (>= 0)` que agrega Django, `DecimalField(p, s)` → `numeric(p, s)`, `JSONField` → `jsonb`, ids → `bigint` autoincremental.

### Columnas de trazabilidad (comunes)

Presentes en `corredora`, `usuario`, `archivo_importacion`, `calificacion_tributaria`, `factor_calificacion`, `monto_calificacion`, `reporte_tributario`, `reporte_calificacion` y `alerta`.

| Campo | Tipo | Restricción |
| --- | --- | --- |
| `creado_en` | timestamptz | NOT NULL, se fija al crear |
| `creado_por_id` | bigint | NULL, FK → `usuario.id` ON DELETE SET NULL |
| `actualizado_en` | timestamptz | NOT NULL, se actualiza en cada guardado |
| `actualizado_por_id` | bigint | NULL, FK → `usuario.id` ON DELETE SET NULL |

### corredora

| Campo | Tipo | Restricción |
| --- | --- | --- |
| `id` | bigint | PK |
| `rut` | varchar(12) | NOT NULL, UNIQUE; RUT chileno válido (validador `validar_rut`) |
| `razon_social` | varchar(150) | NOT NULL |
| `mercado` | varchar(50) | NOT NULL |

### usuario

Perfil de la aplicación. La contraseña **no** está aquí: la guarda Supabase Auth.

| Campo | Tipo | Restricción |
| --- | --- | --- |
| `id` | bigint | PK |
| `auth_user_id` | uuid | NOT NULL, UNIQUE; FK `fk_usuario_auth` → `auth.users(id)` ON DELETE RESTRICT (creada por SQL en 0008/0009) |
| `rut` | varchar(12) | NOT NULL, UNIQUE; RUT válido |
| `nombre` | varchar(100) | NOT NULL |
| `email` | varchar(254) | NOT NULL, UNIQUE |
| `rol` | varchar(10) | NOT NULL; CHECK `ck_usuario_rol` ∈ {ADMIN, ANALISTA, CORREDOR, AUDITOR} |
| `corredora_id` | bigint | NOT NULL, FK → `corredora.id` ON DELETE PROTECT |
| `is_active` | boolean | NOT NULL, por defecto true (false = desactivado) |
| `bloqueado` | boolean | NOT NULL, por defecto false (bloqueo manual del Administrador) |
| `intentos_fallidos` | smallint | NOT NULL, ≥ 0, por defecto 0 |
| `bloqueado_hasta` | timestamptz | NULL (bloqueo temporal por intentos fallidos) |

El estado que se muestra (Activo, Bloqueado, Inactivo) **no se guarda**: se calcula de `is_active`, `bloqueado` y `bloqueado_hasta` (propiedad `Usuario.estado`).

### archivo_importacion

| Campo | Tipo | Restricción |
| --- | --- | --- |
| `id` | bigint | PK |
| `corredora_id` | bigint | NOT NULL, FK → `corredora.id` ON DELETE PROTECT |
| `ruta_storage` | varchar(500) | NOT NULL; `cargas-csv/<corredora>/<fecha>/<sha256>.csv` |
| `sha256` | varchar(64) | NOT NULL; hash SHA-256 del archivo; CHECK `ck_archivo_sha256`: 64 caracteres hexadecimales en minúsculas o vacío |
| `estado` | varchar(15) | NOT NULL, por defecto PENDIENTE; CHECK `ck_archivo_estado` ∈ {PENDIENTE, COMPLETADO, FALLIDO} |
| `reporte_errores` | jsonb | NULL; errores por fila del lote fallido |

### calificacion_tributaria

| Campo | Tipo | Restricción |
| --- | --- | --- |
| `id` | bigint | PK |
| `corredora_id` | bigint | NOT NULL, FK → `corredora.id` ON DELETE PROTECT |
| `ejercicio` | smallint | NOT NULL, ≥ 0 |
| `instrumento` | varchar(50) | NOT NULL |
| `secuencia` | integer | NOT NULL |
| `mercado` | varchar(50) | NOT NULL |
| `origen` | varchar(10) | NOT NULL; CHECK `ck_calificacion_origen` ∈ {CORREDOR, BOLSA} |
| `estado` | varchar(20) | NOT NULL; CHECK `ck_calificacion_estado` ∈ {PENDIENTE, EN_REVISION, DECLARADO} |
| `rut_inversionista` | varchar(12) | NOT NULL; RUT válido |
| `archivo_origen_id` | bigint | NULL, FK → `archivo_importacion.id` ON DELETE PROTECT (NULL = ingreso manual) |

UNIQUE `uq_calificacion_negocio` (`corredora_id`, `ejercicio`, `mercado`, `instrumento`, `secuencia`, `origen`).

### factor_calificacion

| Campo | Tipo | Restricción |
| --- | --- | --- |
| `id` | bigint | PK |
| `calificacion_id` | bigint | NOT NULL, FK → `calificacion_tributaria.id` ON DELETE CASCADE |
| `numero_factor` | smallint | NOT NULL; CHECK `ck_factor_numero_8_37` entre 8 y 37 |
| `valor` | numeric(9,8) | NOT NULL; CHECK `ck_factor_valor_0_1` entre 0 y 1 |

UNIQUE `uq_factor_numero` (`calificacion_id`, `numero_factor`). La regla «la suma de los factores 8 al 16 no puede exceder 1» abarca varias filas, por eso se valida en la aplicación (`validadores.validar_factores`) dentro de la transacción de guardado, sobre el conjunto final de factores.

### monto_calificacion

| Campo | Tipo | Restricción |
| --- | --- | --- |
| `id` | bigint | PK |
| `calificacion_id` | bigint | NOT NULL, FK → `calificacion_tributaria.id` ON DELETE CASCADE |
| `numero_monto` | smallint | NOT NULL; CHECK `ck_monto_numero_1_29` entre 1 y 29 |
| `valor` | numeric(18,2) | NOT NULL |

UNIQUE `uq_monto_numero` (`calificacion_id`, `numero_monto`).

### reporte_tributario

| Campo | Tipo | Restricción |
| --- | --- | --- |
| `id` | bigint | PK |
| `tipo` | varchar(10) | NOT NULL; CHECK `ck_reporte_tipo` ∈ {DJ1949, DJ1922, CERT70} |
| `periodo` | smallint | NOT NULL, ≥ 0 |
| `formato` | varchar(10) | NOT NULL; CHECK `ck_reporte_formato` ∈ {CSV, XLSX} |
| `fecha_generacion` | timestamptz | NOT NULL, se fija al crear |
| `rut_inversionista` | varchar(12) | NOT NULL, puede ser vacío (filtro opcional) |
| `corredora_id` | bigint | NOT NULL, FK → `corredora.id` ON DELETE PROTECT |
| `generado_por_id` | bigint | NOT NULL, FK → `usuario.id` ON DELETE PROTECT |
| `ruta_storage` | varchar(500) | NOT NULL, puede ser vacío si falló |
| `sha256` | varchar(64) | NOT NULL, puede ser vacío si falló; CHECK `ck_reporte_sha256`: 64 caracteres hexadecimales en minúsculas o vacío |
| `estado_archivo` | varchar(15) | NOT NULL, por defecto PENDIENTE; CHECK `ck_reporte_estado_archivo` |
| `detalle_error` | text | NOT NULL, puede ser vacío |

### reporte_calificacion

Tabla intermedia (muchos a muchos) entre reportes y calificaciones.

| Campo | Tipo | Restricción |
| --- | --- | --- |
| `reporte_id` | bigint | PK compuesta, FK → `reporte_tributario.id` ON DELETE CASCADE |
| `calificacion_id` | bigint | PK compuesta, FK → `calificacion_tributaria.id` ON DELETE PROTECT |

La PK compuesta (`reporte_id`, `calificacion_id`) usa `CompositePrimaryKey` de Django 5.2. `PROTECT` impide borrar una calificación que ya fue declarada en un reporte.

### alerta

| Campo | Tipo | Restricción |
| --- | --- | --- |
| `id` | bigint | PK |
| `calificacion_id` | bigint | NOT NULL, FK → `calificacion_tributaria.id` ON DELETE CASCADE |
| `calificacion_anterior_id` | bigint | NULL, FK → `calificacion_tributaria.id` ON DELETE SET NULL |
| `numero_factor` | smallint | NOT NULL, ≥ 0 |
| `valor_anterior` | numeric(9,8) | NOT NULL |
| `valor_actual` | numeric(9,8) | NOT NULL |
| `desviacion` | numeric(12,8) | NOT NULL |
| `estado` | varchar(10) | NOT NULL, por defecto ABIERTA; CHECK `ck_alerta_estado` ∈ {ABIERTA, VALIDADA, CORREGIDA} |
| `resuelta_por_id` | bigint | NULL, FK → `usuario.id` ON DELETE SET NULL |
| `resuelta_en` | timestamptz | NULL |
| `comentario` | text | NOT NULL, puede ser vacío; obligatorio al resolver (lo exige la aplicación) |
| `notificada_en` | timestamptz | NULL; cuándo se envió el correo |

### bitacora_auditoria

Sin columnas de trazabilidad (es inmutable: no hay «actualizado»).

| Campo | Tipo | Restricción |
| --- | --- | --- |
| `id` | bigint | PK |
| `fecha_hora` | timestamptz | NOT NULL, se fija al crear |
| `accion` | varchar(30) | NOT NULL (CREAR, MODIFICAR, ELIMINAR, CARGA_MASIVA, ACCESO_DENEGADO, BLOQUEO, RESPALDO, … ver `auditoria.ACCIONES`) |
| `origen` | varchar(30) | NOT NULL (Ingreso manual, Archivo de carga masiva CSV, Administración, Seguridad, Reportes tributarios, Respaldos) |
| `valor_anterior` | jsonb | NULL; instantánea antes del cambio |
| `valor_nuevo` | jsonb | NULL; instantánea después del cambio |
| `usuario_id` | bigint | NULL, FK → `usuario.id` ON DELETE PROTECT; NULL = operación automática («Sistema») |
| `calificacion_id` | bigint | NULL, **sin** FK (referencia histórica) |

Triggers de la migración 0003 rechazan `UPDATE`, `DELETE` y `TRUNCATE`.

### respaldo

| Campo | Tipo | Restricción |
| --- | --- | --- |
| `id` | bigint | PK |
| `fecha` | timestamptz | NOT NULL, por defecto ahora |
| `tipo` | varchar(10) | NOT NULL; CHECK `ck_respaldo_tipo` ∈ {PROGRAMADO, MANUAL} |
| `estado` | varchar(10) | NOT NULL, por defecto EN_CURSO; CHECK `ck_respaldo_estado` ∈ {EN_CURSO, COMPLETADO, FALLIDO} |
| `ruta_storage` | varchar(500) | NOT NULL, puede ser vacío |
| `sha256` | varchar(64) | NOT NULL, puede ser vacío; hash del archivo **cifrado**; CHECK `ck_respaldo_sha256`: 64 caracteres hexadecimales en minúsculas o vacío |
| `tamano_bytes` | bigint | NOT NULL, por defecto 0 |
| `cifrado` | varchar(60) | NOT NULL, puede ser vacío; algoritmo usado |
| `detalle_error` | text | NOT NULL, puede ser vacío |
| `solicitado_por_id` | bigint | NULL, FK → `usuario.id` ON DELETE SET NULL; NULL en el programado |
| `soporte_notificado` | boolean | NOT NULL, por defecto false |

## Llaves únicas y restricciones CHECK

| Tabla | Nombre | Tipo | Regla |
| --- | --- | --- | --- |
| corredora | (automático) | UNIQUE | `rut` |
| usuario | (automático) | UNIQUE | `auth_user_id`, `rut`, `email` (cada una por separado) |
| usuario | `ck_usuario_rol` | CHECK | rol en el dominio de roles |
| archivo_importacion | `ck_archivo_estado` | CHECK | estado en {PENDIENTE, COMPLETADO, FALLIDO} |
| archivo_importacion | `ck_archivo_sha256` | CHECK | sha256 vacío o 64 caracteres hexadecimales en minúsculas (`^([0-9a-f]{64})?$`) |
| calificacion_tributaria | `uq_calificacion_negocio` | UNIQUE | (corredora, ejercicio, mercado, instrumento, secuencia, origen) |
| calificacion_tributaria | `ck_calificacion_origen` | CHECK | origen en {CORREDOR, BOLSA} |
| calificacion_tributaria | `ck_calificacion_estado` | CHECK | estado en {PENDIENTE, EN_REVISION, DECLARADO} |
| factor_calificacion | `uq_factor_numero` | UNIQUE | (calificacion, numero_factor) |
| factor_calificacion | `ck_factor_numero_8_37` | CHECK | 8 ≤ numero_factor ≤ 37 |
| factor_calificacion | `ck_factor_valor_0_1` | CHECK | 0 ≤ valor ≤ 1 |
| monto_calificacion | `uq_monto_numero` | UNIQUE | (calificacion, numero_monto) |
| monto_calificacion | `ck_monto_numero_1_29` | CHECK | 1 ≤ numero_monto ≤ 29 |
| reporte_tributario | `ck_reporte_tipo` | CHECK | tipo en {DJ1949, DJ1922, CERT70} |
| reporte_tributario | `ck_reporte_estado_archivo` | CHECK | estado_archivo en {PENDIENTE, COMPLETADO, FALLIDO} |
| reporte_tributario | `ck_reporte_formato` | CHECK | formato en {CSV, XLSX} |
| reporte_tributario | `ck_reporte_sha256` | CHECK | sha256 vacío o 64 caracteres hexadecimales en minúsculas |
| reporte_calificacion | (PK) | PRIMARY KEY | (reporte_id, calificacion_id) |
| alerta | `ck_alerta_estado` | CHECK | estado en {ABIERTA, VALIDADA, CORREGIDA} |
| alerta | `uq_alerta_abierta` | UNIQUE parcial | (calificacion, numero_factor) solo donde estado = ABIERTA: una sola alerta abierta por calificación y factor |
| respaldo | `ck_respaldo_estado` | CHECK | estado en {EN_CURSO, COMPLETADO, FALLIDO} |
| respaldo | `ck_respaldo_tipo` | CHECK | tipo en {PROGRAMADO, MANUAL} |
| respaldo | `ck_respaldo_sha256` | CHECK | sha256 vacío o 64 caracteres hexadecimales en minúsculas |
| usuario | `fk_usuario_auth` | FOREIGN KEY | `auth_user_id` → `auth.users(id)` ON DELETE RESTRICT (solo en Supabase) |

Los CHECK de dominio se generan con la función `dominio()` de `models.py` a partir de las mismas listas de opciones que usa la aplicación, así la base y el código no pueden divergir. Los CHECK de `sha256` se generan con `sha256_valido()`. Las reglas de negocio que dependen de varias filas o de un cálculo (suma de factores 8 al 16, RUT con dígito verificador) se validan en la aplicación dentro de la transacción. La unicidad de la alerta abierta por factor la revisa la aplicación al evaluar las alertas y, desde la migración 0011, también la garantiza la base con `uq_alerta_abierta`.

## Normalización

### Primera forma normal (1FN)

- Todas las columnas son atómicas: un RUT, un número, un estado.
- **Sin grupos repetidos.** Una calificación tiene hasta 30 factores (8 al 37) y hasta 29 montos. En lugar de 30 columnas `factor_8 … factor_37` y 29 columnas `monto_1 … monto_29` en `calificacion_tributaria`, cada factor y cada monto es una **fila** de `factor_calificacion` o `monto_calificacion`, identificada por (`calificacion_id`, `numero_factor`) o (`calificacion_id`, `numero_monto`), ambas con restricción UNIQUE. Ventajas:
  - Un factor no informado simplemente no existe (no hay columnas NULL de relleno).
  - El rango válido de cada número se controla con un CHECK (8–37, 1–29) y el valor con otro (0–1 para factores).
  - Agregar o quitar un factor no cambia el esquema.
- Cada tabla tiene clave primaria (`id`, o la compuesta de `reporte_calificacion`).

### Segunda forma normal (2FN)

- En las tablas con clave natural compuesta, los atributos dependen de la clave **completa**:
  - `factor_calificacion.valor` depende de (`calificacion_id`, `numero_factor`), no solo de la calificación ni solo del número.
  - `monto_calificacion.valor` depende de (`calificacion_id`, `numero_monto`).
  - `reporte_calificacion` no tiene atributos propios aparte de la trazabilidad: solo vincula.
- Los datos que dependen solo de la calificación (ejercicio, instrumento, mercado, RUT del inversionista) están en `calificacion_tributaria`, no repetidos en cada factor.

### Tercera forma normal (3FN)

Dependencias funcionales principales:

| Tabla | Dependencias |
| --- | --- |
| corredora | `id` → rut, razon_social, mercado; `rut` → id (clave candidata) |
| usuario | `id` → auth_user_id, rut, nombre, email, rol, corredora_id, estado de cuenta; `rut`, `email` y `auth_user_id` son claves candidatas |
| calificacion_tributaria | `id` → todos sus atributos; (corredora_id, ejercicio, mercado, instrumento, secuencia, origen) → id (clave candidata) |
| factor_calificacion | (calificacion_id, numero_factor) → valor |
| monto_calificacion | (calificacion_id, numero_monto) → valor |
| reporte_tributario | `id` → tipo, periodo, formato, corredora_id, generado_por_id, archivo |
| archivo_importacion | `id` → corredora_id, ruta_storage, sha256, estado, reporte_errores |
| alerta | `id` → calificacion_id, calificacion_anterior_id, numero_factor, valor_anterior, valor_actual, desviacion, estado, resuelta_por_id, resuelta_en, comentario, notificada_en |
| respaldo | `id` → fecha, tipo, estado, ruta_storage, sha256, tamano_bytes, cifrado, detalle_error, solicitado_por_id, soporte_notificado |
| bitacora_auditoria | `id` → fecha_hora, accion, origen, valor_anterior, valor_nuevo, usuario_id, calificacion_id (sin clave foránea) |

No hay dependencias transitivas entre atributos no clave:

- Los datos de la corredora (razón social, RUT) **no** se copian en usuarios, calificaciones ni reportes; se referencian por `corredora_id`.
- Los datos del autor de un cambio no se copian; se referencian por `creado_por_id` / `actualizado_por_id`.
- El estado de una **declaración** no se guarda: se calcula al consultar a partir de los estados de sus calificaciones (`portal/views.py`, `estado_declaracion`). Lo mismo el estado de la cuenta de un usuario (`Usuario.estado`).
- `calificacion_tributaria.mercado` es parte de la clave de negocio de la calificación (viene en cada fila del CSV) y no se deriva de `corredora.mercado`.

### Desnormalizaciones deliberadas

| Dónde | Qué se repite | Por qué |
| --- | --- | --- |
| `bitacora_auditoria.valor_anterior` / `valor_nuevo` (jsonb) | Instantánea completa de la calificación con sus factores y montos en ese momento | La bitácora debe mostrar **qué** cambió aunque después la calificación se modifique o se elimine. Si guardara solo una referencia, el historial cambiaría con los datos. Es inmutable (triggers 0003), así que la copia no puede quedar inconsistente. |
| `bitacora_auditoria.calificacion_id` sin clave foránea | Referencia a una calificación que puede ya no existir | Con FK, eliminar una calificación obligaría a borrar o modificar su historial, lo que la bitácora inmutable prohíbe. |
| `alerta.valor_anterior`, `valor_actual`, `desviacion` | Valores de los factores comparados y la desviación calculada | Registran los valores **al momento de detectar** la variación. Los factores pueden corregirse después y la alerta debe seguir mostrando qué se detectó y qué se validó. La desviación se guarda para ordenar y filtrar sin recalcular. |
| `reporte_tributario.corredora_id` | La corredora también se deduce de las calificaciones del reporte | Se genera un reporte por corredora y la autorización de descarga del Corredor se decide con esta columna, sin recorrer el detalle. |
| `respaldo.sha256`, `tamano_bytes`, `archivo_importacion.sha256` | Datos calculables del archivo en Storage | Verifican la integridad del archivo al restaurar o importar: no se pueden recalcular desde el propio archivo si fue alterado. |

## Índices

PostgreSQL crea automáticamente un índice por cada clave primaria y cada restricción UNIQUE. Django crea además un índice por cada clave foránea, salvo que se declare `db_index=False`. Por eso no se agregan índices para:

- La búsqueda por clave de negocio y el filtro por (corredora, ejercicio): los cubre `uq_calificacion_negocio` por su prefijo (`corredora_id`, `ejercicio`, …).
- Los factores y montos de una calificación: los cubren `uq_factor_numero` y `uq_monto_numero`, que empiezan por `calificacion_id`.
- Las relaciones por clave foránea (`corredora_id`, `calificacion_id`, `usuario_id`, etc.).

Cuatro claves foráneas **no tienen índice propio** (`db_index=False`, migración 0011) porque un índice UNIQUE o la clave primaria ya empieza por esa columna y lo cubre por su prefijo; un índice aparte solo duplicaría escrituras y espacio:

| Clave foránea | La cubre |
| --- | --- |
| `calificacion_tributaria.corredora_id` | `uq_calificacion_negocio` (`corredora_id`, `ejercicio`, …) |
| `factor_calificacion.calificacion_id` | `uq_factor_numero` (`calificacion_id`, `numero_factor`) |
| `monto_calificacion.calificacion_id` | `uq_monto_numero` (`calificacion_id`, `numero_monto`) |
| `reporte_calificacion.reporte_id` | clave primaria compuesta (`reporte_id`, `calificacion_id`) |

Índices explícitos (declarados en `Meta.indexes` de `calificaciones/models.py`):

| Índice | Tabla | Columnas | Migración | Consulta que atiende |
| --- | --- | --- | --- | --- |
| `ix_alerta_estado` | alerta | `estado` | 0005 | Contador de alertas abiertas del menú y filtro de la pantalla Alertas |
| `ix_calificacion_estado` | calificacion_tributaria | `estado` | 0010 | Conteos por estado de Inicio y calificaciones En revisión |
| `ix_calificacion_ejer_estado` | calificacion_tributaria | `ejercicio`, `estado` | 0010 | Reportes elegibles (ejercicio = período y estado distinto de Pendiente) y filtro por ejercicio |
| `ix_bitacora_fecha` | bitacora_auditoria | `fecha_hora`, `id` | 0010 | Consulta de la bitácora ordenada por fecha y filtro por rango de fechas |
| `ix_bitacora_accion_fecha` | bitacora_auditoria | `accion`, `fecha_hora` | 0010 | Filtro por acción con el mismo orden y lista de acciones |
| `ix_reporte_fecha` | reporte_tributario | `fecha_generacion`, `id` | 0010 | Historial de reportes ordenado por fecha |
| `ix_respaldo_fecha` | respaldo | `fecha`, `id` | 0010 | Historial de respaldos y último respaldo |
| `ix_respaldo_estado_fecha` | respaldo | `estado`, `fecha` | 0010 | Filtro por estado, último respaldo COMPLETADO y regla de un programado por día |

La migración 0010 agrega siete índices (todos los de la tabla salvo `ix_alerta_estado`). Además, se mantiene el índice de la clave foránea `reporte_tributario.corredora_id`, que usan la comprobación PROTECT al eliminar una corredora (`corredora_eliminar`) y el `select_related("corredora")` del historial de reportes (el Corredor no entra a la pantalla Reportes, así que no hay un historial filtrado por su corredora).

Los filtros de fecha de la bitácora y de la regla del respaldo diario comparan con límites de fecha y hora (`fecha_hora >= inicio del día`) en lugar de `fecha_hora__date`, porque una condición sobre la fecha truncada no puede usar el índice.

## Migraciones

| Migración | Qué hace |
| --- | --- |
| `0001_initial` | Crea las tablas `corredora`, `usuario`, `archivo_importacion`, `calificacion_tributaria`, `factor_calificacion`, `monto_calificacion`, `reporte_tributario`, `reporte_calificacion` (PK compuesta) y `bitacora_auditoria`, con sus claves foráneas, `uq_calificacion_negocio`, `uq_factor_numero`, `uq_monto_numero`, `ck_factor_valor_0_1` y `ck_monto_numero_1_29`. |
| `0002_alter_..._and_more` | Agrega el validador de RUT a los campos `rut` y `rut_inversionista` (solo cambia el estado de Django, no el esquema) y el CHECK `ck_factor_numero_8_37`. |
| `0003_bitacora_inmutable` | Triggers que rechazan UPDATE, DELETE y TRUNCATE sobre `bitacora_auditoria` (función `bitacora_auditoria_inmutable()` en PostgreSQL; triggers equivalentes en SQLite para las pruebas). |
| `0004_usuario_bloqueo` | Agrega `bloqueado`, `intentos_fallidos` y `bloqueado_hasta` a `usuario`. |
| `0005_alerta_respaldo` | Crea las tablas `respaldo` y `alerta` con el índice `ix_alerta_estado`. |
| `0006_activar_rls` | Activa Row Level Security en todas las tablas de la aplicación y en `django_session`, `django_content_type` y `django_migrations` (solo PostgreSQL). Al revertir no se desactiva. |
| `0007_dominios_y_bitacora_sin_usuario` | `bitacora_auditoria.usuario_id` admite NULL (eventos del sistema) y agrega los CHECK de dominio de rol, origen, estados y tipos. En SQLite vuelve a crear los triggers de 0003, que se pierden al reconstruir la tabla. |
| `0008_endurecer_supabase` | Quita todos los privilegios de los roles `anon` y `authenticated` sobre tablas, secuencias y funciones del esquema `public` (también para objetos futuros); crea `fk_usuario_auth`; elimina un trigger duplicado creado a mano; fija `search_path` vacío en la función de 0003 y le quita EXECUTE a PUBLIC. Solo PostgreSQL, idempotente. |
| `0009_estado_calificacion_y_supabase` | CHECK `ck_calificacion_estado`; campo `respaldo.soporte_notificado` y etiquetas «Correcto» / «Falló»; deja `fk_usuario_auth` con ON DELETE RESTRICT y agrega el tipo MIME de Excel al bucket de reportes si tiene lista de tipos. |
| `0010_indices_consultas` | Agrega los siete índices de consulta de la sección [Índices](#índices) en `calificacion_tributaria`, `bitacora_auditoria`, `reporte_tributario` y `respaldo`. No cambia datos ni restricciones. |
| `0011_integridad_indices_y_restricciones` | Quita el índice propio de cuatro claves foráneas cubiertas por un UNIQUE o por la clave primaria (`db_index=False`, ver [Índices](#índices)); agrega los CHECK `ck_archivo_sha256`, `ck_reporte_sha256`, `ck_respaldo_sha256` y `ck_reporte_formato`, y el UNIQUE parcial `uq_alerta_abierta`. Si en la base ya hubiera filas que no cumplen una restricción (por ejemplo dos alertas abiertas para el mismo factor), la migración falla y hay que corregir esos datos antes. |

Para aplicarlas: `python manage.py migrate`. Para ver el estado: `python manage.py showmigrations calificaciones`. Las partes de SQL propias de PostgreSQL de las migraciones 0006, 0008 y 0009 no hacen nada en SQLite, por eso las pruebas locales no necesitan Supabase.
