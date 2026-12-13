"""Índices y restricciones de integridad (rúbrica 3.1.2.3, migraciones 0010 y 0011).

Cada índice se justifica por una consulta real: grilla y conteos del
mantenedor, reportes elegibles, historial de reportes y respaldos, y la
consulta de la bitácora (orden por fecha y filtro por acción). La 0011 quita
los índices de claves foráneas que ya cubre el prefijo de una restricción
única o de la clave primaria, y agrega CHECK de sha256 y formato y la
restricción de una sola alerta ABIERTA por calificación y factor.
"""
from decimal import Decimal

from django.apps import apps
from django.db import IntegrityError, connection, transaction
from django.db.models import UniqueConstraint
from django.test import TestCase

from .models import (
    Alerta, ArchivoImportacion, BitacoraAuditoria, CalificacionTributaria, Corredora, ReporteTributario, Respaldo,
)
from .sesion_pruebas import crear_usuario

INDICES_ESPERADOS = {
    CalificacionTributaria: {
        "ix_calificacion_estado": ["estado"],
        "ix_calificacion_ejer_estado": ["ejercicio", "estado"],
    },
    ReporteTributario: {
        "ix_reporte_fecha": ["fecha_generacion", "id"],
    },
    BitacoraAuditoria: {
        "ix_bitacora_fecha": ["fecha_hora", "id"],
        "ix_bitacora_accion_fecha": ["accion", "fecha_hora"],
    },
    Respaldo: {
        "ix_respaldo_fecha": ["fecha", "id"],
        "ix_respaldo_estado_fecha": ["estado", "fecha"],
    },
}


def _columnas_unicas(modelo):
    """Listas de columnas de las UniqueConstraint del modelo."""
    return [
        [modelo._meta.get_field(campo).column for campo in restriccion.fields]
        for restriccion in modelo._meta.constraints
        if getattr(restriccion, "fields", None) and type(restriccion).__name__ == "UniqueConstraint"
    ]


class IndicesModeloTests(TestCase):
    def test_los_indices_estan_declarados_en_meta(self):
        for modelo, esperados in INDICES_ESPERADOS.items():
            declarados = {indice.name: list(indice.fields) for indice in modelo._meta.indexes}
            for nombre, campos in esperados.items():
                with self.subTest(modelo=modelo.__name__, indice=nombre):
                    self.assertIn(nombre, declarados)
                    self.assertEqual(declarados[nombre], campos)

    def test_los_indices_existen_en_la_base(self):
        with connection.cursor() as cursor:
            for modelo, esperados in INDICES_ESPERADOS.items():
                restricciones = connection.introspection.get_constraints(cursor, modelo._meta.db_table)
                for nombre, campos in esperados.items():
                    with self.subTest(modelo=modelo.__name__, indice=nombre):
                        self.assertIn(nombre, restricciones)
                        self.assertTrue(restricciones[nombre]["index"])
                        columnas = [modelo._meta.get_field(campo).column for campo in campos]
                        self.assertEqual(restricciones[nombre]["columns"], columnas)

    def test_ningun_indice_duplica_el_prefijo_de_una_restriccion_unica(self):
        for modelo in INDICES_ESPERADOS:
            unicas = _columnas_unicas(modelo)
            for indice in modelo._meta.indexes:
                columnas = [modelo._meta.get_field(campo).column for campo in indice.fields]
                with self.subTest(modelo=modelo.__name__, indice=indice.name):
                    for unica in unicas:
                        self.assertNotEqual(unica[: len(columnas)], columnas)

    def test_ningun_indice_de_la_base_es_prefijo_de_una_unica_o_de_la_pk(self):
        """I2: en cada tabla de la app, ningún índice no único (de Meta.indexes
        o de una clave foránea con db_index) es prefijo de una restricción
        única total o de la clave primaria de la misma tabla."""
        modelos = [m for m in apps.get_app_config("calificaciones").get_models() if m._meta.managed]
        with connection.cursor() as cursor:
            for modelo in modelos:
                restricciones = connection.introspection.get_constraints(cursor, modelo._meta.db_table)
                # Una única parcial (con condition) no cubre todas las filas: no cuenta.
                parciales = {
                    r.name for r in modelo._meta.constraints
                    if isinstance(r, UniqueConstraint) and r.condition is not None
                }
                cubiertas = []
                for nombre, datos in restricciones.items():
                    if datos["primary_key"]:
                        columnas_pk = [campo.column for campo in modelo._meta.pk_fields]
                        # SQLite no informa el orden de una PK compuesta: se usa el del modelo.
                        self.assertCountEqual(datos["columns"], columnas_pk)
                        cubiertas.append(columnas_pk)
                    elif datos["unique"] and nombre not in parciales:
                        cubiertas.append(datos["columns"])
                for nombre, datos in restricciones.items():
                    if not datos["index"] or datos["unique"] or datos["primary_key"]:
                        continue
                    columnas = datos["columns"]
                    with self.subTest(tabla=modelo._meta.db_table, indice=nombre):
                        for cubierta in cubiertas:
                            self.assertNotEqual(
                                cubierta[: len(columnas)], columnas,
                                f"{nombre} {columnas} es prefijo de {cubierta}",
                            )

    def test_claves_foraneas_sin_indice_propio_quedan_cubiertas(self):
        # I2: (modelo, campo, columnas de la restricción que lo cubre por prefijo).
        casos = [
            (CalificacionTributaria, "corredora", "uq_calificacion_negocio"),
            (apps.get_model("calificaciones", "FactorCalificacion"), "calificacion", "uq_factor_numero"),
            (apps.get_model("calificaciones", "MontoCalificacion"), "calificacion", "uq_monto_numero"),
        ]
        for modelo, campo, restriccion in casos:
            with self.subTest(modelo=modelo.__name__, campo=campo):
                self.assertFalse(modelo._meta.get_field(campo).db_index)
                unica = next(r for r in modelo._meta.constraints if r.name == restriccion)
                self.assertEqual(unica.fields[0], campo)
        detalle = apps.get_model("calificaciones", "ReporteCalificacion")
        self.assertFalse(detalle._meta.get_field("reporte").db_index)
        self.assertEqual(detalle._meta.pk_fields[0].name, "reporte")

    def test_reporte_corredora_fecha_no_existe(self):
        # I1: el historial del Corredor usa el índice de la clave foránea corredora.
        self.assertNotIn("ix_reporte_corredora_fecha", {i.name for i in ReporteTributario._meta.indexes})
        self.assertTrue(ReporteTributario._meta.get_field("corredora").db_index)

    def test_corredora_ejercicio_ya_cubierto_por_la_clave_de_negocio(self):
        # La grilla del Corredor (corredora + ejercicio) usa uq_calificacion_negocio.
        self.assertIn(
            ["corredora_id", "ejercicio"],
            [unica[:2] for unica in _columnas_unicas(CalificacionTributaria)],
        )


SHA_VALIDO = "0123456789abcdef" * 4


class RestriccionesIntegridadTests(TestCase):
    """CHECK y UNIQUE de la migración 0011: la base rechaza lo que el código nunca escribe."""

    @classmethod
    def setUpTestData(cls):
        cls.usuario = crear_usuario("ADMIN")
        cls.corredora = Corredora.objects.get(rut="76000000-0")
        cls.calificacion = CalificacionTributaria.objects.create(
            corredora=cls.corredora, ejercicio=2025, instrumento="ALFA", secuencia=1, mercado="Santiago",
            origen="CORREDOR", estado="EN_REVISION", rut_inversionista="11111111-1",
        )

    def assertRechaza(self, crear):
        with self.assertRaises(IntegrityError), transaction.atomic():
            crear()

    def crear_archivo(self, sha256):
        return ArchivoImportacion.objects.create(corredora=self.corredora, ruta_storage="x", sha256=sha256)

    def crear_reporte(self, **campos):
        datos = {"tipo": "DJ1949", "periodo": 2025, "formato": "CSV", "corredora": self.corredora,
                 "generado_por": self.usuario}
        datos.update(campos)
        return ReporteTributario.objects.create(**datos)

    def crear_respaldo(self, sha256):
        return Respaldo.objects.create(tipo="MANUAL", sha256=sha256)

    def crear_alerta(self, **campos):
        datos = {"calificacion": self.calificacion, "numero_factor": 8, "valor_anterior": Decimal("0.1"),
                 "valor_actual": Decimal("0.2"), "desviacion": Decimal("1")}
        datos.update(campos)
        return Alerta.objects.create(**datos)

    def test_sha256_acepta_hex_en_minusculas_o_vacio(self):
        self.crear_archivo(SHA_VALIDO)
        self.crear_reporte(sha256=SHA_VALIDO)
        self.crear_reporte(sha256="")
        self.crear_respaldo(SHA_VALIDO)
        self.crear_respaldo("")

    def test_sha256_rechaza_mayusculas_largo_incorrecto_y_otros_caracteres(self):
        for invalido in (SHA_VALIDO.upper(), SHA_VALIDO[:-1], SHA_VALIDO[:-1] + "g", " " + SHA_VALIDO[1:]):
            for crear in (self.crear_archivo, lambda v: self.crear_reporte(sha256=v), self.crear_respaldo):
                with self.subTest(valor=invalido, crear=crear):
                    self.assertRechaza(lambda: crear(invalido))

    def test_formato_de_reporte_solo_csv_o_xlsx(self):
        self.crear_reporte(formato="CSV")
        self.crear_reporte(formato="XLSX")
        for invalido in ("PDF", "csv", ""):
            with self.subTest(formato=invalido):
                self.assertRechaza(lambda: self.crear_reporte(formato=invalido))

    def test_una_sola_alerta_abierta_por_calificacion_y_factor(self):
        self.crear_alerta()
        self.assertRechaza(lambda: self.crear_alerta())
        # Otro factor, u otra resuelta del mismo factor, sí se permiten.
        self.crear_alerta(numero_factor=9)
        self.crear_alerta(estado="VALIDADA")
        self.crear_alerta(estado="CORREGIDA")
        self.assertEqual(Alerta.objects.filter(estado="ABIERTA", numero_factor=8).count(), 1)

    def test_resuelta_la_alerta_se_puede_abrir_otra_del_mismo_factor(self):
        primera = self.crear_alerta()
        Alerta.objects.filter(pk=primera.pk).update(estado="VALIDADA")
        segunda = self.crear_alerta()
        self.assertNotEqual(primera.pk, segunda.pk)
        # Reabrir la resuelta violaría la restricción.
        self.assertRechaza(lambda: Alerta.objects.filter(pk=primera.pk).update(estado="ABIERTA"))
