"""Pruebas de montos y cálculo de factores (RF-21, RF-22, RF-25, RF-26)."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase
from django.urls import reverse

from cargas import importacion

from .calculo import MENSAJE_SUMA_CERO, calcular_factores
from .models import BitacoraAuditoria, CalificacionTributaria, MontoCalificacion
from .sesion_pruebas import crear_usuario, iniciar_sesion
from .tests_mantenedor import BaseMantenedor, datos_formulario


class CalcularFactoresTests(SimpleTestCase):
    """Fórmula provisional D-04: factor (n+7) = monto n / suma de montos."""

    def test_factor_n_mas_7_es_monto_n_sobre_la_suma(self):
        factores = calcular_factores({1: Decimal("1"), 2: Decimal("2"), 3: Decimal("3"), 4: None})
        self.assertEqual(factores, {
            8: Decimal("0.16666667"), 9: Decimal("0.33333333"), 10: Decimal("0.50000000"),
        })

    def test_monto_29_alimenta_el_factor_36(self):
        self.assertEqual(calcular_factores({29: Decimal("10")}), {36: Decimal("1.00000000")})

    def test_redondea_a_8_decimales_con_round_half_up(self):
        # 1 / 200000000 = 0.000000005: half-up sube a 0.00000001 (half-even dejaría 0).
        factores = calcular_factores({1: Decimal("1"), 2: Decimal("199999999")})
        self.assertEqual(factores[8], Decimal("0.00000001"))
        self.assertEqual(factores[9], Decimal("1.00000000"))
        self.assertEqual(factores[8].as_tuple().exponent, -8)

    def test_suma_cero_da_error(self):
        for montos in ({}, {1: Decimal("0"), 2: None}, {1: Decimal("5"), 2: Decimal("-5")}):
            with self.subTest(montos=montos), self.assertRaisesMessage(ValidationError, MENSAJE_SUMA_CERO):
                calcular_factores(montos)

    def test_numero_de_monto_fuera_de_1_a_29(self):
        for numero in (0, 30, -1):
            with self.subTest(numero=numero), self.assertRaisesMessage(ValidationError, "entre 1 y 29"):
                calcular_factores({numero: Decimal("1")})


class MontosFormularioTests(BaseMantenedor):
    """RF-21: los 29 montos en el formulario de alta y edición."""

    def setUp(self):
        super().setUp()
        iniciar_sesion(self.client, self.admin)

    def test_alta_guarda_montos_con_coma_o_punto(self):
        respuesta = self.client.post(reverse("calificacion_nueva"), datos_formulario(
            corredora=self.corredora_a.pk, monto_1="1500,50", monto_29="20.25",
        ))
        self.assertRedirects(respuesta, f"{reverse('calificaciones')}?aviso=creada")
        calificacion = CalificacionTributaria.objects.get()
        self.assertEqual(
            dict(calificacion.montos.values_list("numero_monto", "valor")),
            {1: Decimal("1500.50"), 29: Decimal("20.25")},
        )
        # La bitácora guarda los montos en la instantánea.
        evento = BitacoraAuditoria.objects.get()
        self.assertEqual(evento.valor_nuevo["montos"], {"1": "1500.50", "29": "20.25"})

    def test_edicion_muestra_montos_y_vaciar_un_monto_lo_elimina(self):
        calificacion = self.crear(self.corredora_a)
        calificacion.guardar_con_factores({}, {1: Decimal("10"), 2: Decimal("20")}, usuario=self.admin)
        ruta = reverse("calificacion_editar", args=[calificacion.pk])
        formulario = self.client.get(ruta).context["formulario"]
        self.assertEqual(formulario["monto_2"].value(), Decimal("20.00"))
        self.assertContains(self.client.get(ruta), 'id="montos"')
        respuesta = self.client.post(ruta, datos_formulario(
            corredora=self.corredora_a.pk, rut_inversionista="11111111-1", factor_8="0.1", factor_9="",
            monto_1="10", monto_2="",
        ))
        self.assertRedirects(respuesta, f"{reverse('calificaciones')}?aviso=editada")
        self.assertEqual(list(calificacion.montos.values_list("numero_monto", flat=True)), [1])

    def test_monto_0_30_y_repetidos_se_rechazan(self):
        casos = (
            ({"monto_0": "5"}, "El número de monto 0 debe estar entre 1 y 29."),
            ({"monto_30": "5"}, "El número de monto 30 debe estar entre 1 y 29."),
            ({"monto_5": ["1", "2"]}, "El monto 5 está repetido."),
        )
        for extra, mensaje in casos:
            with self.subTest(extra=extra):
                respuesta = self.client.post(
                    reverse("calificacion_nueva"), datos_formulario(corredora=self.corredora_a.pk, **extra),
                )
                self.assertEqual(respuesta.status_code, 200)
                self.assertContains(respuesta, mensaje)
                self.assertFalse(CalificacionTributaria.objects.exists())
                self.assertFalse(MontoCalificacion.objects.exists())

    def test_monto_no_numerico_o_con_mas_de_2_decimales(self):
        # "1.234" ahora es mil doscientos treinta y cuatro (punto de miles); "1,234" y "1234.567" tienen 3 decimales.
        for valor in ("abc", "1,234", "1234.567"):
            with self.subTest(valor=valor):
                respuesta = self.client.post(
                    reverse("calificacion_nueva"), datos_formulario(corredora=self.corredora_a.pk, monto_3=valor),
                )
                self.assertEqual(respuesta.status_code, 200)
                self.assertTrue(respuesta.context["formulario"].errors.get("monto_3"))
                self.assertFalse(CalificacionTributaria.objects.exists())


class BotonCalcularTests(BaseMantenedor):
    """RF-22 y RF-25: Calcular rellena los factores sin guardar; al guardar se valida otra vez."""

    def setUp(self):
        super().setUp()
        self.analista = crear_usuario("ANALISTA")
        iniciar_sesion(self.client, self.analista)

    def calcular(self, ruta, **montos):
        datos = datos_formulario(corredora=self.corredora_a.pk, factor_8="", factor_9="", factor_37="0.5", **montos)
        datos["accion"] = "calcular"
        return self.client.post(ruta, datos)

    def test_calcular_rellena_factores_sin_guardar(self):
        respuesta = self.calcular(reverse("calificacion_nueva"), monto_1="1", monto_2="2", monto_3="3")
        self.assertEqual(respuesta.status_code, 200)
        formulario = respuesta.context["formulario"]
        self.assertFalse(formulario.is_bound)
        self.assertEqual(formulario["factor_8"].value(), "0.16666667")
        self.assertEqual(formulario["factor_9"].value(), "0.33333333")
        self.assertEqual(formulario["factor_10"].value(), "0.50000000")
        self.assertEqual(formulario["factor_11"].value(), "")  # monto 4 no ingresado
        self.assertEqual(formulario["factor_37"].value(), "0.5")  # no lo determina la fórmula
        self.assertEqual(formulario["monto_3"].value(), "3")
        self.assertContains(respuesta, "aún no se han guardado")
        self.assertContains(respuesta, 'value="0.16666667"')
        self.assertFalse(CalificacionTributaria.objects.exists())
        self.assertFalse(BitacoraAuditoria.objects.exists())

    def test_calcular_en_edicion_no_modifica_lo_guardado(self):
        calificacion = self.crear(self.corredora_a, {8: Decimal("0.2")})
        respuesta = self.calcular(reverse("calificacion_editar", args=[calificacion.pk]), monto_1="4", monto_2="4")
        self.assertEqual(respuesta.context["formulario"]["factor_8"].value(), "0.50000000")
        self.assertEqual(
            dict(calificacion.factores.values_list("numero_factor", "valor")), {8: Decimal("0.2")},
        )
        self.assertFalse(calificacion.montos.exists())
        self.assertEqual(BitacoraAuditoria.objects.count(), 1)  # solo la creación de self.crear

    def test_calcular_con_suma_cero_muestra_error(self):
        respuesta = self.calcular(reverse("calificacion_nueva"), monto_1="0")
        self.assertContains(respuesta, MENSAJE_SUMA_CERO)
        self.assertContains(respuesta, "No se calcularon los factores")
        self.assertFalse(CalificacionTributaria.objects.exists())

    def test_calcular_con_monto_invalido_no_calcula(self):
        respuesta = self.calcular(reverse("calificacion_nueva"), monto_1="abc", monto_30="1")
        self.assertContains(respuesta, "Monto 1:")
        self.assertContains(respuesta, "El número de monto 30 debe estar entre 1 y 29.")
        self.assertEqual(respuesta.context["formulario"]["factor_8"].value(), "")

    def test_calcular_advierte_si_los_factores_no_cumplen_y_guardar_los_rechaza(self):
        montos = {f"monto_{numero}": "1" for numero in range(1, 7)}
        # 6 x 0.16666667 = 1.00000002 > 1 en los factores 8 a 13.
        respuesta = self.calcular(reverse("calificacion_nueva"), **montos)
        self.assertContains(respuesta, "Los factores calculados no cumplen las reglas")
        self.assertContains(respuesta, "La suma de los factores tributarios del 8 al 16 no puede exceder el 100% (1.00)")
        factores = {f"factor_{numero}": "0.16666667" for numero in range(8, 14)}
        guardar = self.client.post(reverse("calificacion_nueva"), datos_formulario(
            corredora=self.corredora_a.pk, **montos, **factores,
        ))
        self.assertContains(guardar, "La suma de los factores tributarios del 8 al 16 no puede exceder el 100% (1.00)")
        self.assertFalse(CalificacionTributaria.objects.exists())

    def test_factores_editados_tras_calcular_se_validan_al_guardar(self):
        self.calcular(reverse("calificacion_nueva"), monto_1="1", monto_2="1")
        # El usuario cambia 0.5/0.5 por 0.6/0.6: suma > 1, se rechaza.
        rechazado = self.client.post(reverse("calificacion_nueva"), datos_formulario(
            corredora=self.corredora_a.pk, monto_1="1", monto_2="1", factor_8="0.6", factor_9="0.6",
            accion="guardar",
        ))
        self.assertContains(rechazado, "La suma de los factores tributarios del 8 al 16 no puede exceder el 100% (1.00)")
        self.assertFalse(CalificacionTributaria.objects.exists())
        # Con una edición válida se guarda lo editado y los montos.
        aceptado = self.client.post(reverse("calificacion_nueva"), datos_formulario(
            corredora=self.corredora_a.pk, monto_1="1", monto_2="1", factor_8="0.4", factor_9="0,5",
            accion="guardar",
        ))
        self.assertRedirects(aceptado, f"{reverse('calificaciones')}?aviso=creada")
        calificacion = CalificacionTributaria.objects.get()
        self.assertEqual(
            dict(calificacion.factores.values_list("numero_factor", "valor")),
            {8: Decimal("0.4"), 9: Decimal("0.5")},
        )
        self.assertEqual(calificacion.montos.count(), 2)

    def test_corredor_no_ve_ni_puede_usar_calcular(self):
        iniciar_sesion(self.client, self.corredor_a)
        ruta = reverse("calificacion_nueva")
        self.assertNotContains(self.client.get(ruta), "Calcular factores")
        self.assertContains(self.client.get(ruta), "Monto 29")
        datos = datos_formulario(monto_1="1", accion="calcular")
        with self.assertLogs("calificaciones.permisos", "WARNING"):
            respuesta = self.client.post(ruta, datos)
        self.assertEqual(respuesta.status_code, 403)
        self.assertTrue(BitacoraAuditoria.objects.filter(accion="ACCESO_DENEGADO").exists())

    def test_admin_y_analista_ven_calcular(self):
        for usuario in (self.admin, self.analista):
            iniciar_sesion(self.client, usuario)
            with self.subTest(rol=usuario.rol):
                self.assertContains(self.client.get(reverse("calificacion_nueva")), "Calcular factores")


class MismasReglasManualYCsvTests(BaseMantenedor):
    """RF-26: el ingreso manual y la carga CSV pasan por las mismas validaciones."""

    ENCABEZADO = "Ejercicio;Mercado;Instrumento;Secuencia;RUT inversionista;Factor 8;Factor 9\n"

    def csv(self, factor_8, factor_9):
        return (self.ENCABEZADO + f"2025;ACN;INST-1;1;12.345.678-5;{factor_8};{factor_9}\n").encode()

    def manual(self, factor_8, factor_9):
        return self.client.post(reverse("calificacion_nueva"), datos_formulario(
            corredora=self.corredora_a.pk, mercado="Santiago", factor_8=factor_8, factor_9=factor_9,
        ))

    def test_mismo_resultado_para_los_mismos_factores(self):
        iniciar_sesion(self.client, self.admin)
        casos = (
            ("0.6", "0.6", False),       # suma > 1 (RF-24)
            ("1.5", "0", False),         # fuera de 0..1 (RF-23)
            ("0.123456789", "0", False), # más de 8 decimales
            ("0,5", "0.5", True),        # suma exactamente 1, coma o punto
        )
        for factor_8, factor_9, valido in casos:
            with self.subTest(factor_8=factor_8, factor_9=factor_9):
                analisis = importacion.analizar_lote(self.csv(factor_8, factor_9), self.corredora_a.pk)
                respuesta = self.manual(factor_8, factor_9)
                self.assertEqual(not analisis.tiene_errores, valido)
                self.assertEqual(respuesta.status_code == 302, valido)
                CalificacionTributaria.objects.all().delete()

    def test_suma_mayor_a_100_da_el_mismo_mensaje(self):
        iniciar_sesion(self.client, self.admin)
        analisis = importacion.analizar_lote(self.csv("0.6", "0.6"), self.corredora_a.pk)
        mensaje = "La suma de los factores tributarios del 8 al 16 no puede exceder el 100% (1.00)"
        self.assertTrue(any(mensaje in error.mensaje for error in analisis.errores))
        self.assertContains(self.manual("0.6", "0.6"), mensaje)
