"""Consulta, filtros y exportación de la bitácora (RF-39, RF-40)."""
import csv
import io
from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.urls import reverse

from . import auditoria
from .models import BitacoraAuditoria
from .sesion_pruebas import crear_usuario, iniciar_sesion
from .vistas_bitacora import MENSAJE_RANGO, POR_PAGINA

SANTIAGO = ZoneInfo("America/Santiago")


def evento_en(fecha, usuario, accion, **datos):
    """Crea un evento con fecha fija (auto_now_add usa timezone.now)."""
    with mock.patch("django.utils.timezone.now", return_value=fecha):
        return auditoria.registrar_evento(usuario, accion, auditoria.ORIGEN_MANUAL, **datos)


class BitacoraConsultaTests(TestCase):
    def setUp(self):
        self.auditor = iniciar_sesion(self.client, crear_usuario("AUDITOR", nombre="Ana Auditora"))
        self.bruno = crear_usuario("ANALISTA", nombre="Bruno Analista")
        # Bordes del día en hora de Santiago: 00:00 y 23:59 del 4 de abril.
        self.e1 = evento_en(datetime(2026, 4, 3, 10, tzinfo=SANTIAGO), self.bruno, auditoria.CREAR, calificacion_id=1)
        self.e2 = evento_en(datetime(2026, 4, 4, 0, 0, tzinfo=SANTIAGO), self.bruno, auditoria.MODIFICAR,
                            calificacion_id=1, anterior={"estado": "PENDIENTE"}, nuevo={"estado": "DECLARADO"})
        self.e3 = evento_en(datetime(2026, 4, 4, 23, 59, tzinfo=SANTIAGO), self.bruno, auditoria.CARGA_MASIVA)
        self.e4 = evento_en(datetime(2026, 4, 5, 9, tzinfo=SANTIAGO), self.auditor, auditoria.ELIMINAR, calificacion_id=2)

    def ids(self, **filtros):
        respuesta = self.client.get(reverse("bitacora"), filtros)
        self.assertEqual(respuesta.status_code, 200)
        return {evento.pk for evento in respuesta.context["pagina"]}

    def test_rango_de_fechas_inclusivo(self):
        self.assertEqual(self.ids(desde="2026-04-04", hasta="2026-04-04"), {self.e2.pk, self.e3.pk})
        self.assertEqual(self.ids(desde="2026-04-04"), {self.e2.pk, self.e3.pk, self.e4.pk})
        self.assertEqual(self.ids(hasta="2026-04-03"), {self.e1.pk})

    def test_bordes_del_dia_hasta_en_pantalla_y_csv(self):
        # 23:59:59 del día "hasta" entra; 00:00:00 del día siguiente no.
        ultimo = evento_en(datetime(2026, 4, 4, 23, 59, 59, tzinfo=SANTIAGO), self.bruno, auditoria.CREAR)
        siguiente = evento_en(datetime(2026, 4, 5, 0, 0, 0, tzinfo=SANTIAGO), self.bruno, auditoria.CREAR)
        en_pantalla = self.ids(desde="2026-04-04", hasta="2026-04-04")
        self.assertEqual(en_pantalla, {self.e2.pk, self.e3.pk, ultimo.pk})
        self.assertNotIn(siguiente.pk, en_pantalla)
        self.assertIn(siguiente.pk, self.ids(desde="2026-04-05"))
        respuesta = self.client.get(reverse("bitacora_exportar"), {"desde": "2026-04-04", "hasta": "2026-04-04"})
        filas = csv.DictReader(io.StringIO(respuesta.content.decode("utf-8-sig")))
        self.assertEqual({int(fila["id"]) for fila in filas}, {self.e2.pk, self.e3.pk, ultimo.pk})

    def test_dia_sin_hora_00_por_cambio_de_horario(self):
        # 06-09-2026: en Santiago se salta de 00:00 a 01:00 (-04 a -03).
        antes = evento_en(datetime(2026, 9, 5, 23, 59, 59, tzinfo=SANTIAGO), self.bruno, auditoria.CREAR)
        primero = evento_en(datetime.fromisoformat("2026-09-06T01:00:00-03:00"), self.bruno, auditoria.CREAR)
        self.assertEqual(self.ids(desde="2026-09-06", hasta="2026-09-06"), {primero.pk})
        self.assertEqual(self.ids(desde="2026-09-05", hasta="2026-09-05"), {antes.pk})

    def test_fecha_final_anterior_a_la_inicial(self):
        respuesta = self.client.get(reverse("bitacora"), {"desde": "2026-04-05", "hasta": "2026-04-04"})
        self.assertContains(respuesta, MENSAJE_RANGO)
        self.assertIsNone(respuesta.context["pagina"])
        exportar = self.client.get(reverse("bitacora_exportar"), {"desde": "2026-04-05", "hasta": "2026-04-04"})
        self.assertEqual(exportar.status_code, 400)
        self.assertContains(exportar, MENSAJE_RANGO, status_code=400)

    def test_filtra_por_accion_y_por_nombre_o_id_de_usuario(self):
        self.assertEqual(self.ids(accion=auditoria.CARGA_MASIVA), {self.e3.pk})
        self.assertEqual(self.ids(usuario="bruno"), {self.e1.pk, self.e2.pk, self.e3.pk})
        self.assertEqual(self.ids(usuario=str(self.auditor.pk)), {self.e4.pk})
        self.assertEqual(self.ids(usuario="bruno", accion=auditoria.CREAR), {self.e1.pk})

    def test_resumen_por_accion_del_resultado_filtrado(self):
        respuesta = self.client.get(reverse("bitacora"), {"usuario": "bruno"})
        resumen = {fila["accion"]: fila["total"] for fila in respuesta.context["resumen"]}
        self.assertEqual(resumen, {auditoria.CREAR: 1, auditoria.MODIFICAR: 1, auditoria.CARGA_MASIVA: 1})
        self.assertContains(respuesta, "Resumen por acción")
        self.assertContains(respuesta, f'href="{reverse("bitacora_exportar")}?usuario=bruno"')

    def test_exportacion_csv_respeta_los_filtros_y_lleva_json(self):
        respuesta = self.client.get(reverse("bitacora_exportar"), {
            "desde": "2026-04-04", "hasta": "2026-04-04", "usuario": "bruno",
        })
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("attachment;", respuesta["Content-Disposition"])
        filas = list(csv.DictReader(io.StringIO(respuesta.content.decode("utf-8-sig"))))
        self.assertEqual({int(fila["id"]) for fila in filas}, {self.e2.pk, self.e3.pk})
        modificar = next(fila for fila in filas if fila["accion"] == auditoria.MODIFICAR)
        self.assertEqual(modificar["valor_anterior"], '{"estado": "PENDIENTE"}')
        self.assertEqual(modificar["valor_nuevo"], '{"estado": "DECLARADO"}')
        self.assertEqual(modificar["usuario"], "Bruno Analista")
        self.assertTrue(modificar["fecha_hora"].startswith("2026-04-04T00:00:00"))

    def test_csv_neutraliza_formulas(self):
        malicioso = crear_usuario("ANALISTA", nombre="=HYPERLINK(1)")
        evento_en(datetime(2026, 4, 6, tzinfo=SANTIAGO), malicioso, auditoria.CREAR)
        respuesta = self.client.get(reverse("bitacora_exportar"), {"desde": "2026-04-06"})
        [fila] = csv.DictReader(io.StringIO(respuesta.content.decode("utf-8-sig")))
        self.assertEqual(fila["usuario"], "'=HYPERLINK(1)")

    def test_paginacion_de_50(self):
        for _ in range(POR_PAGINA + 3):
            auditoria.registrar_evento(self.bruno, auditoria.CREAR, auditoria.ORIGEN_MANUAL)
        primera = self.client.get(reverse("bitacora"), {"accion": auditoria.CREAR})
        self.assertEqual(len(primera.context["pagina"].object_list), POR_PAGINA)
        self.assertContains(primera, f"?accion={auditoria.CREAR}&amp;pagina=2")
        segunda = self.client.get(reverse("bitacora"), {"accion": auditoria.CREAR, "pagina": 2})
        self.assertEqual(len(segunda.context["pagina"].object_list), 4)

    def test_solo_lectura(self):
        self.assertEqual(self.client.post(reverse("bitacora")).status_code, 405)
        self.assertEqual(self.client.post(reverse("bitacora_exportar")).status_code, 405)


class BitacoraPermisosTests(TestCase):
    def test_admin_y_auditor_entran_analista_y_corredor_reciben_403(self):
        for rol, esperado in (("ADMIN", 200), ("AUDITOR", 200), ("ANALISTA", 403), ("CORREDOR", 403)):
            iniciar_sesion(self.client, crear_usuario(rol))
            for ruta in ("bitacora", "bitacora_exportar"):
                with self.subTest(rol=rol, ruta=ruta):
                    self.assertEqual(self.client.get(reverse(ruta)).status_code, esperado)
        self.assertTrue(BitacoraAuditoria.objects.filter(accion=auditoria.ACCESO_DENEGADO).exists())
