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

1. Abre `http://127.0.0.1:8000/` para ver el resumen operativo. Sus indicadores de demostración abren la consulta filtrada por estado.
2. En **Calificaciones** (`/calificaciones/`), combina filtros con **Buscar** y vuelve a la muestra completa con **Limpiar filtros**. Por ejemplo, ejercicio `2025` y mercado `Lima` devuelven el instrumento ficticio `FICTICIO-B`.
3. En **Carga masiva CSV** (`/carga/`), selecciona un archivo ficticio y usa **Prevalidar archivo**. La vista previa no guarda calificaciones.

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

### Decisiones pendientes

- Confirmar con una plantilla real los encabezados y la obligatoriedad de cada campo, el formato de fecha, el delimitador, la codificación y el separador decimal.
- Resolver el rango de suma de factores 8–19 frente a 8–16 y las reglas de carga por montos.
- Confirmar la llave de negocio y el tratamiento de duplicados del mismo lote antes de habilitar la confirmación y el guardado.

La configuración de Django admite PostgreSQL con SSL mediante `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER` y `POSTGRES_PASSWORD`. Se requiere configurar `DJANGO_SECRET_KEY` y `DJANGO_ALLOWED_HOSTS` para un entorno desplegado. La integración con Supabase y Vercel sigue pendiente de verificación.
