# Seguridad

Controles de seguridad implementados en el Mantenedor de Calificaciones Tributarias NUAM, con el archivo donde se encuentra cada uno. Todo lo descrito está en el código actual y la mayoría tiene pruebas automáticas.

## OWASP Top 10 (2021)

| Riesgo | Control implementado | Referencia |
| --- | --- | --- |
| **A01 Pérdida de control de acceso** | Middleware `RequiereSesion` en cada solicitud: sin sesión redirige a Acceso; matriz `PERMISOS` por pantalla (una pantalla que no figura queda bloqueada para todos); el rol se relee de la base en cada solicitud; aislamiento por corredora en consultas y por registro (403); RLS y privilegios revocados en Supabase. | `calificaciones/permisos.py`, `vistas_mantenedor.py` (`calificaciones_visibles`, `obtener_autorizada`), `reportes.py` (`puede_ver_reporte`), migraciones 0006 y 0008 |
| **A02 Fallas criptográficas** | HTTPS obligatorio y HSTS de 1 año fuera de desarrollo; cookies `Secure`, `HttpOnly` y `SameSite=Lax`; contraseñas solo en Supabase Auth; respaldos cifrados con AES-256-GCM; conexión a PostgreSQL con `sslmode=require`. | `calificaciones_web/settings.py`, `calificaciones/respaldos.py` |
| **A03 Inyección** | Solo ORM de Django (consultas parametrizadas); filtros con formularios y opciones cerradas; escape automático de plantillas; neutralización de fórmulas en CSV y Excel exportados; SQL de migraciones sin interpolar datos del usuario. | `calificaciones/exportacion.py`, `reportes.py`, `vistas_bitacora.py`, `tests_seguridad.py` |
| **A04 Diseño inseguro** | Bitácora en la misma transacción que el cambio (si falla, se revierte todo); validación en el servidor de factores, RUT y CSV; carga CSV en dos pasos (prevalidar y confirmar) con todo o nada; la corredora del Corredor nunca viene del formulario. | `models.py` (`guardar_con_factores`), `auditoria.py`, `cargas/importacion.py` |
| **A05 Configuración de seguridad incorrecta** | `check --deploy` sin advertencias (prueba automática); `DEBUG` apagado por defecto; `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`; páginas 403, 404 y 500 propias sin trazas; RLS en todas las tablas. | `settings.py`, `portal/templates/403.html`, `404.html`, `500.html`, `tests_seguridad.py` |
| **A06 Componentes vulnerables y desactualizados** | Dependencias con versión fija en `requirements.txt`; Bootstrap 5.3.9 servido localmente (sin CDN de terceros en tiempo de ejecución). Recomendado: revisar con `pip-audit` antes de cada entrega. | `requirements.txt`, `portal/static/vendor/bootstrap/README.md` |
| **A07 Fallas de identificación y autenticación** | Supabase Auth valida la contraseña; bloqueo de 15 minutos tras 5 intentos fallidos consecutivos; bloqueo manual del Administrador; mensaje genérico «Credenciales inválidas»; sesión nueva al ingresar; sesión de 15 minutos de inactividad guardada en la base (se puede invalidar); cierre de sesión por POST. | `calificaciones/acceso.py`, `permisos.py` (`salir`), `settings.py` |
| **A08 Fallas de integridad de datos y software** | Bitácora inmutable (triggers); sha256 de cada CSV, reporte y respaldo, verificado antes de importar o restaurar; etiqueta GCM del respaldo; mismo archivo CSV no se carga dos veces. | migración 0003, `cargas/importacion.py`, `respaldos.py` |
| **A09 Fallas de registro y monitoreo** | Bitácora de auditoría de cambios, accesos denegados, bloqueos, administración, reportes y respaldos; log de aplicación sin datos sensibles; alerta por correo de respaldos fallidos. | `auditoria.py`, `settings.py` (`LOGGING`), `respaldos.py` (`notificar_fallo`) |
| **A10 Falsificación de solicitudes del lado del servidor (SSRF)** | Las únicas llamadas salientes van a `SUPABASE_URL` (variable de entorno) y al SMTP configurado; ninguna URL de destino proviene del usuario. Las rutas de Storage se arman en el servidor (corredora, fecha, hash). | `acceso.py`, `supabase_auth.py`, `cargas/almacenamiento.py` |

## Base de datos en Supabase

### Row Level Security (migración 0006)

En Supabase, una tabla del esquema `public` sin RLS se puede leer y escribir con la clave pública a través de la API REST, sin pasar por Django. La migración 0006 ejecuta `ALTER TABLE ... ENABLE ROW LEVEL SECURITY` en las 11 tablas de la aplicación y en `django_session`, `django_content_type` y `django_migrations`. **No se crean políticas**: sin políticas, RLS bloquea todo acceso por la API. Django se conecta como dueño de las tablas, por eso no se ve afectado. Al revertir la migración, RLS no se desactiva.

### Privilegios revocados (migración 0008)

Para los roles `anon` y `authenticated` (los de la API pública de Supabase) se revocan todos los privilegios sobre tablas, secuencias y funciones del esquema `public`, también los privilegios por defecto de los objetos que se creen después. Es una segunda barrera además de RLS. La migración también:

- Crea `fk_usuario_auth`: `usuario.auth_user_id` → `auth.users(id)` ON DELETE RESTRICT (0009 la corrige si existía con otra acción). Así no se puede borrar en Supabase una cuenta que tiene perfil.
- Fija `search_path` vacío en la función de trigger de la bitácora y le quita `EXECUTE` a `PUBLIC`, `anon` y `authenticated`.
- Elimina un trigger duplicado creado a mano fuera de las migraciones.

### Bitácora inmutable (migración 0003)

| Motor | Mecanismo |
| --- | --- |
| PostgreSQL | Función `bitacora_auditoria_inmutable()` que lanza una excepción; trigger `BEFORE UPDATE OR DELETE ... FOR EACH ROW` y trigger `BEFORE TRUNCATE ... FOR EACH STATEMENT` (TRUNCATE no dispara triggers de fila). |
| SQLite (pruebas) | Triggers `BEFORE UPDATE` y `BEFORE DELETE` con `RAISE(ABORT, ...)`. La migración 0007 los vuelve a crear porque SQLite reconstruye la tabla al alterarla. |

Ni siquiera la aplicación puede modificar o borrar eventos. La restauración de respaldos no toca la bitácora. Prueba: `calificaciones/tests_bitacora.py`.

## Autenticación

| Aspecto | Implementación | Archivo |
| --- | --- | --- |
| Proveedor | Supabase Auth (`POST /auth/v1/token?grant_type=password`). La aplicación no tiene `django.contrib.auth` ni campos de contraseña. | `calificaciones/acceso.py` |
| Identificador | RUT (con o sin puntos) **o** correo. Si se escriben ambos, manda el RUT. La contraseña siempre se valida con el correo del perfil encontrado y el UID devuelto debe coincidir con `auth_user_id`. | `acceso.py` (`perfil_para_ingreso`) |
| Mensaje genérico | RUT inexistente, RUT inválido o contraseña incorrecta dan el mismo «Credenciales inválidas». | `acceso.py`, `portal/views.py` |
| Bloqueo automático | 5 intentos fallidos consecutivos → bloqueo de 15 minutos (`bloqueado_hasta`), evento `BLOQUEO` con origen Seguridad. Mensaje «Cuenta bloqueada, intente más tarde». Una cuenta bloqueada no entra aunque la contraseña sea correcta. | `acceso.py` (`MAX_INTENTOS`, `DURACION_BLOQUEO`) |
| Bloqueo manual | El Administrador bloquea, desbloquea o desactiva. Si el usuario tenía sesión abierta, se cierra en su siguiente solicitud. | `vistas_admin.py`, `permisos.py` (`RequiereSesion`) |
| Sesión | En la base de datos; 15 minutos que se renuevan con cada visita; `session.flush()` al ingresar y al salir; cierre de sesión solo por POST con CSRF. Al expirar se muestra «Sesión expirada, ingrese nuevamente». | `settings.py`, `acceso.py`, `permisos.py` |
| Rol | Sale del perfil guardado; no hay selector de rol al ingresar. | `acceso.py` |
| Altas | El Administrador crea la cuenta en Supabase Auth sin contraseña; la persona recibe un correo para definirla. Si el perfil local no se guarda, la cuenta de Auth se borra (compensación). | `vistas_admin.py`, `supabase_auth.py` |

## Autorización

### Matriz de permisos

Generada desde `PERMISOS` en `calificaciones/permisos.py`. Páginas públicas (`PUBLICAS`): `acceso`, `ingresar`, `salir` y `respaldo_programado` (este exige `Authorization: Bearer <CRON_SECRET>`).

| Pantalla (nombre de URL) | Ruta | Administrador | Analista | Corredor | Auditor |
| --- | --- | :-: | :-: | :-: | :-: |
| `inicio` | `/` | Sí | Sí | Sí | Sí |
| `calificaciones` | `/calificaciones/` | Sí | Sí | Sí | Sí |
| `calificacion_nueva` | `/calificaciones/nueva/` | Sí | Sí | Sí | — |
| `calificacion_editar` | `/calificaciones/<pk>/editar/` | Sí | Sí | Sí | — |
| `calificacion_eliminar` | `/calificaciones/<pk>/eliminar/` | Sí | Sí | Sí | — |
| `calificacion_version` | `/calificaciones/<pk>/version/` | Sí | Sí | Sí | — |
| `declaraciones` | `/declaraciones/` | Sí | Sí | Sí | Sí |
| `calculo` | `/calculo/` | Sí | Sí | — | — |
| `carga` | `/carga/` | Sí | Sí | — | — |
| `carga_confirmar` | `/carga/confirmar/` | Sí | Sí | — | — |
| `alertas` | `/alertas/` | Sí | Sí | — | — |
| `alerta_resolver` | `/alertas/<pk>/resolver/` | Sí | Sí | — | — |
| `reportes` | `/reportes/` | Sí | Sí | — | Sí |
| `reporte_generar` | `/reportes/generar/` | Sí | Sí | — | — |
| `reporte_descargar` | `/reportes/<pk>/descargar/` | Sí | Sí | Sí (solo su corredora) | Sí |
| `bitacora` | `/bitacora/` | Sí | — | — | Sí |
| `bitacora_exportar` | `/bitacora/exportar/` | Sí | — | — | Sí |
| `usuarios` | `/usuarios/` | Sí | — | — | — |
| `usuario_nuevo` | `/usuarios/nuevo/` | Sí | — | — | — |
| `usuario_editar` | `/usuarios/<pk>/editar/` | Sí | — | — | — |
| `usuario_accion` | `/usuarios/<pk>/accion/<accion>/` | Sí | — | — | — |
| `corredoras` | `/corredoras/` | Sí | — | — | — |
| `corredora_nueva` | `/corredoras/nueva/` | Sí | — | — | — |
| `corredora_editar` | `/corredoras/<pk>/editar/` | Sí | — | — | — |
| `corredora_eliminar` | `/corredoras/<pk>/eliminar/` | Sí | — | — | — |
| `respaldos` | `/respaldos/` | Sí | — | — | — |
| `respaldo_crear` | `/respaldos/crear/` | Sí | — | — | — |
| `respaldo_reintentar` | `/respaldos/<pk>/reintentar/` | Sí | — | — | — |
| `respaldo_restaurar` | `/respaldos/restaurar/` | Sí | — | — | — |

Reglas adicionales dentro de las vistas:

- **Factores:** el Corredor puede crear y editar calificaciones de su corredora, pero no escribe factores ni usa «Calcular factores»; si envía `accion=calcular` recibe 403.
- **Registros de la Bolsa:** nadie los edita ni los elimina. «Editar» redirige a «Crear versión», que genera una versión de origen CORREDOR; eliminar uno responde 403.
- **Menú:** solo muestra las pantallas permitidas para el rol (`paginas_permitidas`).

### Aislamiento por corredora

- El Corredor solo ve las calificaciones, declaraciones y reportes de su corredora (`calificaciones_visibles`, `reportes_visibles`). Administrador, Analista y Auditor ven todas.
- Si hay una versión CORREDOR y una BOLSA de la misma clave, solo se muestra la CORREDOR.
- Pedir por URL una calificación o un reporte de otra corredora responde 403 y queda registrado en la bitácora (`ACCESO_DENEGADO`).
- En la carga CSV la corredora del lote es la del usuario; confirmar un archivo de otra corredora responde 404.

### Respuestas 403

Los textos son los del proyecto 1 (`permisos.py`) y la plantilla `portal/templates/403.html` los muestra:

| Situación | Mensaje |
| --- | --- |
| El rol no puede usar la pantalla o la acción | `403 Prohibido: Acción no autorizada para su rol` |
| El registro pertenece a otra corredora | `403 Prohibido: No tiene permisos para visualizar este registro` |

Cada 403 se registra en el log (`usuario_id`, rol, página, ruta, IP) y en la bitácora como `ACCESO_DENEGADO` con origen Seguridad.

## Archivos CSV y exportaciones

**Entrada (carga masiva):** extensión `.csv`; máximo 1 MiB; UTF-8 con o sin BOM; separador coma o punto y coma; máximo 100 columnas; lector `csv` estricto; cada celda se valida (RUT con dígito verificador, decimales, enteros, factores entre 0 y 1 con hasta 8 decimales, suma de factores 8 al 16 ≤ 1). Se guarda en un bucket privado y se verifica su sha256 antes de importar. Archivos: `cargas/csv_carga.py`, `cargas/importacion.py`.

**Salida (inyección de fórmulas):** una hoja de cálculo interpreta como fórmula una celda que empieza con `=`, `+`, `-`, `@`, tabulador o retorno de carro. `calificaciones/exportacion.py` antepone un apóstrofo a esas celdas de texto:

- Exportación de la bitácora (`vistas_bitacora.py`): todas las columnas de texto pasan por `neutralizar_celda`.
- Reportes CSV (`reportes.py`, `contenido_csv`): `celda_csv` deja los números tal cual y neutraliza el texto.
- Reportes Excel (`contenido_xlsx`): enteros y factores se guardan como números; el texto y los encabezados se neutralizan.

Las descargas usan `Content-Disposition: attachment` y verifican el permiso antes de leer el archivo de Storage.

## Cifrado de respaldos

Archivo: `calificaciones/respaldos.py`.

| Elemento | Detalle |
| --- | --- |
| Algoritmo | AES-256-GCM (`cryptography`, clase `AESGCM`) |
| Clave | 32 bytes, variable `RESPALDO_CLAVE` en base64 *urlsafe*. Nunca se guarda en la base ni en el log. |
| Nonce | 12 bytes aleatorios por respaldo (`os.urandom`), al inicio del archivo |
| Datos asociados | `nuam-respaldo-v1` (autenticados por GCM) |
| Formato | `nonce + texto cifrado + etiqueta GCM`, del JSON comprimido con gzip |
| Integridad | sha256 del archivo cifrado registrado en `respaldo.sha256`; al restaurar se verifica el sha256 y luego la etiqueta GCM |
| Sin clave | El respaldo queda FALLIDO con el motivo y **no se sube nada en claro** |
| Almacenamiento | Bucket privado `respaldos` de Supabase Storage |

## Cabeceras y cookies

| Cabecera o ajuste | Valor | Cuándo |
| --- | --- | --- |
| `X-Frame-Options` | `DENY` | Siempre |
| `X-Content-Type-Options` | `nosniff` | Siempre |
| `Referrer-Policy` | `same-origin` | Siempre |
| `Strict-Transport-Security` | `max-age=31536000; includeSubDomains` | Sin `DJANGO_DEBUG=1` |
| Redirección a HTTPS | `SECURE_SSL_REDIRECT`, con `SECURE_PROXY_SSL_HEADER` para el proxy de Vercel | Sin `DJANGO_DEBUG=1` |
| Cookies de sesión y CSRF | `HttpOnly`, `SameSite=Lax`, `Secure` fuera de desarrollo | Siempre / producción |
| Cookie `nuam_sesion_iniciada` | Solo el valor `1`, `HttpOnly`; sirve para mostrar «Sesión expirada» | Al ingresar |

Archivo: `calificaciones_web/settings.py`. Prueba: `test_cabeceras_de_seguridad`.

### Archivos estáticos

El orden del middleware es `SecurityMiddleware` → `WhiteNoiseMiddleware` → `SessionMiddleware` → `CommonMiddleware` → `CsrfViewMiddleware` → `XFrameOptionsMiddleware` → `RequiereSesion`.

- Los estáticos (`/static/`: CSS, JS y Bootstrap) son **públicos** a propósito: la pantalla de Acceso los necesita antes de ingresar y no contienen datos. WhiteNoise los responde antes de `RequiereSesion`, así que nunca piden sesión. Un archivo inexistente responde 404 sin revelar nada más.
- Las pantallas no cambian: siguen pasando por `RequiereSesion`.
- `SecurityMiddleware` va **antes** que WhiteNoise. Fuera de desarrollo, una solicitud HTTP a un estático se redirige a HTTPS (301), y la respuesta lleva `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin` y `Cross-Origin-Opener-Policy: same-origin`. `X-Frame-Options` no se agrega a los estáticos (lo pone un middleware posterior), lo que no tiene efecto porque un CSS o JS no se muestra en un marco.
- Las respuestas de estáticos no crean ni leen cookies de sesión.

Pruebas: `portal/tests_estaticos.py` (orden del middleware, 200 sin sesión con `nosniff`, 404, pantallas que siguen exigiendo sesión y redirección a HTTPS).

## Registro (log) sin datos sensibles

- Todo sale por consola; en Vercel queda en **Runtime Logs**.
- Regla del proyecto: los mensajes usan identificadores (`usuario_id`, `archivo_id`, `respaldo_id`), nunca contraseñas, correos, RUT ni valores tributarios.
- Los errores de base de datos se registran solo con la cadena de **tipos** de excepción (`auditoria.tipo_error`, por ejemplo `ErrorAuditoria<-IntegrityError`), porque el mensaje de PostgreSQL puede traer los valores de la fila.
- Los errores de correo SMTP se registran sin traza, porque pueden incluir direcciones.
- Se registran errores 500 (`django.request`) y fallos de seguridad de Django (`django.security`: CSRF, host no permitido).

## Pruebas de seguridad

`calificaciones/tests_seguridad.py`:

| Prueba | Qué verifica |
| --- | --- |
| `test_el_modelo_usuario_no_tiene_campo_de_contrasena` | El modelo no tiene campos de contraseña y no está `django.contrib.auth` |
| `test_hasher_por_defecto_es_pbkdf2` | El hasher por defecto de Django es PBKDF2 |
| `test_el_ingreso_delega_en_supabase_y_no_guarda_la_contrasena` | La contraseña no queda en la sesión, el usuario ni la bitácora |
| `test_filtros_de_calificaciones`, `test_filtro_de_bitacora`, `test_filtro_de_usuarios` | Inyección SQL (`' OR '1'='1`) y HTML (`<script>`) en filtros: no fallan, no devuelven datos de más y escapan la salida |
| `test_dato_guardado_con_html_se_muestra_escapado` | Un dato guardado con HTML se muestra escapado |
| `test_check_deploy_sin_advertencias` | `manage.py check --deploy` sin advertencias con la configuración de producción |
| `test_cabeceras_de_seguridad` | `X-Frame-Options`, `X-Content-Type-Options` y `Referrer-Policy` |
| `test_cron_detras_del_proxy_https_no_se_redirige` | El cron detrás del proxy HTTPS de Vercel no entra en un ciclo de redirecciones |

Otras pruebas relacionadas con seguridad:

| Archivo | Tema |
| --- | --- |
| `calificaciones/tests.py` | Redirección sin sesión, permisos por rol, cierre de sesión |
| `calificaciones/tests_bloqueo.py` | Bloqueo por intentos fallidos y bloqueo manual |
| `calificaciones/tests_bitacora.py` | Bitácora en la misma transacción e inmutabilidad |
| `calificaciones/tests_mantenedor.py` | Aislamiento por corredora, Auditor de solo lectura, accesos denegados en la bitácora |
| `calificaciones/tests_respaldos.py` | Cifrado, clave faltante o inválida, `CRON_SECRET`, integridad al restaurar |
| `calificaciones/tests_bitacora_consulta.py`, `tests_reportes.py` | Neutralización de fórmulas en las exportaciones |
| `portal/tests_estaticos.py` | Estáticos públicos sin sesión, cabeceras de seguridad y redirección a HTTPS con `DEBUG=False` |
