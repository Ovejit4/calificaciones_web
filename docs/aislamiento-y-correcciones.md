# Correcciones de la evaluación 3: aislamiento de calificaciones

Documento listo para incorporar al informe. Fecha de ejecución: 2026-12-13. Entorno de pruebas: SQLite local con
datos sintéticos (`DJANGO_SIN_ENV=1`); no se tocó ningún dato real ni la base de Supabase.

## 1. Diagnóstico

| Observación del docente | Estado antes | Clasificación |
|---|---|---|
| Un operador no debe ver ni heredar las modificaciones privadas de otro de su misma corredora | La "versión CORREDOR" era de **toda la corredora**: lo que guardaba A1 lo veía y editaba A2 | **Defecto reproducido** |
| Dos corredoras no deben ver datos privados entre sí | Ya cumplido (filtro por `corredora_id`, 403 con registro en bitácora) | Ya cumplida |
| La base no debe cambiar al personalizar | Ya cumplido: los registros de la Bolsa no se editan, se crea una versión | Ya cumplida |
| Instrumento y mercado como texto libre | Campos de texto sin validar contra valores conocidos | Cambio necesario |
| Tipos de declaración jurada estandarizados | Catálogo ya fijo en `TIPOS_REPORTE` (DJ 1949, DJ 1922, Certificado 70) | Ya cumplida; catálogo específico del SII **pendiente de confirmar** |
| Backend valida JWT y obtiene el rol de fuente confiable | El backend **no recibe ni usa JWT del cliente**: valida usuario y contraseña contra Supabase Auth en el servidor y guarda una sesión de Django. El rol se relee de la tabla `usuario` en cada petición; el rol de la sesión y cualquier dato del cuerpo se ignoran | Ya cumplida (probado, AI-17 y AI-18) |
| Dependencias | `pip-audit`: Django 5.2.19 con 7 vulnerabilidades conocidas | Cambio necesario |

Evidencia del estado previo: `git show 1625140` (commit anterior a estos cambios) y el diff de este trabajo.

## 2. Matriz HU → rol → operación → alcance

`—` = sin acceso. "Compartido" = registro de la Bolsa o ingresado por Administrador, Analista o carga CSV (`propietario` vacío).
"Privado" = versión personalizada de un Corredor (`propietario` = ese usuario).

| HU | Operación | Administrador | Analista | Corredor | Auditor |
|---|---|---|---|---|---|
| HU-01 | Consultar calificaciones | Todo, incluidas las privadas | Todo lo compartido | Compartido de su corredora + **sus** privadas | Todo lo compartido (solo lectura) |
| HU-01 | Crear calificación | Compartida, de cualquier corredora | Compartida, de cualquier corredora | **Privada** suya, siempre origen Corredor | — |
| HU-01 | Modificar | Compartidas y privadas | Compartidas (nunca privadas) | Solo sus privadas; lo compartido se personaliza creando su versión | — |
| HU-01 | Eliminar | Compartidas (no Bolsa) y privadas | Compartidas (no Bolsa) | Solo sus privadas | — |
| HU-02 | Carga masiva CSV | Sí (crea compartidos) | Sí (crea compartidos) | — | — |
| HU-03 | Cálculo de factores | Sí | Sí | — (ve factores de solo lectura) | — |
| HU-07 | Reportes tributarios | Genera con registros compartidos | Genera con registros compartidos | Descarga los de su corredora | Consulta |
| HU-05 | Bitácora | Sí | — | — | Sí |

Decisiones que **no vienen en la HU** y quedan **pendientes de confirmar con el docente** (se eligió el mínimo privilegio):

1. **Analista y Auditor no ven las versiones privadas** de los Corredores. Cambiarlo es una línea: `ROLES_VEN_PRIVADAS` en
   `calificaciones/vistas_mantenedor.py`.
2. **Los reportes oficiales usan solo registros compartidos**: una personalización privada nunca entra en un reporte.
3. El Administrador conserva acceso total (acceso administrativo legítimo).

## 3. Cambios realizados

**Modelo** (`calificaciones/models.py`, migración `0012_aislamiento_por_propietario`):

- Nueva columna `calificacion_tributaria.propietario` (FK a `usuario`, vacía = compartido).
- La restricción `uq_calificacion_negocio` ahora aplica solo a los compartidos; nueva `uq_calificacion_privada` (incluye `propietario`)
  permite que A1 y A2 tengan cada uno su versión de la misma clave. `ck_calificacion_privada_origen`: una privada siempre es origen Corredor.
- Respaldo de datos (backfill) conservador: pasa a ser privado **solo** un registro origen Corredor, ingresado a mano (sin archivo CSV)
  por un usuario Corredor de la misma corredora. Todo lo ambiguo (Bolsa, CSV, creado por Administrador/Analista, sin autor)
  **queda compartido; no se asigna a nadie por suposición**. Comprobado en AI-21.

**Reglas de acceso** (`calificaciones/vistas_mantenedor.py`):

- `calificaciones_visibles(usuario)`: filtra por rol y propietario en el servidor. Una versión privada propia reemplaza a la compartida de la misma clave.
- `obtener_autorizada`: 403 y registro en bitácora si el registro es de otra corredora o una privada ajena.
- `_guardar`: para un Corredor, la corredora, el propietario y el origen salen de la sesión, **nunca del formulario**.
- Editar lo compartido como Corredor redirige a "Crear versión"; eliminar lo compartido da 403.
- Alertas por variación: comparan solo contra el ejercicio anterior del mismo propietario. La carga masiva solo actualiza compartidos.
- Bitácora: `propietario_id` queda en la instantánea ("Propietario de la versión privada").

**Interfaz** (`forms.py`, plantillas):

- Mercado e instrumento: para el Corredor son un **selector** con los valores ya existentes en su ámbito (se conserva el valor histórico del
  registro) y se validan en el servidor ("Selecciona un instrumento de la lista."). Administrador y Analista, que dan de alta instrumentos
  nuevos, escriben el valor con sugerencias (`datalist`). **No hay catálogo oficial de instrumentos confirmado**: el selector sale de los datos, no se inventó ninguno.
- Tabla de calificaciones: "Versión privada" y botón "Crear versión" para el Corredor sobre lo compartido.
- Campos obligatorios y mensaje general ya existían (`MENSAJE_OBLIGATORIOS`); se conservan.

**Seguridad y operación**:

- Django 5.2.19 → **5.2.20** (corrige las 7 vulnerabilidades de `pip-audit`; sin vulnerabilidades conocidas después).
- Nueva página pública `/salud/` (consulta `SELECT 1`, devuelve `{"estado":"ok"}`, sin datos) y workflow
  `.github/workflows/mantener-activo.yml`, que la visita cada 10 minutos para evitar que el sitio y la base de Supabase se pausen.

## 4. Supabase: estado verificado y no verificado

| Control | Estado | Cómo se sabe |
|---|---|---|
| RLS activada en todas las tablas públicas, sin políticas para `anon`/`authenticated` | Definido en migraciones `0006` y `0008` | Revisión del código. **No se consultó la base en vivo** |
| Acceso directo a la API REST de Supabase | Bloqueado por RLS sin políticas; la aplicación se conecta como dueño de las tablas | Igual que arriba |
| Aislamiento por usuario | Lo aplica la aplicación (Django), no políticas RLS por fila | Pruebas AI-01 a AI-20 |
| `service_role` | Solo en variables de entorno del servidor; nunca en el cliente ni en el repositorio | Revisión del código |
| Expiración por inactividad | **No se modificó** (15 minutos) | Sin cambios en el diff |
| HTTPS/HSTS | `SECURE_SSL_REDIRECT`, HSTS de 1 año | `check --deploy` en las pruebas |

Pendiente: confirmar en el panel de Supabase que no existan políticas añadidas a mano. Al aplicar la migración 0012 la tabla conserva su RLS.

## 5. Plan de pruebas y resultados reales

Comando: `DJANGO_SIN_ENV=1 DJANGO_DEBUG=1 py manage.py test calificaciones portal cargas`. Resultado: **446 pruebas, 0 fallos**
(421 anteriores + 25 nuevas: aislamiento, selectores, migración y salud). `pip-audit`: sin vulnerabilidades. `makemigrations --check`: sin cambios pendientes.

Datos sintéticos: Corredora A con operadores A1 y A2, Corredora B con B1, un Analista, un Auditor, un Administrador y una calificación base de la Bolsa por corredora.
Criterio de aceptación de todos los casos: el resultado esperado se cumple exactamente (sin umbrales de rendimiento: no se ejecutó carga en esta ronda).

| ID | HU | Tipo | Pasos | Resultado esperado | Estado |
|---|---|---|---|---|---|
| AI-01 | HU-01 | Aislamiento | A1 crea su versión desde la base | Se guarda con propietario A1, origen Corredor, montos y factores copiados; persiste | Aprobado |
| AI-02 | HU-01 | Aislamiento | Tras AI-01 revisar la base | Estado, factores, montos y propietario de la base sin cambios | Aprobado |
| AI-03 | HU-01 | Aislamiento | A2 (misma corredora) consulta | A2 ve la base y no la privada de A1; A1 ve su versión y no la base | Aprobado |
| AI-04 | HU-01 | Seguridad | A2 pide editar/eliminar/versionar la privada de A1 (GET y POST) | 403, registro en bitácora, privada intacta | Aprobado |
| AI-05 | HU-01 | Seguridad | B1 pide registros de la corredora A | Solo ve lo suyo; 403 al pedir ajenos | Aprobado |
| AI-06 | HU-01 | Aislamiento | A1 y A2 personalizan la misma clave | Dos versiones independientes sin colisión | Aprobado |
| AI-07 | HU-01 | Funcional | Corredor edita o elimina lo compartido | Redirige a "Crear versión"; eliminar da 403 | Aprobado |
| AI-08 | HU-01 | Funcional | A1 edita su versión | Cambia solo la suya; la base no | Aprobado |
| AI-09 / 09b | HU-01 | Seguridad | Corredor envía propietario, corredora y origen manipulados | Se ignoran: propietario y corredora salen de la sesión; origen Bolsa se rechaza | Aprobado |
| AI-10 | HU-05 | Auditoría | Revisar bitácora de la creación | Evento CREAR con usuario A1 y `propietario_id` | Aprobado |
| AI-11 | HU-01 | Roles | Analista consulta, edita y elimina | Ve lo compartido; 403 sobre privadas; privada intacta | Aprobado |
| AI-12 | HU-01 | Roles | Analista edita un compartido | Se guarda | Aprobado |
| AI-13 | HU-01 | Roles | Auditor consulta y pide editar | Consulta lo compartido; 403 al editar | Aprobado |
| AI-14 | HU-01 | Roles | Administrador consulta | Ve todo y puede abrir la edición de una privada | Aprobado |
| AI-15 | HU-07 | Regresión | Elegibles para reporte con una privada declarada | La privada no entra | Aprobado |
| AI-16 | HU-02 | Regresión | Carga masiva y versiones privadas | La carga no toca privadas | Aprobado |
| AI-17 | — | Seguridad | Sesión con `rol` manipulado a ADMIN | 403 en usuarios y bitácora (se usa el rol de la base) | Aprobado |
| AI-18 | — | Seguridad | `rol` y `usuario_id` en el cuerpo | Se ignoran | Aprobado |
| AI-19 | — | Seguridad | Sin sesión | Redirige al acceso | Aprobado |
| AI-20 | — | Seguridad | Identificador ajeno e inexistente | 403 / 404 sin filtrar datos | Aprobado |
| AI-21 | — | Migración | Backfill con casos ambiguos | Solo lo comprobable se asigna; el resto queda compartido; reversa limpia | Aprobado |
| AI-22 / 23 | — | Funcional | `/salud/` | Pública, solo lectura, 503 si la base falla | Aprobado |
| PS-SEL | HU-01 | Funcional | Corredor envía instrumento fuera de la lista | Rechazado en el servidor con mensaje claro; Administrador puede crear instrumento nuevo | Aprobado |

Token inválido: el backend no autoriza con JWT del cliente. El único token que procesa (enlace de recuperación en `/clave/`) lo valida Supabase;
si es inválido, la contraseña no cambia (`tests_clave.py`).

**Regresión:** los 421 casos previos pasan. Se modificaron 6 pruebas existentes porque su comportamiento cambió por diseño (el Corredor ya no edita lo compartido; el
selector exige valores conocidos): `tests_mantenedor.py` y `portal/tests_presentacion.py`. No se relajó ningún criterio para aprobar.

**No ejecutado en esta ronda:** carga/rendimiento (k6) y verificación en vivo de Supabase. El resultado de las 16 pruebas del informe y el de 416 automáticas ya no están vigentes: hoy son 446 automáticas.

## 6. Exclusiones: confirmación

No se modificaron: la **sesión inactiva** (15 min), el **modo oscuro** ni el **tratamiento de mayúsculas/minúsculas** (filtros y normalización).
El diff no incluye `sesion.js`, `tema.*`, hojas de estilo ni la lógica de filtros.

## 7. Defectos y pendientes

| Pendiente | Tipo |
|---|---|
| Confirmar con el docente si Analista y Auditor deben ver privadas (hoy no) | Decisión de negocio |
| Catálogo oficial de instrumentos y de tipos de declaración jurada del SII | Sin fuente confirmada; no se inventó |
| El Corredor no puede dar de alta un instrumento nuevo desde cero (lo hace Administrador/Analista o la carga CSV) | Consecuencia del selector; confirmar si es aceptable |
| **Aplicar la migración 0012 en Supabase antes de publicar en Vercel** (Vercel no ejecuta `migrate`) | Bloqueante de despliegue |
| Verificar en vivo RLS y políticas en el panel de Supabase | No verificado |
| Pruebas de carga con k6 | No ejecutadas |

## 8. Reproducir y revertir

Reproducir: `pip install -r requirements.txt`, luego el comando de la sección 5.

Aplicar la migración (con respaldo previo desde la pantalla Respaldos): `python manage.py migrate calificaciones`.
Revertir: `python manage.py migrate calificaciones 0011`. La reversa deja todos los registros compartidos; si ya existen dos
versiones privadas de la misma clave, restaurar la restricción única original fallaría: en ese caso eliminar antes las duplicadas.
Revertir el código: `git revert` del commit de estos cambios.

## 9. Guion de demostración (datos sintéticos)

Preparación en un entorno de prueba: cuatro usuarios de la misma corredora de ejemplo (Administrador, Analista, Corredor A1, Corredor A2), una calificación de la
Bolsa y, si se quiere, un Corredor B1 de otra corredora. No usar datos reales.

1. **A1** entra, abre Calificaciones, pulsa "Crear versión" sobre el registro de la Bolsa, cambia el estado a "En revisión" y guarda. Aparece "Versión privada".
2. **A2** entra: ve el registro de la Bolsa con el estado original; la versión de A1 no existe para A2. Cierra sesión.
3. **A2** intenta abrir la dirección de edición de la versión de A1: recibe 403 (queda registrado).
4. **Analista** entra: consulta lo compartido, calcula factores en la pantalla Cálculo; la versión de A1 no aparece.
5. **Administrador** entra: ve ambas versiones, abre Bitácora y muestra el evento de A1 con su propietario; muestra Usuarios y Respaldos como gestión global.
6. (Opcional) **Auditor**: consulta y comprueba que no puede editar.
