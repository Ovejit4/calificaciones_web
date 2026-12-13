"""Pruebas de presentación (formato es-CL, permisos por rol y planilla del Corredor)."""
from decimal import Decimal
from unittest import mock

from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from calificaciones import permisos
from calificaciones.models import CalificacionTributaria
from calificaciones.sesion_pruebas import crear_usuario, iniciar_sesion
from portal.templatetags.presentacion import factor_cl, monto_cl, permisos_por_rol


class FormatoNumerosTests(SimpleTestCase):
    def test_factor_con_coma_y_entre_4_y_8_decimales(self):
        self.assertEqual(factor_cl(Decimal("0.15200000")), "0,1520")
        self.assertEqual(factor_cl(Decimal("0.16666667")), "0,16666667")
        self.assertEqual(factor_cl("0.2"), "0,2000")
        self.assertEqual(factor_cl(Decimal("1")), "1,0000")
        self.assertEqual(factor_cl(None), None)
        self.assertEqual(factor_cl("abc"), "abc")

    def test_monto_con_punto_de_miles(self):
        self.assertEqual(monto_cl(Decimal("1250000.00")), "1.250.000")
        self.assertEqual(monto_cl(Decimal("830400.50")), "830.400,5")
        self.assertEqual(monto_cl(0), "0")
        self.assertEqual(monto_cl(Decimal("-1500")), "-1.500")


class PermisosPorRolTests(SimpleTestCase):
    def test_matriz_sale_de_permisos(self):
        matriz = permisos_por_rol()
        self.assertEqual([clave for clave, _ in matriz["roles"]], ["ADMIN", "ANALISTA", "CORREDOR", "AUDITOR"])
        filas = {fila["accion"]: fila["celdas"] for fila in matriz["filas"]}
        self.assertEqual([c["permitido"] for c in filas["Bitácora"]], [True, False, False, True])
        self.assertEqual([c["permitido"] for c in filas["Carga masiva CSV"]], [True, True, False, False])
        self.assertEqual(filas["Consultar calificaciones"][2]["nota"], "solo las suyas")

    def test_matriz_refleja_cambios_en_permisos(self):
        # P3: la tabla no está escrita a mano; si cambia PERMISOS, cambia la tabla.
        with mock.patch.dict(permisos.PERMISOS, {"bitacora": {"ADMIN"}, "respaldos": set()}):
            filas = {fila["accion"]: fila["celdas"] for fila in permisos_por_rol()["filas"]}
        self.assertEqual([c["permitido"] for c in filas["Bitácora"]], [True, False, False, False])
        self.assertEqual([c["permitido"] for c in filas["Usuarios, roles y respaldos"]], [False] * 4)


class PantallasTests(TestCase):
    def setUp(self):
        self.admin = crear_usuario("ADMIN")

    def crear(self, propietario=None, **factores):
        calificacion = CalificacionTributaria(
            corredora=self.admin.corredora, ejercicio=2025, mercado="Santiago", instrumento="SQM-B",
            secuencia=1001, origen="CORREDOR", estado="PENDIENTE", rut_inversionista="11111111-1",
            propietario=propietario,
        )
        return calificacion.guardar_con_factores(
            {int(numero.split("_")[1]): valor for numero, valor in factores.items()}, usuario=self.admin,
        )

    def test_usuarios_muestra_permisos_por_rol_accesibles(self):
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.get(reverse("usuarios"))
        self.assertContains(respuesta, "Permisos por rol")
        self.assertContains(respuesta, '<span class="visually-hidden">Sí</span>')
        self.assertContains(respuesta, '<span class="visually-hidden">No</span>')

    def test_calificaciones_columnas_del_informe_y_coma_decimal(self):
        self.crear(factor_8=Decimal("0.152"))
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.get(reverse("calificaciones"))
        self.assertContains(respuesta, "Σ 8–16")
        self.assertNotContains(respuesta, '<th scope="col">Fuente</th>')
        self.assertContains(respuesta, "0,1520")

    def test_corredor_ve_factores_de_solo_lectura(self):
        corredor = crear_usuario("CORREDOR", corredora=self.admin.corredora)
        calificacion = self.crear(factor_8=Decimal("0.152"), propietario=corredor)
        iniciar_sesion(self.client, corredor)
        respuesta = self.client.get(reverse("calificacion_editar", args=[calificacion.pk]))
        self.assertContains(respuesta, "Factores: solo lectura (los define el Analista)")
        self.assertContains(respuesta, ">Montos y factores</h2>")
        self.assertNotContains(respuesta, "Los factores 8 a 37 van entre 0 y 1")

    def test_analista_ve_planilla_editable_y_boton_guardar_controlable(self):
        analista = crear_usuario("ANALISTA")
        iniciar_sesion(self.client, analista)
        respuesta = self.client.get(reverse("calificacion_nueva"))
        self.assertContains(respuesta, "Montos y factores (editables antes de guardar)")
        self.assertNotContains(respuesta, "Factores: solo lectura")
        self.assertContains(respuesta, "data-guardar")
