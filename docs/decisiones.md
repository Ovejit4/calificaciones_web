# Registro de decisiones

Decisiones de diseño tomadas durante la construcción del sistema. Cada una indica el contexto, la opción elegida, dónde está implementada y el documento de origen. Los códigos RF, HU y D corresponden al SRS del proyecto y al proyecto número 1.

Documentos de origen citados:

- **Proyecto 1:** documento «proyecto número 1» del equipo (historias de usuario HU y textos de mensajes).
- **Informe:** informe de la Evaluación 2 (diseño, prototipo y secciones 5 y 6).
- **SRS:** especificación de requisitos del proyecto (RF, RNF, RN y decisiones abiertas D-01 a D-17).
- **Líder:** decisión de Benjamín Subiabre como líder del equipo, tomada en la revisión del 2026-12-05.
- **Revisión:** hallazgo de la revisión de calidad (Robin) con el código indicado, corregido por el equipo de desarrollo.

La numeración de las historias de usuario **no es la misma** en los dos documentos. En el Informe (sección 2.2, Product Backlog), HU-08 es la autenticación (ingreso con RUT y cierre por inactividad) y HU-09 el respaldo diario. En el Proyecto 1, HU-08 es la alerta de desviaciones atípicas (necesidad N8). Por eso cada cita indica de qué documento es la HU.

| N.º | Fecha | Decisión | Origen |
| --- | --- | --- | --- |
| DEC-01 | 2026-12-05 | Ingreso con RUT o correo; si se escriben ambos, manda el RUT | Informe, HU-08; Líder |
| DEC-02 | 2026-12-05 | Los mensajes al usuario usan los textos del proyecto 1 | Líder, Proyecto 1 |
| DEC-03 | 2026-12-05 | Umbral de alerta de variación: 50 % | Proyecto 1, HU-08 (N8), criterio 1; resuelve D-10 |
| DEC-04 | 2026-12-05 | Solo Administrador y Analista escriben factores | Líder |
| DEC-05 | 2026-12-05 | El Corredor no importa CSV | Informe 6.2 |
| DEC-06 | 2026-12-05 | El rol sale del perfil; no hay selector de rol al ingresar | Líder (propuesta del orquestador) |
| DEC-07 | 2026-12-05 | Sin sesión, toda pantalla interna redirige a Acceso | SRS RF-07 |
| DEC-08 | 2026-12-05 | Estados de calificación Pendiente, «En revisión» y Declarado | Informe, revisión M1 |
| DEC-09 | 2026-12-05 | Botón «Calcular factores» en el formulario de la calificación | SRS RF-22 |
| DEC-10 | 2026-12-05 | El Auditor no genera reportes | SRS RF-44 a RF-46 |
| DEC-11 | 2026-12-05 | Modo oscuro | Líder (propuesta del orquestador) |
| DEC-12 | 2026-12-05 | Los registros de la Bolsa no se editan ni se eliminan: «Crear versión» | SRS RF-12, Informe 5.2 y prototipo |
| DEC-13 | 2026-12-05 | Bootstrap 5.3.9 servido localmente | Líder |
| DEC-14 | 2026-12-05 | Dos crons diarios para el respaldo de medianoche | Informe, HU-09; límites del plan Hobby de Vercel |
| DEC-15 | 2026-12-05 | WhiteNoise obligatorio fuera de desarrollo; sin manifiesto ni `collectstatic` | Revisión E1 |
| DEC-16 | 2026-12-05 | No indexar aparte una clave foránea que ya es prefijo de un UNIQUE o de la PK | Revisión I2 |

| DEC-17 | 2026-12-13 | Cada Corredor modifica solo su versión privada; la base compartida no cambia | Evaluación 3, HU-04 |
| DEC-18 | 2026-12-13 | El Analista y el Auditor no ven las versiones privadas (pendiente de confirmar con el docente) | Líder; pendiente |
| DEC-19 | 2026-12-13 | Mercado e Instrumento son desplegables dependientes que salen de un catálogo inicial de demostración (Santiago, Lima, Colombia) y el par se valida en el servidor | Evaluación 3 |

## DEC-01 Ingreso con RUT o correo

- **Contexto:** la historia HU-08 pide ingresar con RUT, pero Supabase Auth identifica a las personas por correo. El SRS dejaba abierta la decisión D-01 con el correo como opción por defecto.
- **Opción elegida:** la pantalla de Acceso tiene los campos RUT y correo; basta uno. Con el RUT se busca el perfil y su correo se usa para validar la contraseña en Supabase Auth. Si se escriben los dos, **manda el RUT**: así un correo que el navegador autocompletó de otra cuenta no impide ingresar.
- **Implementación:** `calificaciones/acceso.py` (`perfil_para_ingreso`, `perfil_por_rut`, `perfil_por_correo`).
- **Origen:** Informe, HU-08; decisión del Líder.

## DEC-02 Textos del proyecto 1

- **Contexto:** el prototipo y el SRS describían los mensajes de forma general.
- **Opción elegida:** los mensajes de error usan literalmente los textos del proyecto 1. Los que el código marca con el comentario «Texto del proyecto 1» son: «403 Prohibido: Acción no autorizada para su rol», «403 Prohibido: No tiene permisos para visualizar este registro», «Formato de dato inválido en la fila X, columna Y», «La suma de los factores tributarios del 8 al 16 no puede exceder el 100% (1.00)», «Debe completar todos los campos obligatorios del formulario» y «No existen registros tributarios consolidados para el período seleccionado».
- **Implementación:** `permisos.py`, `validadores.py`, `forms.py`, `cargas/csv_carga.py`, `reportes.py`.
- **Origen:** Proyecto 1; decisión del Líder.

## DEC-03 Umbral de alerta del 50 %

- **Contexto:** la decisión D-10 del SRS (umbral de variación de factores) estaba abierta y el código usaba un valor provisional.
- **Opción elegida:** se alerta cuando la desviación respecto del ejercicio anterior es **mayor al 50 %**. El valor se puede ajustar con `ALERTA_UMBRAL_DESVIACION` sin cambiar código.
- **Implementación:** `calificaciones_web/settings.py`, `calificaciones/alertas.py`.
- **Origen:** Proyecto 1, HU-08 (N8, «Carencia de detección proactiva de errores»), criterio de aceptación 1: «un factor que supera los umbrales normales (ej. desviación > 50% vs año anterior)». No es la HU-08 del Informe, que trata la autenticación. Resuelve D-10 del SRS, que dejaba el umbral sin valor.

## DEC-04 Solo Administrador y Analista escriben factores

- **Contexto:** la decisión D-07 del SRS se había asumido permitiendo al Corredor ingresar factores.
- **Opción elegida:** el Corredor crea y edita calificaciones de su corredora, pero ve los factores de solo lectura y no puede usar «Calcular factores» (403 si lo intenta). En «Crear versión», el servidor copia los factores del registro de la Bolsa e ignora lo que envíe el Corredor.
- **Implementación:** `calificaciones/vistas_mantenedor.py` (`_formulario`, `calificacion_version`), `calificaciones/forms.py`.
- **Origen:** decisión del Líder.

## DEC-05 El Corredor no importa CSV

- **Contexto:** la carga masiva modifica muchas calificaciones a la vez.
- **Opción elegida:** solo Administrador y Analista entran a **Carga masiva CSV**. El Corredor ingresa sus calificaciones en el mantenedor.
- **Implementación:** `PERMISOS["carga"]` y `PERMISOS["carga_confirmar"]` en `calificaciones/permisos.py`.
- **Origen:** Informe, sección 6.2.

## DEC-06 Rol desde el perfil, sin selector

- **Contexto:** el prototipo mostraba un selector de rol en la pantalla de acceso.
- **Opción elegida:** no hay selector. El rol sale del perfil guardado en la tabla `usuario` y se vuelve a leer en cada solicitud; así nadie puede elegir un rol que no tiene.
- **Implementación:** `calificaciones/acceso.py` (`ingresar`), `calificaciones/permisos.py` (`RequiereSesion`).
- **Origen:** propuesta del orquestador aprobada por el Líder.

## DEC-07 Sin sesión se redirige a Acceso

- **Contexto:** el requisito RF-07 exige impedir el acceso sin autenticación.
- **Opción elegida:** cualquier pantalla interna sin sesión válida responde con una redirección a `/acceso/` (no un 403). Si la sesión expiró se muestra «Sesión expirada, ingrese nuevamente».
- **Implementación:** `calificaciones/permisos.py` (`RequiereSesion`, `COOKIE_SESION_INICIADA`), `portal/views.py` (`acceso`).
- **Origen:** SRS, RF-07.

## DEC-08 Estado «En revisión»

- **Contexto:** la revisión de calidad (hallazgo M1) detectó que el estado de la calificación era texto libre.
- **Opción elegida:** tres estados fijos: `PENDIENTE` (Pendiente), `EN_REVISION` (En revisión) y `DECLARADO` (Declarado), con CHECK en la base. Una calificación con alertas pasa sola a **En revisión**; volver a otro estado lo decide el Analista. Las declaraciones derivan su estado de sus calificaciones (Pendiente, En revisión, Declarada).
- **Implementación:** `ESTADOS_CALIFICACION` en `calificaciones/models.py`, migración 0009, `calificaciones/alertas.py`, `portal/views.py` (`estado_declaracion`).
- **Origen:** Informe (estados del prototipo); revisión M1.

## DEC-09 «Calcular factores»

- **Contexto:** RF-21 y RF-22 piden calcular los factores a partir de los 29 montos.
- **Opción elegida:** el formulario de la calificación tiene el botón **Calcular factores**, que rellena los factores desde los montos sin guardar; al guardar se vuelven a validar. La pantalla **Ingreso y cálculo** (`/calculo/`) lista las calificaciones para abrir ese formulario. La fórmula es provisional (D-04) y está aislada en `calcular_factores()`.
- **Implementación:** `calificaciones/calculo.py`, `calificaciones/forms.py`, `portal/templates/portal/calificacion_formulario.html`, `portal/operacion.py`.
- **Origen:** SRS, RF-21 y RF-22.

## DEC-10 El Auditor no genera reportes

- **Contexto:** el Auditor es un rol de solo lectura.
- **Opción elegida:** el Auditor ve la pantalla Reportes y descarga, pero no genera; generan Administrador y Analista.
- **Implementación:** `PERMISOS["reportes"]`, `PERMISOS["reporte_generar"]` y `PERMISOS["reporte_descargar"]` en `calificaciones/permisos.py`.
- **Origen:** SRS, RF-44 a RF-46.

## DEC-11 Modo oscuro

- **Contexto:** accesibilidad y comodidad de lectura en jornadas largas.
- **Opción elegida:** botón de modo oscuro con el mecanismo nativo de Bootstrap 5.3 (`data-bs-theme`); la preferencia se guarda en el navegador (`localStorage`, clave `nuam-tema`).
- **Implementación:** `portal/static/portal/tema.js`, `portal/static/portal/tema.css`, `portal/templates/portal/_boton_tema.html`.
- **Origen:** propuesta del orquestador aprobada por el Líder.

## DEC-12 Registros de la Bolsa: «Crear versión»

- **Contexto:** RF-12 indica que, si existen versión de la corredora y de la Bolsa, prevalece la de la corredora. El informe (5.2) pide conservar los datos de la Bolsa.
- **Opción elegida:** nadie edita ni elimina un registro de origen BOLSA. «Editar» redirige a **Crear versión**, que abre el alta con los datos del registro de la Bolsa y origen CORREDOR; eliminar un registro de la Bolsa responde 403. En los listados solo se muestra la versión CORREDOR cuando existen ambas. La bitácora registra `version_de_bolsa_id`.
- **Implementación:** `calificaciones/vistas_mantenedor.py` (`calificacion_editar`, `calificacion_version`, `calificacion_eliminar`, `calificaciones_visibles`).
- **Origen:** SRS, RF-12; Informe 5.2; pantalla del prototipo.

## DEC-13 Bootstrap 5.3.9 local

- **Contexto:** cargar estilos y scripts desde un CDN agrega un tercero en tiempo de ejecución.
- **Opción elegida:** Bootstrap 5.3.9 (licencia MIT) se guarda en el repositorio y se sirve como archivo estático propio.
- **Implementación:** `portal/static/vendor/bootstrap/` (ver su `README.md` con el origen de los archivos).
- **Origen:** decisión del Líder. Beneficio de seguridad: sin terceros en tiempo de ejecución (ver OWASP A06 en [seguridad.md](seguridad.md)).

## DEC-14 Dos crons diarios

- **Contexto:** HU-09 pide una copia a la medianoche. Chile cambia entre UTC−3 y UTC−4 y el plan Hobby de Vercel solo admite crons diarios (no por hora).
- **Opción elegida:** dos crons, `0 3 * * *` y `0 4 * * *` UTC. La aplicación genera el respaldo solo si es la hora 00 en `America/Santiago` (o la 01 el día en que la 00 no existe) y aún no hay uno programado completado ese día; la otra llamada responde «omitido».
- **Implementación:** `vercel.json`, `calificaciones/respaldos.py` (`motivo_omitir_programado`).
- **Origen:** Informe, HU-09; límites del plan Hobby de Vercel.

## DEC-15 WhiteNoise obligatorio fuera de desarrollo

- **Contexto:** con `DEBUG` apagado Django no sirve `/static/`, y en Vercel no hay otro servidor de estáticos. Sin una solución, el sitio publicado quedaba sin CSS ni Bootstrap.
- **Opción elegida:** `whitenoise` en `requirements.txt` y `WhiteNoiseMiddleware` justo después de `SecurityMiddleware`, con `WHITENOISE_USE_FINDERS = True`, para servir desde las carpetas `static/` de las apps sin ejecutar `collectstatic`. Se mantiene el almacenamiento por defecto, sin manifiesto: uno con manifiesto exigiría `collectstatic` en cada despliegue y sin él `{% static %}` falla. Si `whitenoise` no está instalado:
  - **fuera de desarrollo**, el sitio no arranca (`ImproperlyConfigured`), para que el error se vea al desplegar y no como páginas sin estilos;
  - **en desarrollo** (`DJANGO_DEBUG=1`), solo muestra un aviso y quita el middleware, para no romper `runserver` ni las pruebas en un equipo que aún no reinstaló las dependencias.
- **Implementación:** `calificaciones_web/settings.py` (`MIDDLEWARE`, `STATIC_ROOT`, `WHITENOISE_USE_FINDERS`, verificación con `find_spec("whitenoise")`), `requirements.txt`, `.gitignore` (`staticfiles/`). Pruebas: `portal/tests_estaticos.py`. Operación: [operacion.md](operacion.md#despliegue-y-archivos-estáticos).
- **Origen:** revisión de calidad, hallazgo E1.

## DEC-16 Índices de claves foráneas cubiertos por un prefijo

- **Contexto:** Django crea un índice por cada clave foránea. Cuando un índice UNIQUE o la clave primaria ya empieza por esa columna, PostgreSQL puede usarlo para buscar por la FK, y el índice aparte solo duplica escrituras y espacio.
- **Opción elegida:** `db_index=False` en las claves foráneas que son la primera columna de un UNIQUE **total** o de la clave primaria:
  - `calificacion_tributaria.corredora_id`, cubierta por `uq_calificacion_negocio`;
  - `factor_calificacion.calificacion_id`, cubierta por `uq_factor_numero`;
  - `monto_calificacion.calificacion_id`, cubierta por `uq_monto_numero`;
  - `reporte_calificacion.reporte_id`, cubierta por la PK compuesta.

  Los UNIQUE **parciales** no cuentan: `uq_alerta_abierta` solo indexa las alertas con estado ABIERTA, así que no sirve para buscar todas las alertas de una calificación, y `alerta.calificacion_id` conserva su índice. Aparte, por el hallazgo I1, se quitó de la 0010 el índice compuesto `ix_reporte_corredora_fecha` porque ninguna consulta real lo usaba; se mantiene el índice de la clave foránea `reporte_tributario.corredora_id`, que usan la comprobación PROTECT al eliminar una corredora (`corredora_eliminar`) y el `select_related("corredora")` del historial de reportes (el Corredor no entra a la pantalla Reportes, así que no hay un historial filtrado por su corredora).
- **Implementación:** `calificaciones/models.py` (comentarios «Sin índice propio… (I2)»), migraciones 0010 y 0011. Pruebas: `calificaciones/tests_indices.py`. Detalle: [modelo-datos.md](modelo-datos.md#índices).
- **Origen:** revisión de calidad, hallazgo I2.

## DEC-17 a DEC-19 Aislamiento por operador y selectores

- **Contexto:** la evaluación 3 pidió que la modificación de un operador no afecte a otro, ni dentro de la misma corredora.
- **Decisión:** cada registro tiene `propietario`; el Corredor guarda solo su versión privada y la base compartida no cambia (DEC-17). El Analista y el Auditor ven solo lo compartido; es una decisión **pendiente** de confirmar con el docente (DEC-18). Mercado e Instrumento son desplegables dependientes para todos los roles, alimentados y validados desde una sola fuente (`calificaciones/catalogo_instrumentos.py`): Santiago (FALABELLA, COPEC, SQM-B, ENTEL, EMBONOR-B), Lima (FERREYC1, ALICORC1, INRETC1) y Colombia (ECOPETROL). Un par histórico fuera del catálogo se conserva al editar o crear una versión; si cambia el mercado o el instrumento, la combinación se valida. El alcance definitivo queda pendiente de NUAM (DEC-19).
- **Implementación:** migración 0012, `calificaciones/vistas_mantenedor.py`, `calificaciones/forms.py`. Detalle y pruebas AI-01 a AI-23: [aislamiento-y-correcciones.md](aislamiento-y-correcciones.md).

## Decisiones que siguen abiertas

| Código | Tema | Estado en el código |
| --- | --- | --- |
| D-04 | Fórmula de cálculo de factores desde los montos | Provisional en `calculo.py` (`calcular_factores`), pendiente de confirmación de NUAM |
| D-05 | Ámbito de Analista y Auditor | Ven todas las corredoras mientras siga abierta (`calificaciones_visibles`) |
| D-16 | Formato oficial del SII para DJ 1949, DJ 1922 y Certificado 70 | Columnas provisionales iguales para los tres tipos (`reportes.py`) |
