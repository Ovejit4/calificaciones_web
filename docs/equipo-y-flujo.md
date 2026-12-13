# Equipo y flujo de trabajo

## Equipo

| Integrante | Rol en el proyecto |
| --- | --- |
| Benjamín Subiabre | Líder del equipo (Scrum Master). Decide el alcance, aprueba los cambios y los integra. |
| Benjamín Inostroza | Desarrollador. Construyó la base de la interfaz (acceso, navegación, pantallas y vista previa de CSV). |
| Rafael Vasquez | Desarrollador. |

<!-- aportes: completar o corregir los roles y aportes de cada integrante -->

## Flujo de trabajo con Git

Repositorio en GitHub con la rama principal `main`.

1. **Una rama por integrante o por funcionalidad.** Nunca se trabaja directo en `main`. Ejemplos del repositorio: `benjasubiabre-calificaciones`, `feat/vista-previa-csv`, `feat/acceso-demostracion`, `feat/declaraciones-reportes`.

   ```bash
   git switch main
   git pull
   git switch -c feat/nombre-corto
   ```

2. **Commits pequeños y con mensaje claro**, en español, con el formato `NUAM: <descripción en presente>`: el prefijo `NUAM:` y una frase que diga qué hace el cambio. Ejemplos:

   ```text
   NUAM: agrega la pantalla de acceso a Django
   NUAM: corrige el mensaje de error de la carga CSV
   NUAM: documenta el flujo de trabajo y la plantilla de PR
   ```

   Los commits más antiguos del repositorio (antes de adoptar el prefijo) no lo llevan; desde el commit «NUAM: base de datos y login» se usa este formato.

   Si el cambio se hizo con ayuda de un agente de IA, el commit termina con una línea `Co-Authored-By:` que lo indica.

3. **Antes de subir:** ejecutar las pruebas y revisar que pasen todas.

   ```powershell
   $env:DJANGO_SIN_ENV = "1"; $env:DJANGO_DEBUG = "1"; py manage.py test
   ```

4. **Subir la rama y abrir un Pull Request a `main`:**

   ```bash
   git push -u origin feat/nombre-corto
   gh pr create --base main
   ```

   La descripción del PR indica qué cambia, cómo se probó y qué requisitos (RF, HU) cubre.

5. **Revisión de un compañero:** al menos otro integrante revisa el PR antes de unirlo. Revisa que pasen las pruebas, que no haya secretos en el código (`.env`, claves) y que la documentación siga siendo verdadera.

6. **Unir a `main`** con el botón *Merge* del PR una vez aprobado. Si el cambio trae migraciones nuevas, el líder las aplica en Supabase (`python manage.py migrate`) antes de publicar en Vercel.

Reglas:

- El archivo `.env` nunca se sube (está en `.gitignore`). Solo se versiona `.env.example`, sin valores secretos.
- No se reescribe la historia de `main` (`git push --force` prohibido en `main`).

## Trabajo con agentes de IA

Parte del desarrollo se hizo con agentes de IA (Claude Code) coordinados por un orquestador. **Las personas deciden; los agentes proponen e implementan.**

| Participante | Modelo | Función |
| --- | --- | --- |
| Benjamín Subiabre (líder) | — | Define las tareas, toma las decisiones del proyecto, revisa y aprueba cada cambio y autoriza los commits. |
| Orquestador | Claude Opus | Divide el trabajo, asigna tareas a los agentes, revisa sus resultados y presenta los avances al líder. |
| dev-zoro | Claude Sonnet | Desarrollador principal de backend: modelos, migraciones, vistas, formularios y lógica de negocio. |
| dev-sanji | Claude Sonnet | Desarrollador de interfaz: plantillas, CSS, JS, pruebas automáticas, refactorizaciones y documentación. |
| asistente-chopper | Claude Haiku | Apoyo de solo lectura: buscar en el código, resumir archivos, describir capturas. No modifica código. |
| robin | — | Revisora de calidad de solo lectura: compara el sistema con el informe, el SRS y el proyecto 1 (diseño, requisitos, seguridad OWASP, base de datos y pruebas) y entrega hallazgos con evidencia y la corrección exacta. |

Las definiciones de los agentes están en [`.claude/agents/`](../.claude/agents/), un archivo por agente: `dev-zoro.md`, `dev-sanji.md`, `asistente-chopper.md` y `robin.md`. Solo se versionan esas definiciones; la configuración local de Claude Code (`.claude/settings*.json`) no se sube.

### Ciclo de trabajo

```mermaid
flowchart TD
    lider["Líder define la tarea<br/>o toma una decisión"]
    orq["Orquestador divide y asigna"]
    devs["dev-zoro y dev-sanji implementan<br/>y ejecutan las pruebas"]
    rev["Orquestador revisa el resultado"]
    robin["Robin audita contra informe,<br/>SRS y proyecto 1"]
    hallazgos{"¿Hay hallazgos?"}
    aprob["Líder revisa y aprueba"]
    commit["Commit y Pull Request"]

    lider --> orq
    orq --> devs
    devs --> rev
    rev --> robin
    robin --> hallazgos
    hallazgos -->|Sí| orq
    hallazgos -->|No| aprob
    aprob --> commit
```

Reglas de trabajo con los agentes:

1. Cada agente hace **solo** la tarea asignada y avisa si tocó archivos fuera de ella (puede haber otro trabajando en paralelo).
2. Los agentes **no** hacen commits ni push: lo autoriza el líder.
3. Todo cambio de comportamiento lleva pruebas, y las pruebas deben pasar antes de entregar.
4. Robin revisó el sistema en **4 pasadas** hasta dar el visto bueno; cada hallazgo se corrigió y se volvió a verificar.
5. Las decisiones que cambian el alcance o los requisitos las toma el líder y quedan en [decisiones.md](decisiones.md).
6. Los agentes nunca reciben ni escriben secretos (contenido del `.env`, contraseñas, claves).

## Aportes del equipo

Secciones para que cada integrante documente su parte.

### Plan de pruebas

<!-- aportes: plan de pruebas. Incluir casos PU (unitarias), PI (integración) y PS (seguridad), con su resultado. Las pruebas automáticas actuales están listadas en el README. -->

### Pruebas manuales y de aceptación

<!-- aportes: recorrido manual por rol (Administrador, Analista, Corredor, Auditor) y resultados -->

### Otros aportes

<!-- aportes: otros aportes de los integrantes -->
