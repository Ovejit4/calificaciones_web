"""Segunda auditoría: M1 (estado), D5 (bitácora legible), D6 (respaldos),
P3 (grilla de factores) y la migración 0009."""
import csv
import importlib
import io
import os
from decimal import Decimal
from unittest import mock

from django.core import mail
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from cargas.almacenamiento import ErrorAlmacenamiento

from . import auditoria, bitacora_legible, respaldos
from .models import BitacoraAuditoria, CalificacionTributaria, Corredora, Respaldo
from .sesion_pruebas import crear_usuario, iniciar_sesion


def nueva_calificacion(corredora, **campos):
    datos = {
        "corredora": corredora, "ejercicio": 2025, "mercado": "Santiago", "instrumento": "FALABELLA",
        "secuencia": 1, "origen": "CORREDOR", "estado": "PENDIENTE", "rut_inversionista": "11111111-1",
    }
    datos.update(campos)
    return CalificacionTributaria(**datos)


class EstadoCalificacionTests(TestCase):
    """M1: la base rechaza estados fuera de PENDIENTE, EN_REVISION y DECLARADO."""

    def setUp(self):
        self.usuario = crear_usuario("ANALISTA")

    def test_estados_validos(self):
        for secuencia, estado in enumerate(("PENDIENTE", "EN_REVISION", "DECLARADO"), start=1):
            nueva_calificacion(self.usuario.corredora, secuencia=secuencia, estado=estado).save()
        self.assertEqual(CalificacionTributaria.objects.count(), 3)

    def test_estado_desconocido_se_rechaza(self):
        for estado in ("VIGENTE", "", "pendiente"):
            with self.subTest(estado=estado), self.assertRaises(IntegrityError), transaction.atomic():
                nueva_calificacion(self.usuario.corredora, estado=estado).save()
        self.assertFalse(CalificacionTributaria.objects.exists())


class BitacoraLegibleTests(TestCase):
    """D5 (image28): descripción por evento y resumen de cambios."""

    def setUp(self):
        self.admin = crear_usuario("ADMIN")

    def evento(self, accion, anterior=None, nuevo=None, origen=auditoria.ORIGEN_MANUAL):
        return auditoria.registrar_evento(self.admin, accion, origen, anterior=anterior, nuevo=nuevo)

    def test_modificar_un_factor(self):
        calificacion = nueva_calificacion(self.admin.corredora)
        calificacion.guardar_con_factores({8: Decimal("0.1"), 9: Decimal("0.095")}, usuario=self.admin)
        calificacion.guardar_con_factores({9: Decimal("0.098")}, usuario=self.admin)
        evento = BitacoraAuditoria.objects.get(accion=auditoria.MODIFICAR)
        self.assertEqual(bitacora_legible.describir(evento), "Modificar factor 9")
        self.assertEqual(
            bitacora_legible.resumir_cambios(evento.valor_anterior, evento.valor_nuevo),
            "Factor 9: 0,0950 → 0,0980",
        )
        crear = BitacoraAuditoria.objects.get(accion=auditoria.CREAR)
        self.assertEqual(bitacora_legible.describir(crear), "Crear calificación")
        self.assertEqual(bitacora_legible.resumir_cambios(crear.valor_anterior, crear.valor_nuevo), "")

    def test_maximo_tres_cambios_y_resto(self):
        anterior = {"estado": "PENDIENTE", "factores": {"8": "0.1", "9": "0.2"}, "montos": {"1": "100.00"}}
        nuevo = {"estado": "DECLARADO", "factores": {"8": "0.15", "10": "0.3"}, "montos": {"1": "1250000.50"}}
        lineas = bitacora_legible.lista_cambios(anterior, nuevo)
        self.assertEqual(lineas, [
            "Estado: Pendiente → Declarado",
            "Factor 8: 0,1000 → 0,1500",
            "Factor 9: 0,2000 → —",
            "+2 cambios",
        ])
        self.assertEqual(
            bitacora_legible.lista_cambios(anterior, nuevo, maximo=4)[-1], "+1 cambio",
        )
        self.assertEqual(bitacora_legible.cambios(anterior, nuevo)[0],
                         {"campo": "Estado", "anterior": "Pendiente", "nuevo": "Declarado"})
        self.assertEqual(bitacora_legible.cambios(anterior, nuevo)[-1],
                         {"campo": "", "anterior": "…", "nuevo": "+2 cambios"})
        self.assertEqual(bitacora_legible.lista_cambios(anterior, nuevo, maximo=10)[-1], "Monto 1: 100 → 1.250.000,50")
        evento = self.evento(auditoria.MODIFICAR, anterior, nuevo)
        self.assertEqual(bitacora_legible.describir(evento), "Modificar calificación")

    def test_descripciones_por_accion(self):
        casos = [
            (auditoria.CARGA_MASIVA, None, {"archivo_id": 1}, "Carga masiva CSV"),
            (auditoria.ACCESO_DENEGADO, None, {"pagina": "usuarios"}, "Acceso denegado"),
            (auditoria.BLOQUEO, None, {"usuario_id": 1}, "Bloqueo de usuario"),
            (auditoria.ELIMINAR, {"id": 1}, None, "Eliminar calificación"),
            (auditoria.GENERAR_REPORTE, None, {"tipo": "DJ1949"}, "Exportar DJ 1949"),
            (auditoria.VALIDAR_ALERTA, {"estado": "ABIERTA"}, {"estado": "CORREGIDA"}, "Corregir alerta"),
            (auditoria.RESPALDO_FALLIDO, None, {"estado": "FALLIDO"}, "Respaldo fallido"),
            ("ACCION_NUEVA", None, None, "Accion nueva"),
        ]
        for accion, anterior, nuevo, texto in casos:
            with self.subTest(accion=accion):
                self.assertEqual(bitacora_legible.describir(self.evento(accion, anterior, nuevo)), texto)

    def test_cambio_de_rol_legible(self):
        evento = self.evento(
            auditoria.CAMBIO_ROL, {"usuario_id": 5, "rol": "CORREDOR"}, {"usuario_id": 5, "rol": "ANALISTA"},
        )
        self.assertEqual(bitacora_legible.describir(evento), "Cambio de rol")
        self.assertEqual(
            bitacora_legible.resumir_cambios(evento.valor_anterior, evento.valor_nuevo), "Rol: Corredor → Analista",
        )

    def test_pantalla_y_exportacion(self):
        self.evento(auditoria.CAMBIO_ROL, {"usuario_id": 5, "rol": "CORREDOR"}, {"usuario_id": 5, "rol": "ANALISTA"})
        iniciar_sesion(self.client, self.admin)
        evento = self.client.get(reverse("bitacora")).context["pagina"][0]
        self.assertEqual(evento.descripcion, "Cambio de rol")
        self.assertEqual(evento.cambios, [{"campo": "Rol", "anterior": "Corredor", "nuevo": "Analista"}])
        self.assertEqual(evento.cambios_texto, "Rol: Corredor → Analista")
        pantalla = self.client.get(reverse("bitacora"))
        self.assertContains(pantalla, "Cambio de rol")
        self.assertContains(pantalla, "Corredor</li>")
        self.assertContains(pantalla, "Analista</li>")
        contenido = self.client.get(reverse("bitacora_exportar")).content.decode("utf-8-sig")
        fila = next(csv.DictReader(io.StringIO(contenido)))
        self.assertEqual(fila["descripcion"], "Cambio de rol")
        self.assertEqual(fila["valor_anterior"], '{"rol": "CORREDOR", "usuario_id": 5}')


class EtiquetaRespaldoTests(TestCase):
    """D6: etiquetas del informe 4.7 / 4.9 sin cambiar los valores guardados."""

    def setUp(self):
        self.admin = crear_usuario("ADMIN")
        parche = mock.patch(
            "calificaciones.respaldos.almacenamiento.guardar_archivo",
            side_effect=ErrorAlmacenamiento("No se pudo guardar el archivo en el almacenamiento."),
        )
        self.guardar = parche.start()
        self.addCleanup(parche.stop)
        parche_clave = mock.patch.object(respaldos, "clave_respaldo", return_value=b"0" * 32)
        parche_clave.start()
        self.addCleanup(parche_clave.stop)
        parche_aes = mock.patch.object(respaldos, "_aesgcm")
        parche_aes.start()
        self.addCleanup(parche_aes.stop)
        parche_cifrar = mock.patch.object(respaldos, "cifrar", return_value=b"cifrado")
        parche_cifrar.start()
        self.addCleanup(parche_cifrar.stop)

    def test_etiquetas(self):
        self.assertEqual(Respaldo(estado="COMPLETADO").etiqueta_estado, "Correcto")
        self.assertEqual(Respaldo(estado="EN_CURSO").etiqueta_estado, "En curso")
        self.assertEqual(Respaldo(estado="FALLIDO").etiqueta_estado, "Falló")
        self.assertEqual(
            Respaldo(estado="FALLIDO", soporte_notificado=True).etiqueta_estado, "Falló · soporte notificado",
        )
        self.assertEqual(dict(Respaldo.ESTADOS)["COMPLETADO"], "Correcto")

    def test_fallo_con_correo_enviado_queda_notificado(self):
        with mock.patch.dict(os.environ, {"SOPORTE_EMAIL": "soporte@nuam.cl"}):
            respaldo = respaldos.ejecutar_respaldo("MANUAL", usuario=self.admin)
        self.assertEqual(len(mail.outbox), 1)
        respaldo.refresh_from_db()
        self.assertEqual((respaldo.estado, respaldo.soporte_notificado), ("FALLIDO", True))
        self.assertEqual(respaldo.etiqueta_estado, "Falló · soporte notificado")

    def test_fallo_sin_correo_solo_dice_fallo(self):
        with mock.patch("calificaciones.respaldos.send_mail", side_effect=OSError("smtp caído")), \
                self.assertLogs("calificaciones.respaldos", "ERROR"):
            respaldo = respaldos.ejecutar_respaldo("MANUAL", usuario=self.admin)
        respaldo.refresh_from_db()
        self.assertFalse(respaldo.soporte_notificado)
        self.assertEqual(respaldo.etiqueta_estado, "Falló")

    def test_reintento_reinicia_la_marca(self):
        with mock.patch.dict(os.environ, {"SOPORTE_EMAIL": "soporte@nuam.cl"}):
            respaldo = respaldos.ejecutar_respaldo("MANUAL", usuario=self.admin)
        self.guardar.side_effect = None
        self.guardar.return_value = "respaldos/x"
        with mock.patch.object(respaldos, "generar_contenido", return_value=b"{}"):
            respaldos.ejecutar_respaldo("MANUAL", usuario=self.admin, respaldo=respaldo)
        respaldo.refresh_from_db()
        self.assertEqual((respaldo.estado, respaldo.soporte_notificado), ("COMPLETADO", False))
        self.assertEqual(respaldo.etiqueta_estado, "Correcto")


class GrillaFactoresTests(TestCase):
    """P3 (HU-01, image20): factor 8, factor 9, Σ 8–16 y factores 8 a 37 por fila."""

    def setUp(self):
        self.admin = crear_usuario("ADMIN")
        iniciar_sesion(self.client, self.admin)

    def test_anota_factores_sin_consultas_por_fila(self):
        primera = nueva_calificacion(self.admin.corredora, secuencia=1)
        primera.guardar_con_factores(
            {8: Decimal("0.1"), 9: Decimal("0.2"), 16: Decimal("0.05"), 20: Decimal("0.9")}, usuario=self.admin,
        )
        segunda = nueva_calificacion(self.admin.corredora, secuencia=2)
        segunda.guardar_con_factores({30: Decimal("0.4")}, usuario=self.admin)
        self.client.get(reverse("calificaciones"))  # calienta la sesión y el menú
        with CaptureQueriesContext(connection) as con_dos:
            respuesta = self.client.get(reverse("calificaciones"))
        filas = {fila.secuencia: fila for fila in respuesta.context["registros"]}
        fila = filas[1]
        self.assertEqual((fila.factor_8, fila.factor_9), (Decimal("0.1"), Decimal("0.2")))
        self.assertEqual(fila.suma_8_16, Decimal("0.35"))
        self.assertEqual([numero for numero, _ in fila.factores_detalle], list(range(8, 38)))
        detalle = dict(fila.factores_detalle)
        self.assertEqual((detalle[20], detalle[37]), (Decimal("0.9"), None))
        self.assertEqual((filas[2].factor_8, filas[2].suma_8_16, dict(filas[2].factores_detalle)[30]),
                         (None, None, Decimal("0.4")))

        for secuencia in range(3, 8):
            nueva_calificacion(self.admin.corredora, secuencia=secuencia).guardar_con_factores(
                {8: Decimal("0.1")}, usuario=self.admin,
            )
        with CaptureQueriesContext(connection) as con_siete:
            self.client.get(reverse("calificaciones"))
        self.assertEqual(len(con_siete.captured_queries), len(con_dos.captured_queries))


class Migracion0009Tests(TestCase):
    """0009: en SQLite solo agrega columna, etiquetas y restricción; el SQL de
    Supabase es idempotente y se prueba con un cursor simulado."""

    def setUp(self):
        self.migracion = importlib.import_module("calificaciones.migrations.0009_estado_calificacion_y_supabase")

    def cursor(self, respuestas):
        """Cursor falso: devuelve respuestas en orden y guarda el SQL ejecutado."""
        cursor = mock.MagicMock()
        cursor.ejecutados = []
        cola = list(respuestas)

        def execute(sql, params=None):
            cursor.ejecutados.append(sql)
            cursor.actual = cola.pop(0) if cola and not sql.startswith(("ALTER", "UPDATE")) else None

        cursor.execute.side_effect = execute
        cursor.fetchone.side_effect = lambda: cursor.actual
        cursor.fetchall.side_effect = lambda: cursor.actual
        return cursor

    def test_fk_no_action_se_recrea_con_restrict(self):
        cursor = self.cursor([(True,), [("fk_usuario_auth", "a")], (True,)])
        self.migracion._fk_restrict(cursor)
        self.assertIn('ALTER TABLE public.usuario DROP CONSTRAINT "fk_usuario_auth"', cursor.ejecutados)
        self.assertIn(self.migracion.SQL_FK_AUTH, cursor.ejecutados)
        self.assertIn("ON DELETE RESTRICT", self.migracion.SQL_FK_AUTH)

    def test_fk_restrict_o_inexistente_no_cambia(self):
        for existentes in ([("fk_usuario_auth", "r")], []):
            with self.subTest(existentes=existentes):
                cursor = self.cursor([(True,), existentes])
                self.migracion._fk_restrict(cursor)
                self.assertFalse(any(sql.startswith("ALTER") for sql in cursor.ejecutados))

    def test_mime_xlsx_se_agrega_sin_quitar_los_existentes(self):
        cursor = self.cursor([(True,), (["text/csv"],), (True,)])
        self.migracion._mime_xlsx_en_bucket(cursor)
        self.assertIn("array_append", cursor.ejecutados[-1])
        for lista in (None, ["text/csv", self.migracion.MIME_XLSX]):
            with self.subTest(lista=lista):
                cursor = self.cursor([(True,), (lista,)])
                self.migracion._mime_xlsx_en_bucket(cursor)
                self.assertFalse(any(sql.startswith("UPDATE") for sql in cursor.ejecutados))

    def test_sin_tabla_de_buckets_no_hace_nada(self):
        cursor = self.cursor([(False,)])
        self.migracion._mime_xlsx_en_bucket(cursor)
        self.assertEqual(len(cursor.ejecutados), 1)


class SeparadorMilesTests(TestCase):
    """Montos con punto de miles; los factores siguen con coma o punto decimal."""

    def test_montos(self):
        from .forms import CampoDecimalConComa

        campo = CampoDecimalConComa(required=False, max_digits=18, decimal_places=2, miles=True)
        casos = {
            "1.250.000": Decimal("1250000"), "1.250.000,50": Decimal("1250000.50"), "1250000": Decimal("1250000"),
            "1250,5": Decimal("1250.5"), "1250.5": Decimal("1250.5"), "1.250": Decimal("1250"),
            "-1.000": Decimal("-1000"), " 12.345,67 ": Decimal("12345.67"),
        }
        for texto, esperado in casos.items():
            with self.subTest(texto=texto):
                self.assertEqual(campo.clean(texto), esperado)

    def test_factores_sin_miles(self):
        from .forms import CampoDecimalConComa

        campo = CampoDecimalConComa(required=False, max_digits=9, decimal_places=8, min_value=0, max_value=1)
        self.assertEqual(campo.clean("0.152"), Decimal("0.152"))
        self.assertEqual(campo.clean("0,152"), Decimal("0.152"))
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            campo.clean("1.250")  # para un factor es 1,25: fuera de rango

    def test_formulario_guarda_monto_con_miles(self):
        admin = crear_usuario("ADMIN")
        iniciar_sesion(self.client, admin)
        respuesta = self.client.post(reverse("calificacion_nueva"), {
            "ejercicio": "2025", "mercado": "Santiago", "instrumento": "FALABELLA", "secuencia": "1",
            "origen": "CORREDOR", "estado": "PENDIENTE", "rut_inversionista": "12.345.678-5",
            "corredora": admin.corredora.pk, "factor_8": "0,15", "monto_1": "1.250.000",
        })
        self.assertEqual(respuesta.status_code, 302)
        calificacion = CalificacionTributaria.objects.get()
        self.assertEqual(calificacion.montos.get(numero_monto=1).valor, Decimal("1250000"))
        self.assertEqual(calificacion.factores.get(numero_factor=8).valor, Decimal("0.15"))
