# Integración de las pantallas con Supabase

El inicio y la consulta usan una muestra local de demostración. La carga ejecuta su prevalidación de CSV en Django. Esta entrega deja para la integración la conexión con Supabase, la autenticación real y el guardado.

| Pantalla | Datos que debe proporcionar la integración | Acciones que debe conectar |
| --- | --- | --- |
| Inicio | Total de calificaciones y conteos por estado, en el ámbito que el usuario tiene autorizado. | Consultar los indicadores y abrir la consulta con el mismo filtro de estado. |
| Calificaciones | ID estable, ejercicio, instrumento, secuencia, mercado, origen, ID y nombre de corredora, fuente de ingreso, factores 8 y 9 y estado. Mantener disponibles los demás factores para el detalle. Usar un tipo decimal con la precisión acordada y preservar la representación de la secuencia. | Listar y filtrar por ejercicio, mercado, origen, corredora y estado. Obtener las opciones desde el ámbito autorizado. Para la entrega de edición y eliminación, recuperar y modificar por ID, comprobar permisos en el servidor y registrar el cambio en bitácora. |
| Carga masiva CSV | ID de importación, ámbito de corredora, usuario, estado, hash del archivo, resultado de validación y diagnóstico por línea y columna. Vincular la fuente de ingreso a los registros guardados. | Conservar la prevalidación existente. Tras acordar la llave, mostrar altas y actualizaciones previstas. En la confirmación, volver a validar el lote y el ámbito autorizado, aplicar las altas o actualizaciones y registrar la bitácora en la misma transacción. |

## Identidad, alcance y estados

- Vincular la identidad de Supabase Auth con el perfil, el rol y las corredoras autorizadas. Aplicar ese ámbito a conteos, filtros, consultas y operaciones. La identificación de la corredora en una importación debe proceder de la autorización del servidor.
- Mantener el **origen de la calificación** (Corredor o Bolsa) y la **fuente de ingreso** (por ejemplo, archivo CSV o ingreso manual) como datos distintos. La consulta actual muestra ambos y filtra por origen.
- Acordar el catálogo persistido de estados y su relación con la vista, que hoy usa `pendiente`, `en-revision` y `declarado`.
- Mantener pendientes la plantilla oficial y sus campos obligatorios, el formato de fecha, la llave de negocio, los duplicados dentro del lote y la suma de factores **8–19 frente a 8–16**. La muestra y los filtros de la interfaz no fijan esas reglas.
