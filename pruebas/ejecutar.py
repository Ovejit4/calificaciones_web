"""Ejecuta un caso del plan de pruebas (informe 2, sección 7).

Uso:  py pruebas/ejecutar.py PU-01
      py pruebas/ejecutar.py TODOS      (los automáticos, de a uno, con pausa)
      py pruebas/ejecutar.py            (muestra la lista de casos)
Las pruebas automáticas usan una base temporal local: no tocan Supabase.
"""
import getpass
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

RAIZ = Path(__file__).resolve().parent.parent
R = "calificaciones.tests_reglas."
B = "calificaciones.tests_bitacora."

# id: (caso, resultado esperado, pruebas automáticas, pasos manuales)
CASOS = {
    "PU-01": ("Suma de factores 8 al 16", "Acepta suma válida; rechaza 1,12 y 1,00000008",
              [R + "SumaFactoresTests"], []),
    "PU-02": ("Rango de un factor", "La base rechaza valores fuera de 0 a 1",
              [R + "RangoFactorTests"], []),
    "PU-03": ("Llave única de calificación", "El segundo registro es rechazado",
              [R + "UnicidadCalificacionTests"], []),
    "PU-04": ("Bitácora inmutable y completa", "Queda usuario, acción y fecha; UPDATE y DELETE fallan",
              [B + "InmutabilidadTests", B + "CrearModificarEliminarTests"],
              ["En Supabase > SQL Editor ejecuta y captura el error:",
               "  begin; update bitacora_auditoria set accion = accion; rollback;",
               "  begin; delete from bitacora_auditoria; rollback;"]),
    "PU-05": ("Contraseñas con hash", "Nunca en texto plano (las guarda Supabase Auth)",
              ["calificaciones.tests_seguridad.ContrasenasTests"],
              ["En Supabase > SQL Editor ejecuta y captura:",
               "  select email, left(encrypted_password, 4) as tipo_hash from auth.users;"]),
    "PU-06": ("Matriz de privilegios", "403 a quien no tiene permiso; el dato no cambia",
              ["calificaciones.tests.PermisosPorRolTests",
               "calificaciones.tests_mantenedor.AuditorSoloLecturaTests"],
              ["En el navegador entra como Auditor y abre /calificaciones/nueva/ (captura el 403)."]),
    "PI-01": ("Rollback si falla la bitácora", "No se guarda la calificación y se muestra error",
              [B + "FalloAuditoriaTests",
               "calificaciones.tests_mantenedor.IngresoManualTests.test_fallo_de_bitacora_muestra_mensaje_y_no_guarda"], []),
    "PI-02": ("Carga CSV válida", "Vista previa; actualiza por llave única; bitácora con origen CSV",
              ["cargas.tests_importacion.LoteValidoTests", B + "CrearModificarEliminarTests.test_origen_carga_masiva"],
              ["Entra como Analista > Carga masiva > sube pruebas/datos/csv_valido.csv (captura la vista previa).",
               "Presiona Confirmar carga (captura el resultado) y revisa la Bitácora como Auditor."]),
    "PF-01": ("Login y expiración de sesión", "Menú según rol; 'Credenciales inválidas'; sesión cerrada a los 15 min", [],
              ["Entra con cada rol y captura el menú.", "Prueba una clave errónea y captura el mensaje.",
               "Espera 15 minutos sin tocar, recarga y captura 'Sesión expirada'."]),
    "PF-02": ("Carga CSV inválida", "Importación cancelada con reporte de errores por fila", [],
              ["Entra como Analista > Carga masiva > sube pruebas/datos/csv_invalido.csv y captura los errores."]),
    "PF-03": ("Aislamiento por corredora", "El ID de otra corredora responde 403 y queda registrado", [],
              ["Necesita dos corredoras (A y B). Como Corredor de A, abre /calificaciones/<ID de B>/editar/.",
               "Captura el 403 y el evento ACCESO_DENEGADO en la Bitácora."]),
    "PF-04": ("Campos obligatorios y filtros", "Error sin crear el registro; el filtro muestra solo coincidencias", [],
              ["Nueva calificación sin ejercicio ni instrumento > Guardar (captura).",
               "Filtra por mercado y origen (captura)."]),
    "PR-01": ("Carga con varios usuarios", "p95 bajo 2000 ms y sin errores (umbral por confirmar)", [],
              ["Requiere k6 y el servidor encendido. Define las variables NUAM_RUT y NUAM_CLAVE y ejecuta:",
               "  k6 run pruebas/estres.js"]),
    "PS-01": ("Inyección SQL y script", "Se trata como texto y se muestra escapado",
              ["calificaciones.tests_seguridad.InyeccionEnFiltrosTests"],
              ["En el filtro de instrumento escribe  ' OR '1'='1  (captura).",
               "Guarda una calificación con instrumento <script>alert(1)</script> y captura que se ve como texto."]),
    "PS-02": ("Sesión y CSRF", "Redirige a Acceso o 403",
              ["calificaciones.tests.SinSesionTests", "calificaciones.tests.CierreDeSesionTests",
               "cargas.tests.PrevalidacionCSVTests.test_post_exige_csrf"],
              ["Cierra sesión y abre /calificaciones/ (captura la pantalla de Acceso)."]),
    "PS-03": ("Configuración, librerías y acceso directo a Supabase",
              "Sin advertencias críticas; sin vulnerabilidades altas; sin datos con la clave pública", [], []),
}


def correr(argumentos, entorno):
    print("\n> " + " ".join(["py", *argumentos]), flush=True)
    return subprocess.run([sys.executable, *argumentos], cwd=RAIZ, env=entorno).returncode


def correr_pruebas(pruebas, entorno):
    """Muestra cada prueba y el resumen; si algo falla, muestra la salida completa."""
    argumentos = ["manage.py", "test", *pruebas, "-v", "2"]
    print("\n> py " + " ".join(argumentos), flush=True)
    proceso = subprocess.run([sys.executable, *argumentos], cwd=RAIZ, env=entorno,
                             capture_output=True, text=True, encoding="utf-8", errors="replace")
    salida = proceso.stderr + proceso.stdout
    if proceso.returncode:
        print(salida)
    else:
        for linea in salida.splitlines():
            if linea.endswith("ok") and "test_" in linea or " ... ok" in linea:
                print("  " + linea)
            elif linea.startswith(("Ran ", "OK", "Found ")):
                print(linea)
    return proceso.returncode


def leer_env():
    valores = {}
    for linea in (RAIZ / ".env").read_text(encoding="utf-8").splitlines():
        clave, igual, valor = linea.partition("=")
        if igual and not clave.startswith("#"):
            valores[clave.strip()] = valor.strip()
    return valores


def acceso_anonimo():
    env = leer_env()
    clave = env["SUPABASE_KEY"]
    print("\n> API REST de Supabase con la clave pública")
    for tabla in ("usuario", "calificacion_tributaria", "bitacora_auditoria"):
        peticion = Request(f"{env['SUPABASE_URL'].rstrip('/')}/rest/v1/{tabla}?select=*&limit=1",
                           headers={"apikey": clave, "Authorization": f"Bearer {clave}"})
        try:
            with urlopen(peticion, timeout=20) as respuesta:
                print(f"  {tabla}: HTTP {respuesta.status}, respuesta {respuesta.read()[:80]!r}")
        except HTTPError as error:
            print(f"  {tabla}: HTTP {error.code} (acceso rechazado)")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    caso = sys.argv[1].upper() if len(sys.argv) > 1 else ""
    if caso == "TODOS":
        automaticos = [c for c, d in CASOS.items() if d[2] or c == "PS-03"]
        for numero, clave in enumerate(automaticos, 1):
            os.system("cls" if os.name == "nt" else "clear")
            ejecutar(clave)
            input(f"\n[{numero}/{len(automaticos)}] Saca la captura y presiona Enter...")
        return
    if caso not in CASOS:
        for clave, datos in CASOS.items():
            print(f"{clave}  {datos[0]}")
        return
    ejecutar(caso)


def ejecutar(caso):
    nombre, esperado, pruebas, pasos = CASOS[caso]
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=RAIZ,
                            capture_output=True, text=True).stdout.strip()
    print("=" * 70)
    print(f"{caso}  {nombre}")
    print(f"Esperado : {esperado}")
    print(f"Fecha    : {datetime.now():%d-%m-%Y %H:%M:%S}   Usuario: {getpass.getuser()}   Commit: {commit}")
    print("=" * 70, flush=True)

    entorno = {**os.environ, "DJANGO_SIN_ENV": "1", "DJANGO_DEBUG": "1", "PYTHONIOENCODING": "utf-8"}
    if pruebas:
        codigo = correr_pruebas(pruebas, entorno)
        print(f"\nRESULTADO AUTOMÁTICO {caso}: {'APRUEBA' if codigo == 0 else 'FALLA'}")
    if caso == "PS-03":
        produccion = {k: v for k, v in os.environ.items() if not k.startswith("DJANGO_")}
        produccion.update({"DJANGO_DEBUG": "0", "PYTHONIOENCODING": "utf-8"})
        correr(["manage.py", "check", "--deploy"], produccion)
        correr(["-m", "pip_audit", "-r", "requirements.txt"], entorno)
        acceso_anonimo()
    if pasos:
        print("\nPASOS MANUALES:")
        for paso in pasos:
            print("  " + paso)


if __name__ == "__main__":
    main()
