# Cómo contribuir

Guía breve para los integrantes del equipo. El detalle del flujo, los roles y el trabajo con agentes de IA está en [docs/equipo-y-flujo.md](docs/equipo-y-flujo.md).

## Ramas

- Nunca se trabaja directo en `main`.
- Cada integrante trabaja en su propia rama o en una rama por funcionalidad, creada desde `main` actualizado:

  ```bash
  git switch main
  git pull
  git switch -c feat/nombre-corto
  ```

## Commits

Mensajes en español con el formato `NUAM: <descripción en presente>`:

```text
NUAM: agrega la pantalla de acceso a Django
NUAM: corrige el mensaje de error de la carga CSV
```

Commits pequeños, uno por cambio con sentido propio.

## Pruebas antes del Pull Request

Todas las pruebas deben pasar antes de abrir el PR.

Windows (PowerShell):

```powershell
$env:DJANGO_SIN_ENV = "1"; $env:DJANGO_DEBUG = "1"; py manage.py test
```

macOS o Linux (bash):

```bash
DJANGO_SIN_ENV=1 DJANGO_DEBUG=1 python manage.py test
```

Si cambió un modelo, genere la migración (`python manage.py makemigrations`) y súbala en el mismo PR. GitHub Actions ejecuta las pruebas y revisa que no falten migraciones en cada PR ([.github/workflows/pruebas.yml](.github/workflows/pruebas.yml)).

## Pull Request

- Abra el PR hacia `main` y complete la plantilla: qué cambia, requisitos cubiertos, cómo se probó, migraciones y revisor.
- **Revisión obligatoria:** al menos un compañero revisa y aprueba el PR antes de unirlo.
- Si el PR trae migraciones, el líder las aplica en Supabase antes de publicar en Vercel.

## Secretos

- **Nunca** suba el archivo `.env` ni claves, contraseñas o tokens. El `.env` está en `.gitignore`; solo se versiona `.env.example`, sin valores secretos.
- Si sube un secreto por error, avise al líder de inmediato: hay que rotar la clave en Supabase o Vercel, no basta con borrarla del repositorio.
