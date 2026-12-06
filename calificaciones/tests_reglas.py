"""Pruebas unitarias de las reglas de negocio del modelo (plan de pruebas PU-01..PU-03)."""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from .models import (
    CalificacionTributaria,
    Corredora,
    FactorCalificacion,
    MontoCalificacion,
    validar_suma_factores,
)
from .sesion_pruebas import crear_usuario
from .validadores import normalizar_rut, validar_factores, validar_rut


def crear_corredora(rut="76086428-5"):
    return Corredora.objects.create(rut=rut, razon_social="Corredora Prueba", mercado="ACN")


def datos_calificacion(corredora, **extra):
    datos = {
        "corredora": corredora,
        "ejercicio": 2025,
        "instrumento": "CHILE",
        "secuencia": 1,
        "mercado": "ACN",
        "origen": "CORREDOR",
        "estado": "PENDIENTE",
        "rut_inversionista": "11111111-1",
    }
    datos.update(extra)
    return datos


class SumaFactoresTests(TestCase):
    """PU-01: la suma de los factores 8 al 16 no puede exceder 1."""

    def test_suma_valida_aceptada(self):
        validar_factores({8: Decimal("0.5"), 9: Decimal("0.3"), 16: Decimal("0.2")})

    def test_suma_exactamente_uno_aceptada(self):
        validar_factores({n: Decimal("0.11111111") for n in range(8, 16)} | {16: Decimal("0.11111112")})

    def test_suma_1_12_rechazada(self):
        with self.assertRaisesMessage(ValidationError, "La suma de los factores tributarios del 8 al 16 no puede exceder el 100% (1.00)"):
            validar_factores({8: Decimal("0.60"), 9: Decimal("0.52")})

    def test_borde_0_99999999_aceptado(self):
        validar_factores({8: Decimal("0.5"), 12: Decimal("0.49999999")})

    def test_borde_1_00000008_rechazado(self):
        with self.assertRaisesMessage(ValidationError, "La suma de los factores tributarios del 8 al 16 no puede exceder el 100% (1.00)"):
            validar_factores({8: Decimal("0.5"), 12: Decimal("0.50000008")})

    def test_factores_fuera_de_8_16_no_suman(self):
        validar_factores({8: Decimal("1"), 17: Decimal("1"), 37: Decimal("1")})

    def test_aritmetica_exacta_con_float(self):
        # 0.1 * 10 en float da 0.9999999999999999; con Decimal(str()) es exacto.
        validar_factores({n: 0.1 for n in range(8, 17)})
        with self.assertRaises(ValidationError):
            validar_factores({n: 0.12 for n in range(8, 17)})

    def test_envoltorio_compatible_en_models(self):
        validar_suma_factores({8: Decimal("0.4")})
        with self.assertRaisesMessage(ValidationError, "La suma de los factores tributarios del 8 al 16 no puede exceder el 100% (1.00)"):
            validar_suma_factores({8: Decimal("0.60"), 9: Decimal("0.52")})


class RangoFactorTests(TestCase):
    """PU-02: cada factor entre 0 y 1 (RF-23) y número entre 8 y 37 (RN-06)."""

    def setUp(self):
        self.calificacion = CalificacionTributaria.objects.create(
            **datos_calificacion(crear_corredora())
        )

    def test_valores_fuera_de_rango_rechazados_por_la_base(self):
        for valor in ("-0.01", "1.01", "1.5"):
            with self.subTest(valor=valor):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    FactorCalificacion.objects.create(
                        calificacion=self.calificacion, numero_factor=17, valor=Decimal(valor)
                    )
        self.assertFalse(FactorCalificacion.objects.exists())

    def test_valores_fuera_de_rango_rechazados_por_validador(self):
        for valor in ("-0.01", "1.01", "1.5"):
            with self.subTest(valor=valor):
                with self.assertRaisesMessage(ValidationError, "debe estar entre 0 y 1"):
                    validar_factores({17: Decimal(valor)})

    def test_bordes_0_y_1_aceptados(self):
        validar_factores({17: Decimal("0"), 18: Decimal("1")})
        FactorCalificacion.objects.create(
            calificacion=self.calificacion, numero_factor=17, valor=Decimal("0")
        )
        FactorCalificacion.objects.create(
            calificacion=self.calificacion, numero_factor=18, valor=Decimal("1")
        )

    def test_mas_de_8_decimales_rechazado(self):
        with self.assertRaisesMessage(ValidationError, "como máximo 8 decimales"):
            validar_factores({17: Decimal("0.123456789")})
        # Ceros a la derecha no cuentan como decimales significativos.
        validar_factores({17: Decimal("0.5000000000")})

    def test_numero_factor_fuera_de_8_37_rechazado_por_validador(self):
        for numero in (7, 38, 0):
            with self.subTest(numero=numero):
                with self.assertRaisesMessage(ValidationError, "debe estar entre 8 y 37"):
                    validar_factores({numero: Decimal("0.1")})

    def test_numero_factor_fuera_de_8_37_rechazado_por_la_base(self):
        for numero in (7, 38):
            with self.subTest(numero=numero):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    FactorCalificacion.objects.create(
                        calificacion=self.calificacion, numero_factor=numero, valor=Decimal("0.1")
                    )

    def test_factor_repetido_rechazado(self):
        FactorCalificacion.objects.create(
            calificacion=self.calificacion, numero_factor=8, valor=Decimal("0.1")
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            FactorCalificacion.objects.create(
                calificacion=self.calificacion, numero_factor=8, valor=Decimal("0.2")
            )


class UnicidadCalificacionTests(TestCase):
    """PU-03: la clave de negocio no se puede repetir para una corredora."""

    def test_calificacion_duplicada_rechazada(self):
        corredora = crear_corredora()
        CalificacionTributaria.objects.create(**datos_calificacion(corredora))
        with self.assertRaises(IntegrityError), transaction.atomic():
            CalificacionTributaria.objects.create(**datos_calificacion(corredora))
        self.assertEqual(CalificacionTributaria.objects.count(), 1)

    def test_misma_clave_en_otra_corredora_permitida(self):
        CalificacionTributaria.objects.create(**datos_calificacion(crear_corredora()))
        otra = crear_corredora(rut="12345678-5")
        CalificacionTributaria.objects.create(**datos_calificacion(otra))
        self.assertEqual(CalificacionTributaria.objects.count(), 2)

    def test_distinto_origen_permitido(self):
        corredora = crear_corredora()
        CalificacionTributaria.objects.create(**datos_calificacion(corredora))
        CalificacionTributaria.objects.create(**datos_calificacion(corredora, origen="BOLSA"))
        self.assertEqual(CalificacionTributaria.objects.count(), 2)


class MontoTests(TestCase):
    """Montos: número entre 1 y 29 y único por calificación."""

    def setUp(self):
        self.calificacion = CalificacionTributaria.objects.create(
            **datos_calificacion(crear_corredora())
        )

    def crear_monto(self, numero, valor="1000.00"):
        return MontoCalificacion.objects.create(
            calificacion=self.calificacion, numero_monto=numero, valor=Decimal(valor)
        )

    def test_numeros_1_y_29_aceptados(self):
        self.crear_monto(1)
        self.crear_monto(29)
        self.assertEqual(MontoCalificacion.objects.count(), 2)

    def test_numeros_0_y_30_rechazados(self):
        for numero in (0, 30):
            with self.subTest(numero=numero):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    self.crear_monto(numero)
        self.assertFalse(MontoCalificacion.objects.exists())

    def test_numero_repetido_rechazado(self):
        self.crear_monto(5)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.crear_monto(5, valor="2000.00")
        self.assertEqual(MontoCalificacion.objects.count(), 1)


class RutTests(TestCase):
    VALIDOS = [
        ("11.111.111-1", "11111111-1"),
        ("11111111-1", "11111111-1"),
        ("111111111", "11111111-1"),
        ("76.086.428-5", "76086428-5"),
        ("76086428-5", "76086428-5"),
        ("12.345.678-5", "12345678-5"),
        ("10.000.013-K", "10000013-K"),
        ("10000013-k", "10000013-K"),
        ("5.126.663-3", "5126663-3"),
        ("  12345678-5  ", "12345678-5"),
    ]

    INVALIDOS = [
        "11.111.111-2",   # DV incorrecto
        "76.086.428-K",   # DV incorrecto
        "12345678-K",     # DV incorrecto
        "10000013-0",     # debía ser K
        "12.345.678-",    # sin DV
        "abc",
        "",
        "12-345-678-5",
        "123.456.789-0",  # cuerpo demasiado largo
        "0-0",
        "12345678-X",
        None,
    ]

    def test_ruts_validos(self):
        for rut, normalizado in self.VALIDOS:
            with self.subTest(rut=rut):
                validar_rut(rut)
                self.assertEqual(normalizar_rut(rut), normalizado)

    def test_ruts_invalidos(self):
        for rut in self.INVALIDOS:
            with self.subTest(rut=rut):
                with self.assertRaisesMessage(ValidationError, "RUT inválido"):
                    validar_rut(rut)

    def test_full_clean_aplica_validador_en_modelos(self):
        corredora = Corredora(rut="76.086.428-4", razon_social="X", mercado="ACN")
        with self.assertRaises(ValidationError) as ctx:
            corredora.full_clean()
        self.assertIn("rut", ctx.exception.message_dict)

        corredora = crear_corredora()
        calificacion = CalificacionTributaria(
            **datos_calificacion(corredora, rut_inversionista="11111111-2")
        )
        with self.assertRaises(ValidationError) as ctx:
            calificacion.full_clean()
        self.assertIn("rut_inversionista", ctx.exception.message_dict)


class GuardarConFactoresTests(TestCase):
    def setUp(self):
        self.corredora = crear_corredora()
        self.usuario = crear_usuario("ANALISTA")

    def test_guarda_calificacion_factores_y_montos(self):
        calificacion = CalificacionTributaria(**datos_calificacion(self.corredora))
        calificacion.guardar_con_factores(
            {8: Decimal("0.4"), 9: Decimal("0.6"), 20: Decimal("0.12345678")},
            montos={1: Decimal("1500.50"), 29: Decimal("10.00")},
            usuario=self.usuario,
        )
        self.assertIsNotNone(calificacion.pk)
        self.assertEqual(calificacion.factores.count(), 3)
        self.assertEqual(
            calificacion.factores.get(numero_factor=20).valor, Decimal("0.12345678")
        )
        self.assertEqual(calificacion.montos.get(numero_monto=1).valor, Decimal("1500.50"))

    def test_actualiza_factores_existentes(self):
        calificacion = CalificacionTributaria(**datos_calificacion(self.corredora))
        calificacion.guardar_con_factores(
            {8: Decimal("0.4")}, montos={1: Decimal("100")}, usuario=self.usuario
        )
        calificacion.guardar_con_factores(
            {8: Decimal("0.7")}, montos={1: Decimal("200")}, usuario=self.usuario
        )
        self.assertEqual(calificacion.factores.count(), 1)
        self.assertEqual(calificacion.factores.get().valor, Decimal("0.7"))
        self.assertEqual(calificacion.montos.get().valor, Decimal("200"))

    def test_suma_excedida_no_guarda_nada(self):
        calificacion = CalificacionTributaria(**datos_calificacion(self.corredora))
        with self.assertRaisesMessage(ValidationError, "La suma de los factores tributarios del 8 al 16 no puede exceder el 100% (1.00)"):
            calificacion.guardar_con_factores(
                {8: Decimal("0.6"), 9: Decimal("0.52"), 20: Decimal("0.1")},
                montos={1: Decimal("100")},
                usuario=self.usuario,
            )
        self.assertFalse(CalificacionTributaria.objects.exists())
        self.assertFalse(FactorCalificacion.objects.exists())
        self.assertFalse(MontoCalificacion.objects.exists())

    def test_suma_excedida_en_actualizacion_conserva_lo_anterior(self):
        calificacion = CalificacionTributaria(**datos_calificacion(self.corredora))
        calificacion.guardar_con_factores({8: Decimal("0.4")}, usuario=self.usuario)
        with self.assertRaises(ValidationError):
            calificacion.guardar_con_factores(
                {8: Decimal("0.5"), 9: Decimal("0.6")}, usuario=self.usuario
            )
        self.assertEqual(FactorCalificacion.objects.count(), 1)
        self.assertEqual(FactorCalificacion.objects.get().valor, Decimal("0.4"))

    def test_error_de_base_en_monto_revierte_todo(self):
        calificacion = CalificacionTributaria(**datos_calificacion(self.corredora))
        with self.assertRaises(IntegrityError):
            calificacion.guardar_con_factores(
                {8: Decimal("0.5")},
                montos={1: Decimal("100"), 30: Decimal("5")},
                usuario=self.usuario,
            )
        self.assertFalse(CalificacionTributaria.objects.exists())
        self.assertFalse(FactorCalificacion.objects.exists())
        self.assertFalse(MontoCalificacion.objects.exists())
