# Calificaciones Web

Proyecto web de la Unidad 3 de Proyecto Integrado.

La aplicación se desarrollará con Django y sus plantillas. PostgreSQL en Supabase se usará como base de datos y Vercel como plataforma de despliegue.

Las credenciales se gestionarán mediante variables de entorno.

## Recorrido local

En PowerShell, con Django instalado en el entorno virtual del proyecto:

```powershell
$env:DJANGO_DEBUG = '1'
.\.venv\Scripts\python.exe -B manage.py check
.\.venv\Scripts\python.exe -B manage.py test
.\.venv\Scripts\python.exe -B manage.py runserver
```

Para preparar un entorno nuevo, instala las dependencias de `requirements.txt`. Las pantallas funcionan localmente sin credenciales ni migraciones.

1. Abre `http://127.0.0.1:8000/acceso/`. Comprueba que se muestre el aviso de demostración, que **RUT** y **Contraseña** estén vacíos y deshabilitados y que **Ingresar** esté deshabilitado. Pulsa **Ver demostración** para ir a **Inicio** (`/`).
2. En **Inicio** (`/`), verifica que el menú muestre **Acceso** cerca de **Inicio** y que el enlace abra `/acceso/`. Los indicadores de demostración abren la consulta filtrada por estado.
3. En **Calificaciones** (`/calificaciones/`), combina filtros con **Buscar** y vuelve a la muestra completa con **Limpiar filtros**. Por ejemplo, ejercicio `2025` y mercado `Lima` devuelven el instrumento ficticio `FICTICIO-B`.
4. En **Carga masiva CSV** (`/carga/`), selecciona un archivo ficticio y usa **Prevalidar archivo**. La vista previa no guarda calificaciones.
5. En **Estado de declaraciones** (`/declaraciones/`) y **Reportes** (`/reportes/`), revisa la muestra tributaria y navega entre ambas pantallas.
6. El menú también abre los seis módulos de consulta y vista previa descritos a continuación.

Repite el recorrido entre **Acceso** e **Inicio** en escritorio y a 320 px. Comprueba que la tarjeta no desborde. En **Acceso**, usa Tab para enfocar **Ver demostración** y Enter para abrir **Inicio**.

Consulta los campos y las acciones de la futura integración en [Integración con Supabase](docs/integracion-supabase.md).

### Comprobar la vista previa de CSV

Guarda este ejemplo ficticio como `ejemplo.csv` en UTF-8 y súbelo. Deben aparecer cuatro encabezados reconocidos y una fila sin errores detectados.

```csv
Ejercicio,Instrumento,Secuencia,Factor 8
2025,FICTICIO-A,1001,0.25000000
```

Duplica `Ejercicio`, añade una columna sin nombre o cambia `Factor 8` por `Campo inventado` para comprobar los mensajes por columna. El esquema de prueba usa las etiquetas del diccionario de carga como referencia provisional, y acepta reordenamientos y variantes de mayúsculas, tildes y espacios. La lectura local admite UTF-8 con o sin BOM, coma o punto y coma y archivos de hasta 1 MiB.

Vuelve al ejemplo original. Cambia `0.25000000` por `invalido` para ver un error en la línea 2, columna 4. Prueba también con `1.01`, `0.123456789` o una fila con un separador de más. Para probar decimales con coma en un CSV separado por coma, escribe el valor entre comillas dobles, por ejemplo `"0,25"`.

El reporte descargable contiene ubicaciones y motivos del rechazo. La revisión admite hasta 100 columnas, recorre todas las filas que se pueden leer, muestra hasta 10 y detalla hasta 100 errores. Los campos vacíos se dejan pendientes de las reglas de obligatoriedad.

### Verificar Declaraciones, Reportes y Carga

Con el servidor local iniciado, usa únicamente la muestra ficticia:

1. En **Estado de declaraciones**, selecciona período **2025** y estado **En revisión**. Debe aparecer una fila, **DJ 1922 · Corredora Demo B**.
2. En esa fila, abre **Revisar reporte**. Reportes debe conservar **DJ 1922** y **2025**, seleccionar **Excel** y mostrar **5 calificaciones**. En el enlace de vuelta, Declaraciones debe mostrar las **3 filas** de 2025.
3. En Declaraciones, filtra por **2021** para ver el aviso de período sin registros de demostración. **Limpiar filtros** debe recuperar las **5 filas**.
4. En Reportes, selecciona **Certificado 70**, **2025** y **PDF**, y pulsa **Revisar selección**. Debe haber **3 calificaciones**. Cambia solo el período a **2021** y comprueba el aviso de selección sin datos. El historial sigue siendo ficticio.
5. En **Carga masiva CSV**, sube el ejemplo anterior y comprueba la vista previa. Sustituye el factor por `invalido` y vuelve a subirlo. El reporte descargado debe identificar la línea 2, columna 4, sin repetir el valor del archivo.

El comando `.\.venv\Scripts\python.exe -B manage.py test` comprueba las rutas y los filtros, las selecciones inválidas y los casos de regresión de Carga.

### Verificar los seis módulos del menú

Abre cada opción desde el menú. El enlace de la pantalla actual debe quedar destacado. Cada vista identifica sus datos como ficticios.

| Ruta | Comprobación con datos ficticios |
| --- | --- |
| `/usuarios/` | Busca `angela` para ver **Ángela Demo**. Busca `00000104x` con rol **Corredor** y estado **Bloqueado** para ver **Diego Demo**. Cambia el estado a **Activo** para obtener el mensaje sin resultados. |
| `/corredoras/` | Busca `00.000.202-X` y filtra por **Lima**. Debe aparecer **COR-DEMO-B**. Cambia el mercado a **Santiago** para verificar el estado sin resultados. |
| `/calculo/` | Busca **FICTICIO-B** en el ejercicio **2025**. Abre el ejemplo y comprueba que llega hasta **Monto 29** y que cálculo y guardado aparecen pendientes. |
| `/alertas/` | Busca **FICTICIO-B** y selecciona **Corredora Demo B**. Debe aparecer **AL-DEMO-02**. **Ver ejemplo de ingreso** lleva a Cálculo con el instrumento seleccionado. |
| `/bitacora/` | Usa **04-04-2026** en ambos extremos, acción **Carga masiva** y usuario **USR-DEMO-02**. Debe aparecer **LOTE-DEMO-01**. Invierte el rango de fechas para comprobar el mensaje de validación. |
| `/respaldos/` | Filtra por **Falló**. Debe quedar la fila ficticia del **04-04-2026** con **Reintentar** en la columna de acciones pendientes. |

Para comprobar la regresión, repite el recorrido anterior de Declaraciones, Reportes y Carga con el CSV ficticio. Las pruebas de Django cubren además la opción activa del menú y los filtros de los seis módulos nuevos.

### Decisiones pendientes

- Confirmar con una plantilla real los encabezados y la obligatoriedad de cada campo, el formato de fecha, el delimitador, la codificación y el separador decimal.
- Resolver el rango de suma de factores 8–19 frente a 8–16 y las reglas de carga por montos.
- Confirmar la llave de negocio y el tratamiento de duplicados del mismo lote antes de habilitar la confirmación y el guardado.

La configuración de Django admite PostgreSQL con SSL mediante `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER` y `POSTGRES_PASSWORD`. Se requiere configurar `DJANGO_SECRET_KEY` y `DJANGO_ALLOWED_HOSTS` para un entorno desplegado. La integración con Supabase y Vercel sigue pendiente de verificación.
