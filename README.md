# Mantenedor de Calificaciones Tributarias NUAM

Aplicación web en Django para administrar las calificaciones tributarias de las corredoras (factores 8 al 37 y montos 1 al 29) y preparar las declaraciones DJ 1949, DJ 1922 y el Certificado 70. Usa PostgreSQL, Auth y Storage de **Supabase** y se despliega en **Vercel**.

Proyecto Integrado, Unidad 3. Documentación técnica detallada en [`docs/`](#documentación).

## Contenido

1. [Módulos del sistema](#módulos-del-sistema)
2. [Requisitos](#requisitos)
3. [Instalación paso a paso](#instalación-paso-a-paso)
4. [Variables de entorno](#variables-de-entorno)
5. [Preparar Supabase](#preparar-supabase)
6. [Ejecutar en local](#ejecutar-en-local)
7. [Pruebas automáticas](#pruebas-automáticas)
8. [Revisión de seguridad antes de desplegar](#revisión-de-seguridad-antes-de-desplegar)
9. [Despliegue en Vercel](#despliegue-en-vercel)
10. [Cuentas de prueba](#cuentas-de-prueba)
11. [Solución de problemas frecuentes](#solución-de-problemas-frecuentes)
12. [Estructura de carpetas](#estructura-de-carpetas)
13. [Documentación](#documentación)

## Módulos del sistema

| Módulo | Ruta | Qué hace | Roles |
| --- | --- | --- | --- |
| Acceso | `/acceso/` | Ingreso con RUT **o** correo y contraseña (validada por Supabase Auth). Bloqueo tras 5 intentos fallidos. | Público |
| Inicio | `/` | Resumen con indicadores por estado y accesos rápidos según el rol. | Todos |
| Calificaciones | `/calificaciones/` | Consulta con filtros y paginación; crear, editar, eliminar y «Crear versión» de un registro de la Bolsa. | Todos consultan; Admin, Analista y Corredor escriben |
| Ingreso y cálculo | `/calculo/` | Montos 1 al 29 y botón «Calcular factores» (fórmula provisional). | Admin, Analista |
| Carga masiva CSV | `/carga/` | Prevalidación del archivo, vista previa, reporte de errores y confirmación en una sola transacción. | Admin, Analista |
| Estado de declaraciones | `/declaraciones/` | Estado de cada declaración derivado de sus calificaciones. | Todos |
| Reportes | `/reportes/` | Genera DJ 1949, DJ 1922 y Certificado 70 en CSV o Excel; historial y descarga. | Admin y Analista generan; Auditor consulta |
| Alertas | `/alertas/` | Variaciones de factores mayores al 50 % respecto del ejercicio anterior; validar o marcar corregida. | Admin, Analista |
| Bitácora | `/bitacora/` | Eventos de auditoría inmutables, con filtros y exportación CSV. | Admin, Auditor |
| Usuarios | `/usuarios/` | Alta (crea la cuenta en Supabase Auth), cambio de rol y corredora, bloqueo, desbloqueo, desactivación, reactivación y restablecer contraseña. | Admin |
| Corredoras | `/corredoras/` | Mantenedor de corredoras. | Admin |
| Respaldos | `/respaldos/` | Respaldo diario cifrado (AES-256-GCM), respaldo manual, reintento y restauración. | Admin |

La matriz completa de permisos está en [`docs/seguridad.md`](docs/seguridad.md#matriz-de-permisos).

## Requisitos

- **Python 3.12 o superior.** El proyecto está probado con Python 3.14 en local; el flujo de GitHub Actions ejecuta las pruebas con Python 3.12.
- **Git.**
- Una **cuenta de Supabase** con un proyecto creado (base de datos PostgreSQL, Auth y Storage).
- Para publicar: una cuenta de **Vercel** conectada al repositorio de GitHub.
- Opcional: un servidor SMTP para los correos de alertas y de respaldos fallidos.

Dependencias de Python (`requirements.txt`, versiones fijas):

| Paquete | Versión | Para qué |
| --- | --- | --- |
| Django | 5.2.19 | Framework web (la clave primaria compuesta de `reporte_calificacion` requiere 5.2 o superior) |
| psycopg[binary] | 3.3.9 | Conexión a PostgreSQL (Supabase) |
| cryptography | 51.0.1 | Cifrado AES-256-GCM de los respaldos |
| openpyxl | 3.1.5 | Reportes en Excel (.xlsx) |
| whitenoise | 6.12.0 | Sirve los archivos estáticos (`/static/`) en producción |

Bootstrap 5.3.9 viene incluido en `portal/static/vendor/bootstrap/` (no se usa CDN).

## Instalación paso a paso

Los comandos usan `py` en Windows (PowerShell) y `python3` en macOS o Linux (bash). Cuando difieren se muestran ambos.

1. **Clonar el repositorio** y entrar a la carpeta:

   ```bash
   git clone <url-del-repositorio> calificaciones_web
   cd calificaciones_web
   ```

2. **Crear y activar el entorno virtual.**

   Windows (PowerShell):

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

   macOS o Linux (bash):

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

   Con el entorno activo, `python` apunta al Python del entorno en ambos sistemas.

3. **Instalar las dependencias:**

   ```bash
   python -m pip install -r requirements.txt
   ```

4. **Crear el archivo `.env`** a partir de la plantilla (el `.env` está en `.gitignore` y nunca se sube):

   Windows (PowerShell):

   ```powershell
   Copy-Item .env.example .env
   ```

   macOS o Linux (bash):

   ```bash
   cp .env.example .env
   ```

5. **Completar el `.env`** con los valores de la sección [Variables de entorno](#variables-de-entorno).

6. **Preparar Supabase** (base de datos, buckets y migraciones): ver [Preparar Supabase](#preparar-supabase).

7. **Crear el primer Administrador** (ver [Cuentas de prueba](#cuentas-de-prueba)) y **ejecutar** el sitio: ver [Ejecutar en local](#ejecutar-en-local).

## Variables de entorno

`settings.py` lee el archivo `.env` de la raíz al iniciar (salvo al ejecutar `manage.py test` o si `DJANGO_SIN_ENV=1`). Una variable que ya existe en el entorno del sistema tiene prioridad sobre el `.env`; así en Vercel mandan las variables configuradas en el panel.

| Variable | Obligatoria | Descripción |
| --- | --- | --- |
| `DJANGO_DEBUG` | No | `1` solo en desarrollo. Sin `1` se activan HTTPS obligatorio, HSTS y cookies seguras. **Nunca** en producción. |
| `DJANGO_SECRET_KEY` | Sí, fuera de desarrollo | Clave secreta de Django (firma de sesiones y CSRF). Con `DJANGO_DEBUG=1` y sin valor se usa una clave local insegura. |
| `DJANGO_ALLOWED_HOSTS` | Sí, fuera de desarrollo | Dominios separados por coma. Por defecto `localhost,127.0.0.1`. En Vercel: el dominio del proyecto, por ejemplo `mi-proyecto.vercel.app`. |
| `POSTGRES_HOST` | Sí | Host del *Session pooler* de Supabase. **Si falta, Django usa SQLite local** (`db.sqlite3`). |
| `POSTGRES_PORT` | No | Por defecto `5432`. |
| `POSTGRES_DB` | No | Por defecto `postgres`. |
| `POSTGRES_USER` | Sí | Usuario del pooler, con el formato `postgres.<id-del-proyecto>`. |
| `POSTGRES_PASSWORD` | Sí | Contraseña de la base de datos. La conexión exige SSL (`sslmode=require`). |
| `SUPABASE_URL` | Sí | `https://<id-del-proyecto>.supabase.co`. |
| `SUPABASE_KEY` | Sí | Clave pública (*anon* o *publishable*). Se usa para validar el correo y la contraseña en Supabase Auth al ingresar. |
| `SUPABASE_SERVICE_KEY` | Sí | Clave de servicio (*service_role* o *secret*). La usan la administración de usuarios (crear cuentas, enviar correo de contraseña) y Supabase Storage (CSV, reportes y respaldos). **Es secreta: solo en el servidor.** |
| `RESPALDO_CLAVE` | Sí, para respaldos | Clave AES-256 de 32 bytes en base64 *urlsafe*. Sin ella cada respaldo queda «Falló» y no se sube nada. Ver cómo generarla abajo. |
| `CRON_SECRET` | Sí, en Vercel | Secreto que Vercel Cron envía como `Authorization: Bearer <CRON_SECRET>` al endpoint del respaldo programado. Sin él el endpoint responde 403. |
| `SOPORTE_EMAIL` | No | Correos (separados por coma) que reciben la alerta crítica de un respaldo fallido. Si falta, se avisa a los Administradores activos. |
| `EMAIL_HOST` | No | Servidor SMTP. Sin él: en desarrollo los correos se muestran en la consola; fuera de desarrollo no se envían (solo queda el registro en el log). |
| `EMAIL_PORT` | No | Por defecto `587`. |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | No | Credenciales SMTP. |
| `EMAIL_USE_TLS` | No | `1` (por defecto) usa STARTTLS. |
| `DEFAULT_FROM_EMAIL` | No | Remitente. Por defecto `no-responder@nuam.local`. |
| `ALERTA_UMBRAL_DESVIACION` | No | Umbral de alerta de variación de factores como fracción. Por defecto `0.50` (50 %). |
| `SUPABASE_BUCKET_CARGAS` | No | Bucket de los CSV. Por defecto `cargas-csv`. |
| `SUPABASE_BUCKET_REPORTES` | No | Bucket de los reportes. Por defecto `reportes`. |
| `SUPABASE_BUCKET_RESPALDOS` | No | Bucket de los respaldos. Por defecto `respaldos`. |

**Generar `DJANGO_SECRET_KEY`:**

```powershell
py -c "import secrets; print(secrets.token_urlsafe(50))"
```

**Generar `RESPALDO_CLAVE`** (el mismo comando que documenta `calificaciones/respaldos.py`):

```powershell
py -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
```

En bash reemplace `py` por `python3`. Guarde `RESPALDO_CLAVE` también fuera del sistema (por ejemplo en el gestor de contraseñas del equipo): **sin ella no se puede restaurar ningún respaldo**.

## Preparar Supabase

1. En [supabase.com](https://supabase.com) cree un proyecto y anote su contraseña de base de datos.
2. **Conexión a la base:** en el proyecto, botón **Connect** → pestaña de cadenas de conexión → **Session pooler**. Copie host, puerto, base y usuario a `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB` y `POSTGRES_USER`, y la contraseña a `POSTGRES_PASSWORD`. Se usa el *Session pooler* porque funciona por IPv4 (Vercel y la mayoría de las redes domésticas) y mantiene la sesión que Django necesita.
3. **Claves de API:** en **Project Settings → API Keys** copie la clave pública a `SUPABASE_KEY` y la clave de servicio a `SUPABASE_SERVICE_KEY`. La URL del proyecto va en `SUPABASE_URL`.
4. **Buckets privados:** en **Storage → New bucket** cree tres buckets **privados** (sin marcar *Public bucket*):

   | Bucket | Contenido |
   | --- | --- |
   | `cargas-csv` | Archivos CSV aprobados en la carga masiva |
   | `reportes` | Reportes tributarios generados (CSV y .xlsx) |
   | `respaldos` | Respaldos cifrados (`.json.gz.enc`) |

   Si limita los tipos MIME permitidos del bucket `reportes`, incluya `text/csv` y `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` (la migración 0009 agrega el de Excel si la lista ya existe).
5. **Aplicar las migraciones** (con el `.env` completo y el entorno virtual activo):

   ```bash
   python manage.py migrate
   ```

   Crea las tablas, los triggers que hacen inmutable la bitácora (0003), activa Row Level Security en todas las tablas (0006), quita los privilegios de los roles `anon` y `authenticated` y crea la clave foránea `usuario.auth_user_id → auth.users` (0008, 0009). Detalle en [`docs/modelo-datos.md`](docs/modelo-datos.md#migraciones).
6. **Verificar:** `python manage.py showmigrations calificaciones` debe mostrar todas las migraciones con `[X]`. Si la 0008 o la 0009 imprimen un «Aviso» sobre `REFERENCES` o `storage.buckets`, el usuario de la conexión no tiene ese privilegio; cree la clave foránea o ajuste el bucket desde el panel de Supabase.

## Ejecutar en local

1. Active el entorno virtual (paso 2 de la instalación).
2. Inicie el servidor:

   ```bash
   python manage.py runserver
   ```

3. Abra <http://127.0.0.1:8000/acceso/> e ingrese con el RUT o el correo y la contraseña de una cuenta existente. Sin sesión, cualquier otra página redirige a Acceso.
4. Para detener el servidor: `Ctrl+C`.

Con `DJANGO_DEBUG=1` y sin `SUPABASE_URL` ni clave, los archivos (CSV, reportes, respaldos) se guardan en la carpeta local `almacenamiento_local/` (ignorada por git). El ingreso, en cambio, **siempre** necesita Supabase Auth.

## Pruebas automáticas

Las pruebas usan una base SQLite temporal y **nunca leen el `.env`**, así no tocan Supabase. Los servicios externos (Supabase Auth, Storage y correo) están simulados.

Windows (PowerShell):

```powershell
$env:DJANGO_SIN_ENV = "1"; $env:DJANGO_DEBUG = "1"; py manage.py test
```

bash:

```bash
DJANGO_SIN_ENV=1 DJANGO_DEBUG=1 python manage.py test
```

`DJANGO_DEBUG=1` hace falta para que las pruebas usen la clave local de desarrollo. Para una sola app: `py manage.py test calificaciones` (o `cargas`, `portal`).

En GitHub, el flujo [`.github/workflows/pruebas.yml`](.github/workflows/pruebas.yml) ejecuta las mismas pruebas con Python 3.12 en cada Pull Request y en cada push a `main`, y revisa que no falten migraciones (`python manage.py makemigrations --check --dry-run`).

**Resultado actual (2026-12-05):** 415 pruebas, todas correctas (`OK`), con las dependencias de `requirements.txt` instaladas. Si faltan `cryptography`, `openpyxl` o `whitenoise`, las pruebas que los necesitan se omiten (sin los tres: `OK (skipped=27)`); con `pip install -r requirements.txt` se ejecutan todas.

| Archivo | Pruebas | Qué cubre |
| --- | --: | --- |
| `calificaciones/tests.py` | 25 | Redirección sin sesión, ingreso, permisos por rol, cierre de sesión, menú por rol y páginas de error |
| `calificaciones/tests_reglas.py` | 29 | Reglas del modelo: RUT, factores 0 a 1, suma de factores 8 al 16 ≤ 1, clave de negocio (PU-01 a PU-03) |
| `calificaciones/tests_calculo.py` | 19 | Montos 1 al 29 y cálculo de factores |
| `calificaciones/tests_mantenedor.py` | 30 | Mantenedor: listado, alta, edición, eliminación, aislamiento por corredora, registros Bolsa |
| `calificaciones/tests_bitacora.py` | 16 | Bitácora en la misma transacción, reversión si falla, inmutabilidad |
| `calificaciones/tests_bitacora_consulta.py` | 11 | Filtros y exportación de la bitácora |
| `calificaciones/tests_bloqueo.py` | 6 | Bloqueo por intentos fallidos y bloqueo manual |
| `calificaciones/tests_admin.py` | 24 | Usuarios y corredoras |
| `calificaciones/tests_alertas.py` | 27 | Alertas de variación y su resolución |
| `calificaciones/tests_reportes.py` | 33 | Declaraciones y reportes CSV/Excel |
| `calificaciones/tests_respaldos.py` | 36 | Respaldos cifrados, cron, restauración |
| `calificaciones/tests_indices.py` | 12 | Índices de la migración 0010 y las consultas que los usan; claves foráneas sin índice propio, CHECK de sha256 y formato y alerta abierta única (0011) |
| `calificaciones/tests_seguridad.py` | 10 | Contraseñas, inyección en filtros, `check --deploy`, cabeceras |
| `calificaciones/tests_auditoria2.py` | 19 | Estados de calificación, bitácora legible, etiquetas de respaldo, grilla de factores, migración 0009 y separador de miles |
| `calificaciones/tests_tercera_pasada.py` | 21 | «Crear versión» de registros Bolsa, paginación de la grilla, bitácora legible, reportes y próximo respaldo |
| `cargas/tests.py` | 14 | Prevalidación de CSV |
| `cargas/tests_importacion.py` | 28 | Importación real del lote |
| `portal/tests.py` | 41 | Pantalla de acceso, pantallas y navegación, modo oscuro, Bootstrap local y resumen de Inicio |
| `portal/tests_estaticos.py` | 6 | Estáticos con WhiteNoise y `DEBUG=False`: configuración, orden del middleware y respuesta 200 sin sesión |
| `portal/tests_presentacion.py` | 8 | Formato es-CL y planilla del Corredor |

## Revisión de seguridad antes de desplegar

Ejecute la revisión de despliegue de Django con la configuración de producción (sin `DJANGO_DEBUG`):

Windows (PowerShell):

```powershell
$env:DJANGO_SIN_ENV = "1"; $env:DJANGO_SECRET_KEY = (py -c "import secrets; print(secrets.token_urlsafe(50))"); py manage.py check --deploy
```

bash:

```bash
DJANGO_SIN_ENV=1 DJANGO_SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(50))')" python manage.py check --deploy
```

Resultado esperado: `System check identified no issues (1 silenced).` La advertencia silenciada es `security.W021` (precarga HSTS), que no aplica a un subdominio de `vercel.app`. La prueba `test_check_deploy_sin_advertencias` comprueba lo mismo en cada ejecución de las pruebas. Cierre PowerShell o borre las variables (`Remove-Item Env:DJANGO_SIN_ENV, Env:DJANGO_SECRET_KEY`) antes de volver a ejecutar el servidor local.

## Despliegue en Vercel

1. En Vercel, **Add New → Project** e importe el repositorio de GitHub. El repositorio no trae configuración de compilación propia: Vercel detecta el proyecto Django (`manage.py` y `calificaciones_web/wsgi.py`). `vercel.json` solo define los crons.
2. En **Settings → Environment Variables** (entorno *Production*) cargue:
   - `DJANGO_SECRET_KEY` (una nueva, distinta de la local), `DJANGO_ALLOWED_HOSTS` (el dominio de Vercel). **No** defina `DJANGO_DEBUG`.
   - `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`.
   - `SUPABASE_URL`, `SUPABASE_KEY`, `SUPABASE_SERVICE_KEY`.
   - `RESPALDO_CLAVE`, `CRON_SECRET` y, si corresponde, `SOPORTE_EMAIL`, `EMAIL_*`, `ALERTA_UMBRAL_DESVIACION`.
3. **Archivos estáticos:** con `DEBUG` apagado Django no sirve `/static/`; lo hace **WhiteNoise** (`whitenoise` en `requirements.txt`, `WhiteNoiseMiddleware` justo después de `SecurityMiddleware`). Como `WHITENOISE_USE_FINDERS = True`, WhiteNoise sirve los archivos directo desde las carpetas `static/` de las apps, así que **no hace falta ejecutar `collectstatic`** en Vercel. `STATIC_ROOT` apunta a `staticfiles/`, que solo se usa si se ejecuta `python manage.py collectstatic --noinput` (opcional); esa carpeta está en `.gitignore` y no se sube. Fuera de desarrollo el sitio no arranca si falta `whitenoise`. Se verificó localmente con `DEBUG=False` (pruebas de `portal/tests_estaticos.py`: CSS propio y de Bootstrap responden 200 sin sesión); no se ha comprobado todavía en un despliegue real de Vercel.
4. **Migraciones:** Vercel no ejecuta `migrate`. Aplíquelas desde su computador con el `.env` apuntando a la misma base antes de publicar una versión con migraciones nuevas.
5. **Crons:** `vercel.json` programa dos llamadas diarias a `/respaldos/programado/`, a las 03:00 y 04:00 UTC. Vercel envía `Authorization: Bearer <CRON_SECRET>` cuando la variable `CRON_SECRET` existe. Solo una de las dos llamadas genera el respaldo (la que cae en la medianoche de Santiago); la otra responde `omitido`. Detalle en [`docs/operacion.md`](docs/operacion.md#respaldos).
6. Publique (**Deploy**) y verifique: abra `https://<dominio>/acceso/`, ingrese y revise en **Runtime Logs** que no haya errores. Comprobación manual del cron:

   ```bash
   curl -i -H "Authorization: Bearer <CRON_SECRET>" https://<dominio>/respaldos/programado/
   ```

   Fuera de la medianoche responde `{"estado": "omitido", ...}`; sin la cabecera responde 401.

## Cuentas de prueba

La aplicación **no guarda contraseñas**: las valida Supabase Auth. Por eso no hay usuarios ni contraseñas incluidos en el repositorio.

**Primer Administrador** (una sola vez, porque la pantalla Usuarios requiere un Administrador):

1. En Supabase, **Authentication → Users → Add user**, con correo y contraseña y la opción de confirmar el correo automáticamente. Copie el **UID** del usuario creado.
2. Con el `.env` apuntando a Supabase, abra la consola de Django y cree la corredora y el perfil:

   ```bash
   python manage.py shell
   ```

   ```python
   from calificaciones.models import Corredora, Usuario
   c = Corredora.objects.create(rut="<RUT de la corredora>", razon_social="<Razón social>", mercado="<Mercado>")
   Usuario.objects.create(auth_user_id="<UID copiado>", rut="<RUT del administrador>", nombre="<Nombre>",
                          email="<correo usado en Supabase>", rol="ADMIN", corredora=c)
   ```

   Use RUT válidos (con dígito verificador): `create()` no ejecuta las validaciones del formulario.

**Resto de las cuentas:** ingrese como Administrador y use **Usuarios → Nuevo usuario**. La aplicación crea la cuenta en Supabase Auth (requiere `SUPABASE_SERVICE_KEY`) y envía al correo un enlace para que la persona defina su contraseña. Sugerencia de cuentas para probar cada rol (con correos reales del equipo):

| Rol | Ejemplo de nombre | Qué permite probar |
| --- | --- | --- |
| Administrador | Administración NUAM | Todo, incluidos usuarios, corredoras y respaldos |
| Analista | Analista tributario | Cálculo, carga CSV, alertas y reportes |
| Corredor | Corredor de la corredora A | Solo las calificaciones de su corredora; sin CSV ni escritura de factores |
| Auditor | Auditor externo | Solo lectura, bitácora y reportes (sin generarlos) |

Las contraseñas de prueba se comparten por un canal privado del equipo, nunca en el repositorio ni en el informe.

## Solución de problemas frecuentes

| Síntoma | Causa y solución |
| --- | --- |
| Los estilos se ven antiguos o desordenados después de un cambio | El navegador usa CSS en caché. Recargue con **Ctrl+F5** (Windows/Linux) o **Cmd+Shift+R** (macOS). Las plantillas agregan `?v=<fecha>` a los estáticos propios con la etiqueta `{% estatico %}`. |
| `Error: That port is already in use.` al ejecutar `runserver` | Otro proceso usa el puerto 8000. Use otro puerto: `python manage.py runserver 8001`, o cierre el proceso. En Windows: `netstat -ano \| findstr :8000` y `taskkill /PID <pid> /F`. En bash: `lsof -i :8000` y `kill <pid>`. |
| «Cuenta bloqueada, intente más tarde» | Hubo 5 intentos fallidos seguidos: la cuenta queda bloqueada 15 minutos. Espere o pida a un Administrador **Desbloquear** en Usuarios (también reinicia el contador). Si el Administrador la bloqueó manualmente, solo él la desbloquea. |
| «Credenciales inválidas» con datos correctos | Revise `SUPABASE_URL` y `SUPABASE_KEY`, que el perfil esté activo y que el correo del perfil sea el mismo de la cuenta en Supabase Auth (el UID debe coincidir con `auth_user_id`). Si escribe RUT y correo a la vez, manda el RUT. |
| «La administración de cuentas no está configurada…» al crear un usuario | Falta `SUPABASE_SERVICE_KEY` (o `SUPABASE_URL`). La clave pública no puede crear cuentas. |
| «El almacenamiento de archivos no está configurado» o «No se pudo guardar el archivo…» | Fuera de desarrollo falta `SUPABASE_URL` o la clave; o el bucket no existe o no acepta ese tipo MIME. Revise los tres buckets y use `SUPABASE_SERVICE_KEY`: los buckets son privados y la clave pública no tiene permiso para escribir en ellos. |
| Respaldo en estado «Falló» con «Falta la variable de entorno RESPALDO_CLAVE…» | Configure `RESPALDO_CLAVE` y use **Reintentar**. |
| El cron responde 401 o 403 | 401: llegó sin cabecera `Authorization`. 403: falta `CRON_SECRET` en el servidor o el secreto no coincide. |
| `django.db.utils.OperationalError` al iniciar | Datos de conexión incorrectos. Use el host del *Session pooler* y el usuario `postgres.<id-del-proyecto>`. |
| Las pruebas intentan conectarse a Supabase | No debería ocurrir: las pruebas no leen el `.env`. Revise que no haya `POSTGRES_HOST` definido como variable del sistema. |

## Estructura de carpetas

```text
calificaciones_web/
├── calificaciones_web/      Configuración de Django (settings.py, urls.py, wsgi.py)
├── calificaciones/          Núcleo: modelos, permisos, acceso, bitácora, alertas,
│   │                        reportes, respaldos, administración y sus vistas
│   ├── migrations/          Migraciones 0001 a 0011 (ver docs/modelo-datos.md)
│   ├── management/commands/ Comando `respaldar`
│   └── tests*.py            Pruebas de la app
├── cargas/                  Carga masiva CSV: prevalidación, importación y Storage
├── portal/                  Plantillas, estilos, JS (modo oscuro), pantallas de
│   │                        Inicio, Acceso, Declaraciones, Cálculo y Alertas
│   ├── templates/           Plantillas HTML (incluye 403, 404 y 500)
│   └── static/              CSS, JS y Bootstrap 5.3.9 local
├── docs/                    Documentación técnica
├── .github/                 Plantilla de Pull Request y flujo de pruebas (GitHub Actions)
├── .claude/agents/          Definiciones de los agentes de IA (ver docs/equipo-y-flujo.md)
├── .env.example             Plantilla de variables de entorno
├── requirements.txt         Dependencias con versión fija
├── vercel.json              Crons de Vercel
├── CONTRIBUTING.md          Guía breve para contribuir
└── manage.py
```

## Documentación

| Documento | Contenido |
| --- | --- |
| [docs/arquitectura.md](docs/arquitectura.md) | Capas, componentes y flujos (ingreso, guardado con bitácora, carga CSV, respaldos) |
| [docs/modelo-datos.md](docs/modelo-datos.md) | Diagrama entidad-relación, diccionario de datos, normalización, índices y migraciones |
| [docs/seguridad.md](docs/seguridad.md) | OWASP Top 10, RLS, autenticación, matriz de permisos, cifrado y pruebas de seguridad |
| [docs/operacion.md](docs/operacion.md) | Respaldos, alertas, reportes, usuarios y rotación de claves |
| [docs/decisiones.md](docs/decisiones.md) | Registro de decisiones del proyecto |
| [docs/equipo-y-flujo.md](docs/equipo-y-flujo.md) | Flujo de trabajo con Git y forma de trabajo con agentes de IA |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Guía breve para contribuir: ramas, commits, pruebas, Pull Request y secretos |
| [docs/integracion-supabase.md](docs/integracion-supabase.md) | Resumen de la integración con Supabase |
