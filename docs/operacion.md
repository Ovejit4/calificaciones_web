# Operación

Tareas de operación diaria y de mantenimiento del Mantenedor de Calificaciones Tributarias NUAM: respaldos, alertas, reportes, administración de usuarios, despliegue de archivos estáticos y rotación de claves.

## Respaldos

Archivos: `calificaciones/respaldos.py`, `calificaciones/vistas_respaldos.py`, `calificaciones/management/commands/respaldar.py`, `vercel.json`. Pantalla: **Respaldos** (solo Administrador).

### Qué contiene un respaldo

- Respaldo **lógico** (no `pg_dump`, que no existe en Vercel): las tablas `corredora`, `usuario`, `archivo_importacion`, `calificacion_tributaria`, `monto_calificacion`, `factor_calificacion`, `reporte_tributario`, `reporte_calificacion`, `alerta` y `bitacora_auditoria`, serializadas a JSON y comprimidas con gzip.
- Cifrado con AES-256-GCM usando `RESPALDO_CLAVE` y guardado en el bucket privado `respaldos` con la ruta `AAAA/MM/respaldo_AAAAMMDD_HHMMSS_<id>.json.gz.enc`.
- **No** incluye las cuentas de Supabase Auth ni los archivos de Storage (CSV y reportes).

### Programación diaria

`vercel.json` define dos crons diarios que llaman a `GET /respaldos/programado/`:

| Cron (UTC) | Hora en Santiago en horario de verano (UTC−3) | Hora en Santiago en horario de invierno (UTC−4) |
| --- | --- | --- |
| `0 3 * * *` (03:00) | **00:00** → genera el respaldo | 23:00 del día anterior → omitido |
| `0 4 * * *` (04:00) | 01:00 → omitido | **00:00** → genera el respaldo |

Se usan dos crons porque el plan Hobby de Vercel solo admite crons diarios y Chile cambia de horario.

**Regla de la medianoche de Santiago** (`motivo_omitir_programado`): el respaldo PROGRAMADO se genera solo si

1. la hora local de `America/Santiago` es 00, o es 01 el día del cambio de horario en que la hora 00 no existe (el reloj salta de 23:59 a 01:00), **y**
2. todavía no hay un respaldo PROGRAMADO COMPLETADO ese día local.

Si no se cumple, el endpoint responde `200 {"estado": "omitido", "motivo": "..."}`.

**Autorización del cron:** el endpoint es público para el middleware, pero la vista exige `Authorization: Bearer <CRON_SECRET>` (comparación en tiempo constante). Sin cabecera responde 401; sin `CRON_SECRET` en el servidor o con un secreto distinto, 403. Vercel envía la cabecera automáticamente cuando la variable `CRON_SECRET` existe en el proyecto.

### Respaldo manual y desde la consola

- **Pantalla:** botón **Respaldar ahora** (tipo MANUAL, con el Administrador como autor).
- **Consola:** aplica la misma regla de la medianoche; `--forzar` lo genera siempre (tipo PROGRAMADO). Se ejecuta contra la base configurada en el `.env`.

  ```bash
  python manage.py respaldar
  python manage.py respaldar --forzar
  ```

  Sin `--forzar`, fuera de hora imprime `Respaldo omitido: <motivo>. Use --forzar para generarlo igual.`

### Si un respaldo falla

1. Queda en estado **Falló** con el detalle del error y un evento `RESPALDO_FALLIDO` en la bitácora (autor «Sistema» si fue el programado).
2. Se envía una alerta crítica por correo («[CRÍTICO] Falló el respaldo NUAM del …») a `SOPORTE_EMAIL` o, si no está definida, a los Administradores activos. Si el correo se envió, el estado se muestra como **Falló · soporte notificado**.
3. Corrija la causa y use **Reintentar** en la fila del respaldo fallido.

**Sin `RESPALDO_CLAVE`** (o con una clave que no sea de 32 bytes en base64 *urlsafe*, o sin el paquete `cryptography`): la clave se valida **antes** de serializar, el respaldo queda FALLIDO con el motivo («Falta la variable de entorno RESPALDO_CLAVE …: no se generó ni se subió el respaldo.») y no se sube nada sin cifrar.

### Restaurar

1. En **Respaldos**, botón **Restaurar último respaldo**.
2. Escriba `RESTAURAR` para confirmar.
3. Resultado: «Se restauró el último respaldo completado.» o un mensaje de error; en caso de error **no cambia nada**.

Reglas (`restaurar_ultimo`):

- Solo se restaura el **último** respaldo COMPLETADO, y solo si su sha256 y la etiqueta GCM coinciden. Necesita la misma `RESPALDO_CLAVE` con que se cifró.
- Todo ocurre en una transacción.
- Calificaciones, factores, montos, cargas, reportes y alertas se **reemplazan** por los del respaldo: se pierde lo creado después.
- Corredoras y usuarios se **actualizan**: los del respaldo vuelven a su estado respaldado y los creados después se conservan. La fila del Administrador que restaura no se modifica.
- La bitácora se respalda pero **nunca** se restaura ni se borra (es inmutable). La restauración deja un evento `RESTAURAR_RESPALDO`.

## Alertas de variación de factores

Archivos: `calificaciones/alertas.py`, `portal/operacion.py`. Pantalla: **Alertas** (Administrador y Analista).

- **Cuándo se evalúan:** después de guardar una calificación (ingreso manual o carga CSV), dentro de la misma transacción.
- **Contra qué:** la calificación de la misma corredora, mercado, instrumento, secuencia y origen del ejercicio anterior. Si no existe, no hay alertas.
- **Regla:** desviación = |actual − anterior| / anterior. Hay alerta si la desviación es **mayor** que el umbral. Si el anterior es 0, hay alerta cuando el actual no es 0. Un factor ausente cuenta como 0.
- **Umbral:** `ALERTA_UMBRAL_DESVIACION`, por defecto `0.50` (50 %). Para cambiarlo, defina la variable (por ejemplo `0.30`) y reinicie o vuelva a desplegar.
- **Efecto:** se crea una alerta ABIERTA por factor (si ya existía una abierta para ese factor, se actualiza), la calificación pasa a **En revisión** y queda un evento `ALERTA` en la bitácora.
- **Correo:** después del commit se avisa a los Analistas activos de la corredora o, si no hay, a todos los Analistas activos. Requiere `EMAIL_HOST` (en desarrollo, sin `EMAIL_HOST`, el correo se imprime en la consola). Un fallo del correo nunca deshace el guardado; el aviso de la pantalla lo informa.
- **Resolver:** el Analista o el Administrador marca la alerta **Validada** o **Corregida** con un comentario obligatorio (evento `VALIDAR_ALERTA`). El estado de la calificación **no** cambia solo: se decide editando la calificación.

## Reportes tributarios

Archivos: `calificaciones/reportes.py`, `calificaciones/vistas_reportes.py`. Pantalla: **Reportes** (Administrador y Analista generan; el Auditor consulta y descarga).

1. Elija el tipo (DJ 1949, DJ 1922 o Certificado 70), el período (ejercicio), el formato (**CSV** o **Excel (formato SII)**) y, opcionalmente, un RUT de inversionista.
2. Son elegibles las calificaciones visibles para el usuario de ese ejercicio cuyo estado **no** es Pendiente. Si no hay, se muestra «No existen registros tributarios consolidados para el período seleccionado» y no se genera archivo.
3. Se genera **un reporte por corredora**. Cada uno se valida, se guarda en el bucket privado `reportes`, se registra con sus calificaciones (`reporte_calificacion`) y deja un evento `GENERAR_REPORTE`, todo en una transacción. Si falla, queda un reporte FALLIDO con el detalle.
4. El historial muestra los reportes con su botón **Descargar**.

Excel «formato SII»: encabezados en negrita, anchos de columna ajustados, panel superior fijo, ejercicio y secuencia como enteros y factores como números con 8 decimales. Las columnas son las mismas para los tres tipos (RUT corredora, RUT inversionista, Ejercicio, Instrumento, Secuencia, Factor 8 a Factor 37): el formato oficial del SII está pendiente de confirmar (D-16) y se cambia en una sola función por tipo.

Una calificación incluida en un reporte no se puede eliminar (clave foránea PROTECT).

## Administración de usuarios

Archivos: `calificaciones/vistas_admin.py`, `calificaciones/supabase_auth.py`. Pantalla: **Usuarios** (solo Administrador). Requiere `SUPABASE_SERVICE_KEY`.

| Acción | Qué hace | Evento en la bitácora |
| --- | --- | --- |
| **Nuevo usuario** | Crea la cuenta en Supabase Auth (correo confirmado, sin contraseña), guarda el perfil (RUT, nombre, correo, rol, corredora) y envía el correo para definir la contraseña. Si el perfil no se guarda, borra la cuenta de Auth. | `ALTA_USUARIO` |
| **Cambiar rol o corredora** | Cambia el rol y la corredora. | `CAMBIO_ROL`, `CAMBIO_CORREDORA` |
| **Bloquear** | Bloqueo manual hasta que se desbloquee; la sesión abierta se cierra en la siguiente solicitud. | `BLOQUEO` |
| **Desbloquear** | Quita el bloqueo manual y el temporal y reinicia los intentos fallidos. | `DESBLOQUEO` |
| **Desactivar** | Deja la cuenta inactiva (no puede ingresar). | `DESACTIVACION` |
| **Reactivar** | Vuelve a dejar activa una cuenta desactivada y reinicia los intentos fallidos. | `REACTIVACION` |
| **Restablecer clave** | Envía el correo de Supabase para restablecer la contraseña. | `RESTABLECER_CLAVE` |

- Un Administrador no puede bloquearse ni desactivarse a sí mismo.
- RUT y correo son únicos: un duplicado muestra «Ya existe un usuario con este RUT o correo. No se guardó nada.»
- Si se crea el usuario pero falla el correo, el aviso indica usar «Restablecer clave» para reenviarlo.
- **Corredoras:** alta, edición y eliminación con eventos `ALTA_CORREDORA`, `MODIFICAR_CORREDORA` y `ELIMINAR_CORREDORA`. Una corredora con usuarios, calificaciones, cargas o reportes no se puede eliminar.
- El primer Administrador se crea a mano (ver [README](../README.md#cuentas-de-prueba)).

## Despliegue y archivos estáticos

Archivos: `calificaciones_web/settings.py`, `requirements.txt`, `.gitignore`. Pruebas: `portal/tests_estaticos.py`.

Con `DEBUG` apagado (producción) Django no sirve `/static/`. Los sirve **WhiteNoise** (`whitenoise` 6.12.0 en `requirements.txt`) desde su middleware, ubicado justo después de `SecurityMiddleware`.

- **Sin `collectstatic` en Vercel.** `WHITENOISE_USE_FINDERS = True` hace que WhiteNoise busque los archivos directo en las carpetas `static/` de las apps (`portal/static/`, con Bootstrap 5.3.9 en `portal/static/vendor/bootstrap/`). Basta con desplegar el código.
- **`collectstatic` es opcional.** `STATIC_ROOT` apunta a `staticfiles/`. Si se ejecuta `python manage.py collectstatic --noinput`, los archivos se copian ahí y WhiteNoise también los sirve. La carpeta está en `.gitignore` y no se sube. Mientras no exista, `settings.py` silencia el aviso de WhiteNoise «No directory at: …staticfiles», que en este caso no indica un problema.
- **Sin manifiesto (almacenamiento por defecto).** No se usa `CompressedManifestStaticFilesStorage` porque un almacenamiento con manifiesto exige ejecutar `collectstatic` en cada despliegue: sin el manifiesto, `{% static %}` falla al mostrar cualquier página. Para que el navegador tome la versión nueva de los archivos propios después de un cambio, las plantillas usan la etiqueta `{% estatico %}` (`portal/templatetags/estaticos.py`), que agrega `?v=<fecha de modificación>`. WhiteNoise sirve los archivos con `Cache-Control: max-age=60, public`.
- **Si falta `whitenoise`:** fuera de desarrollo el sitio **no arranca** (`ImproperlyConfigured: Falta whitenoise…`), para no quedar publicado sin estilos. En desarrollo (`DJANGO_DEBUG=1`) solo muestra un aviso, quita el middleware y `runserver` sirve `/static/` como siempre. Ver [DEC-15](decisiones.md#dec-15-whitenoise-obligatorio-fuera-de-desarrollo).

**Comprobación:** se verificó localmente con `DEBUG=False` (pruebas de `portal/tests_estaticos.py`). Los CSS propios y de Bootstrap responden 200 sin sesión. Un estático inexistente responde 404 sin pedir sesión, las pantallas siguen exigiendo sesión y una solicitud sin HTTPS se redirige (301) antes de servir el archivo. En un despliegue real de Vercel aún no se ha comprobado: después de publicar, abra `https://<dominio>/static/portal/base.css` y revise que responda 200.

## Rotación de claves

Después de cambiar una variable en Vercel hay que volver a desplegar (**Deployments → Redeploy**) para que tome efecto. Actualice también el `.env` local de quien lo necesite.

| Clave | Dónde se cambia | Efecto y precauciones |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | Generar una nueva (ver README) y reemplazar en Vercel | Se cierran todas las sesiones abiertas: los usuarios deben ingresar de nuevo. |
| `POSTGRES_PASSWORD` | Supabase: **Project Settings → Database → Reset database password** | Actualizar Vercel y los `.env` de inmediato; mientras tanto el sitio no se conecta. |
| `SUPABASE_KEY` / `SUPABASE_SERVICE_KEY` | Supabase: **Project Settings → API Keys** | Si se expuso la clave de servicio, rótela de inmediato: da acceso total a Auth y Storage. |
| `CRON_SECRET` | Generar un valor aleatorio largo y reemplazar en Vercel | Sin efecto para los usuarios. |
| `EMAIL_HOST_PASSWORD` | Proveedor de correo | Mientras no coincida, los correos fallan (se registra en el log; no afecta los guardados). |
| `RESPALDO_CLAVE` | Generar una nueva (ver README) | **Cuidado:** la aplicación usa una sola clave. Los respaldos anteriores solo se pueden restaurar con la clave antigua. Procedimiento: 1) guarde la clave antigua fuera del sistema junto con la fecha; 2) cambie la variable y vuelva a desplegar; 3) cree de inmediato un respaldo con **Respaldar ahora**, para que el último respaldo completado ya use la clave nueva. |

Nunca suba claves al repositorio ni las pegue en el informe, en issues ni en chats.
