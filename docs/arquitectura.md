# Arquitectura

Este documento describe cómo está construido el Mantenedor de Calificaciones Tributarias NUAM: sus capas, sus componentes y los flujos principales. Todo lo descrito corresponde al código de la rama actual; cada sección indica los archivos de referencia.

## Capas

| Capa | Tecnología | Responsabilidad | Archivos |
| --- | --- | --- | --- |
| Presentación | Plantillas de Django, Bootstrap 5.3.9 local, CSS y JS propios | Pantallas, formularios, modo oscuro, mensajes del proyecto 1 | `portal/templates/`, `portal/static/`, `cargas/templates/` |
| Control de acceso | Middleware `RequiereSesion` | Exige sesión válida y revisa la matriz `PERMISOS` en **cada** solicitud | `calificaciones/permisos.py` |
| Aplicación (vistas) | Vistas de Django | Atienden cada pantalla, validan formularios y llaman a la lógica | `calificaciones/vistas_*.py`, `calificaciones/acceso.py`, `cargas/views.py`, `portal/views.py`, `portal/operacion.py` |
| Lógica de negocio | Módulos de Python | Reglas de factores, cálculo, bitácora, alertas, reportes, respaldos, importación CSV | `calificaciones/models.py`, `validadores.py`, `calculo.py`, `auditoria.py`, `alertas.py`, `reportes.py`, `respaldos.py`, `cargas/importacion.py` |
| Integraciones | `urllib` (HTTP) y `send_mail` | Supabase Auth, Supabase Storage, correo SMTP | `calificaciones/acceso.py`, `calificaciones/supabase_auth.py`, `cargas/almacenamiento.py` |
| Datos | PostgreSQL de Supabase (SQLite solo en pruebas o sin `POSTGRES_HOST`) | Tablas, restricciones, triggers, RLS | `calificaciones/models.py`, `calificaciones/migrations/` |
| Plataforma | Vercel | Ejecuta Django, termina TLS, ejecuta los crons | `vercel.json`, `calificaciones_web/settings.py`, `calificaciones_web/wsgi.py` |

### Apps de Django

| App | Contenido |
| --- | --- |
| `calificaciones` | Modelos y migraciones, permisos y middleware, ingreso, bitácora, mantenedor, cálculo, alertas, reportes, respaldos, administración de usuarios y corredoras, comando `respaldar`. |
| `cargas` | Carga masiva CSV: prevalidación (`csv_carga.py`), análisis e importación (`importacion.py`) y almacenamiento en Supabase Storage (`almacenamiento.py`), usado también por reportes y respaldos. |
| `portal` | Plantillas base y de cada pantalla, estáticos, etiquetas de plantilla (`estatico`, formato es-CL), vistas de Acceso, Inicio y Declaraciones (`views.py`) y de Cálculo y Alertas (`operacion.py`). |

Django se usa sin `django.contrib.auth` ni `django.contrib.admin`: la identidad la entrega Supabase Auth y el perfil vive en la tabla propia `usuario`. Las sesiones se guardan en la base de datos (`django_session`), con duración de 15 minutos de inactividad.

## Diagrama de componentes

```mermaid
flowchart LR
    nav["Navegador<br/>HTML + Bootstrap 5.3.9"]
    cron["Vercel Cron<br/>03:00 y 04:00 UTC"]

    subgraph vercel["Vercel"]
        subgraph django["Django 5.2"]
            mw["Middleware<br/>Security, WhiteNoise, Session, Common,<br/>CSRF, XFrameOptions, RequiereSesion"]
            cal["App calificaciones<br/>mantenedor, bitácora, alertas,<br/>reportes, respaldos, usuarios"]
            car["App cargas<br/>CSV y Storage"]
            por["App portal<br/>plantillas y estáticos"]
        end
    end

    subgraph supabase["Supabase"]
        pg[("PostgreSQL<br/>RLS + triggers")]
        auth["Auth<br/>correo y contraseña"]
        st["Storage<br/>cargas-csv, reportes, respaldos"]
    end

    smtp["Servidor SMTP"]

    nav -->|HTTPS| mw
    cron -->|"GET /respaldos/programado/<br/>Bearer CRON_SECRET"| mw
    mw --> cal
    mw --> car
    mw --> por
    cal -->|"psycopg + SSL<br/>session pooler"| pg
    car --> pg
    cal -->|"REST: token y admin"| auth
    car -->|REST privado| st
    cal -->|REST privado| st
    cal -->|send_mail| smtp
```

## Flujo de una petición

Todas las pantallas internas pasan por el mismo camino. Las únicas páginas públicas son `acceso`, `ingresar`, `salir` y `respaldo_programado` (este último exige `CRON_SECRET` dentro de la vista).

Orden del middleware (`MIDDLEWARE` en `calificaciones_web/settings.py`):

1. `SecurityMiddleware`: agrega `X-Content-Type-Options` y `Referrer-Policy` a todas las respuestas; fuera de desarrollo además redirige a HTTPS y agrega HSTS.
2. `WhiteNoiseMiddleware`: si la ruta es un archivo de `/static/`, lo responde aquí mismo y la solicitud no sigue.
3. `SessionMiddleware`, `CommonMiddleware`, `CsrfViewMiddleware`, `XFrameOptionsMiddleware`.
4. `RequiereSesion`: sesión y matriz de permisos.

Los archivos estáticos (CSS, JS, Bootstrap) son **públicos**: los necesita la propia pantalla de Acceso antes de ingresar. WhiteNoise los entrega antes de `RequiereSesion`, así que nunca piden sesión. Como `SecurityMiddleware` va antes, la redirección a HTTPS y sus cabeceras de seguridad también se aplican a los estáticos.

```mermaid
sequenceDiagram
    autonumber
    participant N as Navegador
    participant M as Middleware de Django
    participant R as RequiereSesion
    participant V as Vista
    participant B as PostgreSQL

    N->>M: GET o POST con cookie de sesión
    M->>M: SecurityMiddleware (HTTPS y cabeceras)
    alt Ruta /static/ (WhiteNoise)
        M-->>N: 200 con el archivo, sin pasar por la sesión
    end
    M->>M: SessionMiddleware, CommonMiddleware, CSRF, X-Frame-Options
    M->>R: process_view con el nombre de la URL
    alt Página pública
        R->>V: continúa sin revisar sesión
    else Sin usuario_id en la sesión
        R-->>N: 302 a /acceso/
    else Usuario desactivado o bloqueado
        R->>B: relee el usuario
        R-->>N: cierra la sesión y 302 a /acceso/
    else Rol sin permiso para la pantalla
        R->>B: registra ACCESO_DENEGADO en la bitácora
        R-->>N: 403 Acción no autorizada para su rol
    else Permitido
        R->>V: request.usuario con el rol leído de la base
        V->>B: consultas limitadas al ámbito del usuario
        V-->>N: 200 con la plantilla
    end
```

Puntos clave:

- El rol **siempre** se lee de la base de datos en cada solicitud (`usuario_vigente`); el valor guardado en la sesión no se usa para autorizar.
- Además de la matriz por pantalla, las vistas revisan el registro: un Corredor que pide una calificación de otra corredora recibe `403 Prohibido: No tiene permisos para visualizar este registro` (`obtener_autorizada` en `vistas_mantenedor.py`).
- Las consultas del Corredor se filtran por su corredora (`calificaciones_visibles`, `reportes_visibles`).

## Flujo de ingreso

Archivo: `calificaciones/acceso.py` (vista `ingresar`).

```mermaid
sequenceDiagram
    autonumber
    participant N as Navegador
    participant I as Vista ingresar
    participant B as PostgreSQL
    participant A as Supabase Auth

    N->>I: POST rut o correo y contraseña, con token CSRF
    I->>B: busca el perfil activo por RUT, o por correo si no hay RUT
    alt Perfil no encontrado
        I-->>N: 302 a /acceso/?error=credenciales
    else Cuenta bloqueada manual o temporal
        I-->>N: Cuenta bloqueada, intente más tarde
    else Perfil encontrado
        I->>A: POST /auth/v1/token con el correo del perfil y la contraseña
        alt Contraseña correcta y UID igual a auth_user_id
            I->>B: reinicia intentos_fallidos
            I->>I: session.flush y guarda usuario_id y rol
            I-->>N: 302 a Inicio y cookie nuam_sesion_iniciada
        else Contraseña incorrecta
            I->>B: suma un intento fallido
            alt Quinto intento consecutivo
                I->>B: bloqueado_hasta = ahora + 15 min y evento BLOQUEO
                I-->>N: Cuenta bloqueada, intente más tarde
            else Menos de cinco
                I-->>N: 302 a /acceso/?error=credenciales
            end
        end
    end
```

- El mensaje de error es el mismo («Credenciales inválidas») si el RUT no existe o si la contraseña es incorrecta.
- Si se escriben RUT y correo, manda el RUT (decisión registrada en [decisiones.md](decisiones.md)).
- La contraseña nunca se guarda ni se registra en el log.
- `session.flush()` crea una sesión nueva al ingresar (evita la fijación de sesión).
- La sesión dura 15 minutos y se renueva con cada visita (`SESSION_COOKIE_AGE = 900`, `SESSION_SAVE_EVERY_REQUEST = True`). Si expira, Acceso muestra «Sesión expirada, ingrese nuevamente».

## Flujo de guardar una calificación

Archivos: `calificaciones/vistas_mantenedor.py` (`_guardar`), `calificaciones/models.py` (`guardar_con_factores`), `calificaciones/auditoria.py`, `calificaciones/alertas.py`.

La calificación, sus factores, sus montos, el evento de bitácora y las alertas se guardan **en una sola transacción**. Si el evento de bitácora no se puede registrar, no queda nada guardado (RF-36) y se muestra «Error de Auditoría: No se puede completar la modificación sin registrar en la bitácora».

```mermaid
sequenceDiagram
    autonumber
    participant V as Vista _guardar
    participant C as CalificacionTributaria
    participant Au as auditoria
    participant Al as alertas
    participant B as PostgreSQL
    participant S as SMTP

    V->>B: BEGIN transacción
    V->>C: guardar_con_factores con factores, montos y usuario
    C->>B: SELECT FOR UPDATE de la calificación guardada
    C->>Au: instantanea anterior
    C->>C: validar_factores sobre el conjunto final
    C->>B: INSERT o UPDATE calificacion_tributaria
    C->>B: crea, actualiza o borra factor_calificacion y monto_calificacion
    C->>Au: registrar_o_revertir CREAR o MODIFICAR con valor anterior y nuevo
    Au->>B: INSERT bitacora_auditoria
    V->>Al: evaluar_alertas contra el ejercicio anterior
    Al->>B: crea o actualiza alertas, estado EN_REVISION y evento ALERTA
    alt Todo correcto
        V->>B: COMMIT
        V->>S: correo a los Analistas si hay alertas nuevas
        V-->>V: redirige al listado con aviso
    else Validación, clave duplicada o falla de bitácora
        V->>B: ROLLBACK
        V-->>V: muestra el formulario con el error
    end
```

- La validación de factores se hace sobre el conjunto **final** (lo guardado más los cambios), así una edición parcial no puede dejar la suma de los factores 8 al 16 por sobre 1.
- El correo de alertas se envía después del commit: un fallo del correo nunca deshace el guardado.
- Eliminar sigue la misma regla (`eliminar_auditado`): primero el evento ELIMINAR y luego el borrado, en una transacción. Si la calificación está en un reporte, la clave foránea `PROTECT` impide el borrado y no queda ni el borrado ni el evento.

## Flujo de carga masiva CSV

Archivos: `cargas/views.py`, `cargas/csv_carga.py`, `cargas/importacion.py`, `cargas/almacenamiento.py`.

```mermaid
sequenceDiagram
    autonumber
    participant N as Navegador
    participant P as prevalidar_carga
    participant I as importacion
    participant S as Supabase Storage
    participant B as PostgreSQL

    N->>P: POST archivo CSV
    P->>P: extensión .csv, máximo 1 MiB, UTF-8 con o sin BOM, coma o punto y coma, máximo 100 columnas
    P->>I: analizar_lote con la corredora del usuario
    I->>B: compara por clave de negocio y cuenta altas y actualizaciones
    alt Hay errores
        P-->>N: vista previa con errores por fila y columna y reporte descargable
    else Mismo archivo ya cargado
        P-->>N: Este archivo ya fue cargado
    else Lote válido
        I->>S: guarda el CSV en cargas-csv con ruta corredora, fecha y sha256
        I->>B: ArchivoImportacion PENDIENTE
        P-->>N: vista previa y botón Confirmar carga
    end
    N->>P: POST confirmar con archivo_id
    P->>B: archivo de la corredora del usuario, si no 404
    P->>I: importar_archivo
    I->>S: relee el archivo y verifica el sha256
    I->>B: BEGIN, bloquea el archivo
    loop Cada fila
        I->>B: guardar_con_factores con origen carga masiva y su evento de bitácora
    end
    I->>B: evaluar_alertas, archivo COMPLETADO y evento CARGA_MASIVA
    alt Alguna fila falla
        I->>B: ROLLBACK y archivo FALLIDO con el reporte de errores
    else Todo correcto
        I->>B: COMMIT
    end
    I-->>N: Carga completada con altas y actualizaciones
```

- La corredora del lote es siempre la del usuario autenticado; nunca viene del archivo.
- El lote es todo o nada: si una fila falla, no se importa ninguna.
- Solo Administrador y Analista pueden cargar CSV (decisión en [decisiones.md](decisiones.md)).

## Flujo de respaldos

Archivos: `calificaciones/respaldos.py`, `calificaciones/vistas_respaldos.py`, `calificaciones/management/commands/respaldar.py`, `vercel.json`. La operación diaria se explica en [operacion.md](operacion.md#respaldos).

```mermaid
sequenceDiagram
    autonumber
    participant C as Vercel Cron
    participant E as respaldo_programado
    participant R as respaldos.py
    participant B as PostgreSQL
    participant S as Storage bucket respaldos
    participant M as SMTP

    C->>E: GET /respaldos/programado/ con Bearer CRON_SECRET
    E->>E: compara el secreto en tiempo constante
    E->>R: motivo_omitir_programado
    alt No es medianoche en Santiago o ya hay uno hoy
        E-->>C: 200 estado omitido
    else Corresponde respaldar
        R->>B: Respaldo EN_CURSO
        R->>R: valida RESPALDO_CLAVE
        R->>B: serializa las tablas de negocio a JSON
        R->>R: gzip y AES-256-GCM con nonce aleatorio
        R->>S: sube el archivo .json.gz.enc
        alt Correcto
            R->>B: COMPLETADO con sha256 y tamaño, evento RESPALDO
            E-->>C: 200 COMPLETADO
        else Falla
            R->>B: FALLIDO con el detalle, evento RESPALDO_FALLIDO
            R->>M: alerta crítica a SOPORTE_EMAIL o a los Administradores
            E-->>C: 500 FALLIDO
        end
    end
```

El respaldo manual (botón **Respaldar ahora**) y el reintento usan la misma función `ejecutar_respaldo` con el usuario que lo pidió como autor. La restauración solo usa el último respaldo completado, verifica el sha256 y la etiqueta GCM, y ocurre en una transacción.
