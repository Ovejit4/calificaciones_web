## Qué cambia

<!-- Describa el cambio en pocas líneas: qué hace y por qué. -->

## Requisitos cubiertos

<!-- RF, RNF y HU del SRS y del informe que cubre o modifica. Ejemplo: RF-22, HU-08. -->

## Cómo se probó

<!-- Comando ejecutado y resultado. Ejemplo:
DJANGO_SIN_ENV=1 DJANGO_DEBUG=1 python manage.py test
Ran N tests ... OK
Agregue también las pruebas manuales que hizo (pantallas y roles revisados). -->

- Comando:
- Resultado:

## Migraciones

- [ ] Este PR no trae migraciones nuevas.
- [ ] Trae migraciones nuevas: <!-- nombres, por ejemplo 0011_... -->
  - [ ] Ya se aplicaron en Supabase (`python manage.py migrate`).
  - [ ] Aún no se aplican en Supabase: las aplica el líder antes de publicar.

## Revisión

- [ ] No hay secretos en el código ni en el PR: no se sube `.env` ni claves, contraseñas o tokens (solo `.env.example` sin valores).
- [ ] Las pruebas pasan en local y en el chequeo automático del PR.
- [ ] La documentación (README y `docs/`) sigue siendo verdadera con este cambio.
- [ ] Revisor asignado: <!-- nombre del compañero que revisa -->
