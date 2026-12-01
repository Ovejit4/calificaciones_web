# Integración de las pantallas con Supabase

Inicio, Calificaciones, Declaraciones y Reportes usan muestras locales de demostración. Carga ejecuta su prevalidación de CSV en Django. Esta entrega deja para la integración la conexión con Supabase, la autenticación real y el guardado.

| Pantalla | Datos que debe proporcionar la integración | Acciones que debe conectar |
| --- | --- | --- |
| Inicio | Total de calificaciones y conteos por estado, en el ámbito que el usuario tiene autorizado. | Consultar los indicadores y abrir la consulta con el mismo filtro de estado. |
| Calificaciones | ID estable, ejercicio, instrumento, secuencia, mercado, origen, ID y nombre de corredora, fuente de ingreso, factores 8 y 9 y estado. Mantener disponibles los demás factores para el detalle. Usar un tipo decimal con la precisión acordada y preservar la representación de la secuencia. | Listar y filtrar por ejercicio, mercado, origen, corredora y estado. Obtener las opciones desde el ámbito autorizado. Para la entrega de edición y eliminación, recuperar y modificar por ID, comprobar permisos en el servidor y registrar el cambio en bitácora. |
| Carga masiva CSV | ID de importación, ámbito de corredora, usuario, estado, hash del archivo, resultado de validación y diagnóstico por línea y columna. Vincular la fuente de ingreso a los registros guardados. | Conservar la prevalidación existente. Tras acordar la llave, mostrar altas y actualizaciones previstas. En la confirmación, volver a validar el lote y el ámbito autorizado, aplicar las altas o actualizaciones y registrar la bitácora en la misma transacción. |
| Estado de declaraciones | Identificador estable de la declaración o consolidado, tipo de documento, período anual, ID y nombre de corredora, número de calificaciones asociadas, estado y fecha de actualización. | Consultar declaraciones y totales según el ámbito autorizado. Aplicar filtros combinables por período y estado, y conservar el tipo y período al pasar a Reportes. |
| Reportes y certificados | ID de reporte, tipo de documento, período, ámbito de corredora, formato, usuario generador, fecha y hora, estado de generación, referencia privada al archivo y detalle de error. Para la selección, obtener el número de registros elegibles para el documento y período. El RUT del inversionista es un parámetro previsto, sujeto a las reglas del documento. | Revisar disponibilidad por tipo, período y formato. Devolver un aviso si no hay registros elegibles. Conectar generación, historial y descarga de archivos autorizados. La interfaz actual abre el historial de demostración y revisa una selección. |

## Filtros y navegación de Declaraciones y Reportes

- **Declaraciones** recibe `periodo` y `estado` por GET. Se pueden combinar y omitir. Acordar los estados persistidos y su correspondencia con `pendiente`, `en-revision` y `declarada` en pantalla. Obtener períodos, resultados y conteos desde el ámbito autorizado.
- **Reportes** recibe `reporte` (`dj-1949`, `dj-1922` o `certificado-70`), `periodo` y `formato` (`excel` o `pdf`). El enlace desde una declaración copia tipo y período y preselecciona Excel en la demostración. El regreso a Declaraciones conserva el período.
- La vista previa usa el conteo de la muestra por tipo y período. Confirmar la elegibilidad de registros, los formatos y plantillas de cada documento y cuándo corresponde aplicar el RUT del inversionista. La pantalla aún no solicita el RUT. Mantener ese dato fuera de las URL cuando se incorpore.
- Al integrar una generación real, comprobar permisos y ámbito antes de generar un archivo o entregar una descarga del historial. El historial necesita estado y referencia al archivo para mostrar la acción de descarga cuando corresponda.

## Identidad, alcance y estados

- Vincular la identidad de Supabase Auth con el perfil, el rol y las corredoras autorizadas. Aplicar ese ámbito a conteos, filtros, consultas y operaciones. La identificación de la corredora en una importación debe proceder de la autorización del servidor.
- Mantener el **origen de la calificación** (Corredor o Bolsa) y la **fuente de ingreso** (por ejemplo, archivo CSV o ingreso manual) como datos distintos. La consulta actual muestra ambos y filtra por origen.
- Acordar el catálogo persistido de estados de calificación y su relación con la vista, que hoy usa `pendiente`, `en-revision` y `declarado`.
- Mantener pendientes la plantilla oficial y sus campos obligatorios, el formato de fecha, la llave de negocio, los duplicados dentro del lote y la suma de factores **8–19 frente a 8–16**. La muestra y los filtros de la interfaz no fijan esas reglas.
