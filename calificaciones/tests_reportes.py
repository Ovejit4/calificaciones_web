"""Pruebas de declaraciones y reportes tributarios (RF-41 a RF-46)."""
import csv
import hashlib
import importlib.util
import io
import sys
import unittest
from decimal import Decimal
from unittest import mock

from django.db import DatabaseError
from django.test import TestCase
from django.urls import reverse

from cargas import almacenamiento

from . import auditoria, reportes
from .models import (
    BitacoraAuditoria, CalificacionTributaria, Corredora, ReporteCalificacion, ReporteTributario,
)
from .sesion_pruebas import crear_usuario, iniciar_sesion


class AlmacenFalso:
    def __init__(self):
        self.archivos = {}
        self.buckets = []
        self.tipos = []

    def guardar(self, contenido, ruta, bucket=None, tipo_contenido="text/csv"):
        self.buckets.append(bucket)
        self.tipos.append(tipo_contenido)
        self.archivos[f"{bucket}/{ruta}"] = contenido
        return f"{bucket}/{ruta}"

    def leer(self, ruta_storage):
        return self.archivos[ruta_storage]


class BaseReportes(TestCase):
    def setUp(self):
        self.admin = crear_usuario("ADMIN")
        self.corredora_a = self.admin.corredora
        self.corredora_b = Corredora.objects.create(rut="77000000-9", razon_social="Corredora B", mercado="Lima")
        self.analista = crear_usuario("ANALISTA")
        self.auditor = crear_usuario("AUDITOR")
        self.corredor_a = crear_usuario("CORREDOR")
        self.corredor_b = crear_usuario("CORREDOR", corredora=self.corredora_b)
        self.almacen = AlmacenFalso()
        for nombre, falso in (("guardar_archivo", self.almacen.guardar), ("leer_archivo", self.almacen.leer)):
            parche = mock.patch.object(almacenamiento, nombre, side_effect=falso)
            self.addCleanup(parche.stop)
            setattr(self, nombre, parche.start())

    def crear(self, corredora, estado="DECLARADO", ejercicio=2025, secuencia=1, factores=None, **campos):
        datos = {
            "corredora": corredora, "ejercicio": ejercicio, "mercado": "Santiago", "instrumento": "INST-1",
            "secuencia": secuencia, "origen": "CORREDOR", "estado": estado, "rut_inversionista": "11111111-1",
        }
        datos.update(campos)
        return CalificacionTributaria(**datos).guardar_con_factores(
            factores or {8: Decimal("0.15"), 9: Decimal("0.08")}, usuario=self.admin,
        )

    def generar(self, tipo="DJ1949", periodo="2025", formato="CSV", usuario=None, rut_inversionista=""):
        iniciar_sesion(self.client, usuario or self.analista)
        return self.client.post(reverse("reporte_generar"), {
            "tipo": tipo, "periodo": periodo, "formato": formato, "rut_inversionista": rut_inversionista,
        })


class DeclaracionesTests(BaseReportes):
    """RF-41 a RF-43: declaraciones derivadas de las calificaciones."""

    def declaraciones(self, usuario, **filtros):
        iniciar_sesion(self.client, usuario)
        return self.client.get(reverse("declaraciones"), filtros)

    def test_agrupa_por_periodo_y_corredora_con_tres_tipos(self):
        self.crear(self.corredora_a, secuencia=1)
        self.crear(self.corredora_a, secuencia=2)
        self.crear(self.corredora_b, ejercicio=2024)
        filas = self.declaraciones(self.admin).context["declaraciones"]
        self.assertEqual(len(filas), 6)
        self.assertEqual(
            {(f.tipo, f.periodo, f.corredora, f.cantidad) for f in filas},
            {
                (tipo, 2025, "Corredora de Prueba", 2) for tipo in ("DJ1949", "DJ1922", "CERT70")
            } | {
                (tipo, 2024, "Corredora B", 1) for tipo in ("DJ1949", "DJ1922", "CERT70")
            },
        )
        self.assertEqual(filas[0].periodo, 2025)  # más reciente primero
        self.assertIsNotNone(filas[0].actualizada)

    def test_estado_derivado(self):
        self.crear(self.corredora_a, estado="DECLARADO", secuencia=1)
        self.crear(self.corredora_a, estado="EN_REVISION", secuencia=2)
        self.crear(self.corredora_a, estado="PENDIENTE", secuencia=3, ejercicio=2024)
        self.crear(self.corredora_a, estado="EN_REVISION", secuencia=4, ejercicio=2024)
        self.crear(self.corredora_b, estado="DECLARADO", secuencia=5)
        estados = {
            (f.periodo, f.corredora): f.estado_texto for f in self.declaraciones(self.admin).context["declaraciones"]
        }
        self.assertEqual(estados, {
            (2025, "Corredora de Prueba"): "En revisión",
            (2024, "Corredora de Prueba"): "Pendiente",
            (2025, "Corredora B"): "Declarada",
        })

    def test_filtros_por_periodo_y_estado(self):
        self.crear(self.corredora_a, estado="DECLARADO")
        self.crear(self.corredora_b, estado="PENDIENTE")
        self.crear(self.corredora_b, estado="DECLARADO", ejercicio=2024)
        filas = self.declaraciones(self.admin, periodo="2025", estado="declarada").context["declaraciones"]
        self.assertEqual({(f.periodo, f.corredora) for f in filas}, {(2025, "Corredora de Prueba")})
        filas = self.declaraciones(self.admin, estado="pendiente").context["declaraciones"]
        self.assertEqual({(f.periodo, f.corredora) for f in filas}, {(2025, "Corredora B")})
        sin_coincidencia = self.declaraciones(self.admin, periodo="2024", estado="pendiente")
        self.assertContains(sin_coincidencia, "No existen declaraciones registradas")

    def test_sin_datos_muestra_aviso(self):
        self.assertContains(self.declaraciones(self.admin), "No existen declaraciones registradas")

    def test_corredor_solo_ve_su_corredora_y_sin_enlace_a_reportes(self):
        self.crear(self.corredora_a)
        self.crear(self.corredora_b)
        respuesta = self.declaraciones(self.corredor_b)
        self.assertEqual({f.corredora for f in respuesta.context["declaraciones"]}, {"Corredora B"})
        self.assertNotContains(respuesta, "Corredora de Prueba")
        self.assertNotContains(respuesta, "Revisar reporte")

    def test_enlace_a_reportes_preselecciona_tipo_y_periodo(self):
        self.crear(self.corredora_a)
        respuesta = self.declaraciones(self.analista)
        self.assertContains(respuesta, 'href="/reportes/?tipo=CERT70&amp;periodo=2025&amp;formato=CSV"')


class GeneracionReportesTests(BaseReportes):
    """RF-44 y RF-45."""

    def test_genera_un_reporte_por_corredora_con_solo_elegibles(self):
        declarada = self.crear(self.corredora_a, estado="DECLARADO", secuencia=1)
        revision = self.crear(self.corredora_a, estado="EN_REVISION", secuencia=2)
        self.crear(self.corredora_a, estado="PENDIENTE", secuencia=3)
        otra = self.crear(self.corredora_b, estado="DECLARADO", secuencia=4)
        self.crear(self.corredora_b, estado="DECLARADO", secuencia=5, ejercicio=2024)

        respuesta = self.generar()
        self.assertRedirects(
            respuesta, f"{reverse('reportes')}?tipo=DJ1949&periodo=2025&formato=CSV&resultado=generado"
            "&completados=2&fallidos=0",
        )
        self.assertEqual(ReporteTributario.objects.count(), 2)
        por_corredora = {r.corredora_id: r for r in ReporteTributario.objects.all()}
        reporte_a = por_corredora[self.corredora_a.pk]
        self.assertEqual(
            (reporte_a.tipo, reporte_a.periodo, reporte_a.formato, reporte_a.estado_archivo, reporte_a.generado_por),
            ("DJ1949", 2025, "CSV", "COMPLETADO", self.analista),
        )
        self.assertEqual(
            set(ReporteCalificacion.objects.filter(reporte=reporte_a).values_list("calificacion_id", flat=True)),
            {declarada.pk, revision.pk},
        )
        self.assertEqual(
            list(ReporteCalificacion.objects.filter(reporte=por_corredora[self.corredora_b.pk])
                 .values_list("calificacion_id", flat=True)),
            [otra.pk],
        )
        # Guardado en el bucket privado de reportes, con hash del contenido.
        self.assertEqual(self.almacen.buckets, ["reportes", "reportes"])
        contenido = self.almacen.archivos[reporte_a.ruta_storage]
        self.assertEqual(hashlib.sha256(contenido).hexdigest(), reporte_a.sha256)
        filas = list(csv.reader(io.StringIO(contenido.decode("utf-8"))))
        self.assertEqual(filas[0], reportes.COLUMNAS)
        self.assertEqual(len(filas), 3)
        self.assertEqual(filas[1][:5], ["76000000-0", "11111111-1", "2025", "INST-1", "1"])
        self.assertEqual(filas[1][5:7], ["0.15000000", "0.08000000"])
        self.assertEqual(filas[1][7:], [""] * 28)

    def test_csv_neutraliza_formulas_y_conserva_numeros(self):
        # Informe 6.3: una celda de texto que empieza con =, +, -, @, tab o CR
        # se exporta con apóstrofo; ejercicio, secuencia y factores quedan igual.
        self.crear(self.corredora_a, instrumento='=HYPERLINK("http://x")', secuencia=-3)
        self.generar()
        reporte = ReporteTributario.objects.get(estado_archivo="COMPLETADO")
        contenido = self.almacen.archivos[reporte.ruta_storage]
        self.assertEqual(reporte.sha256, hashlib.sha256(contenido).hexdigest())
        filas = list(csv.reader(io.StringIO(contenido.decode("utf-8"))))
        fila = dict(zip(filas[0], filas[1]))
        self.assertEqual(fila["Instrumento"], '\'=HYPERLINK("http://x")')
        self.assertEqual(fila["Secuencia"], "-3")
        self.assertEqual(fila["Ejercicio"], "2025")
        self.assertEqual(fila["Factor 8"], "0.15000000")

    def test_celda_csv(self):
        from .exportacion import celda_csv, neutralizar_celda

        for peligroso in ("=1+1", "+1", "-1+cmd|' /C calc'!A0", "@SUM(A1)", "\t=1", "\r=1"):
            with self.subTest(valor=peligroso):
                self.assertEqual(neutralizar_celda(peligroso), "'" + peligroso)
                self.assertEqual(celda_csv(peligroso), "'" + peligroso)
        for numero in ("-3", "0.25", "12", -3, Decimal("-0.5")):
            with self.subTest(valor=numero):
                self.assertEqual(celda_csv(numero), numero)
        self.assertEqual(celda_csv(None), "")
        self.assertEqual(celda_csv("INST-1"), "INST-1")

    def test_registra_evento_en_bitacora(self):
        calificacion = self.crear(self.corredora_a)
        self.generar(tipo="CERT70")
        reporte = ReporteTributario.objects.get()
        evento = BitacoraAuditoria.objects.get(accion=reportes.GENERAR_REPORTE)
        self.assertEqual(evento.usuario, self.analista)
        self.assertEqual(evento.origen, reportes.ORIGEN_REPORTES)
        self.assertEqual(evento.valor_nuevo["reporte_id"], reporte.pk)
        self.assertEqual(evento.valor_nuevo["tipo"], "CERT70")
        self.assertEqual(evento.valor_nuevo["calificaciones"], [calificacion.pk])

    def test_sin_elegibles_no_genera_archivo(self):
        self.crear(self.corredora_a, estado="PENDIENTE")
        respuesta = self.generar()
        self.assertIn("resultado=sin_elegibles", respuesta.url)
        self.assertFalse(ReporteTributario.objects.exists())
        self.guardar_archivo.assert_not_called()
        pantalla = self.client.get(respuesta.url)
        self.assertEqual(pantalla.context["resultado"], ("review", reportes.MENSAJE_SIN_ELEGIBLES))
        self.assertEqual(
            reportes.MENSAJE_SIN_ELEGIBLES, "No existen registros tributarios consolidados para el período seleccionado",
        )

    def test_fallo_de_almacenamiento_deja_reporte_fallido_sin_vinculos(self):
        self.crear(self.corredora_a)
        self.guardar_archivo.side_effect = almacenamiento.ErrorAlmacenamiento("Sin conexión")
        with self.assertLogs("calificaciones.reportes", "ERROR"):
            respuesta = self.generar()
        self.assertIn("fallidos=1", respuesta.url)
        reporte = ReporteTributario.objects.get()
        self.assertEqual(reporte.estado_archivo, "FALLIDO")
        self.assertEqual(reporte.detalle_error, "Sin conexión")
        self.assertFalse(ReporteCalificacion.objects.exists())
        self.assertFalse(BitacoraAuditoria.objects.filter(accion=reportes.GENERAR_REPORTE).exists())

    def test_fallo_de_bitacora_no_guarda_el_reporte(self):
        self.crear(self.corredora_a)
        iniciar_sesion(self.client, self.analista)
        with mock.patch.object(auditoria, "registrar_evento", side_effect=DatabaseError("caída")),                 self.assertLogs("calificaciones.vistas_reportes", "ERROR"):
            respuesta = self.client.post(reverse("reporte_generar"), {"tipo": "DJ1922", "periodo": "2025", "formato": "CSV"})
        self.assertIn("resultado=error_bitacora", respuesta.url)
        self.assertFalse(ReporteTributario.objects.exists())
        self.assertFalse(ReporteCalificacion.objects.exists())

    def test_seleccion_invalida_no_genera(self):
        self.crear(self.corredora_a)
        respuesta = self.generar(formato="PDF")
        self.assertEqual(respuesta.status_code, 400)
        self.assertFalse(ReporteTributario.objects.exists())

    def test_auditor_no_genera_pero_ve_historial(self):
        self.crear(self.corredora_a)
        self.generar(usuario=self.admin)
        with self.assertLogs("calificaciones.permisos", "WARNING"):
            respuesta = self.generar(usuario=self.auditor)
        self.assertEqual(respuesta.status_code, 403)
        self.assertEqual(ReporteTributario.objects.count(), 1)
        historial = self.client.get(reverse("reportes"), {"tipo": "DJ1949", "periodo": "2025", "formato": "CSV"})
        self.assertEqual(historial.status_code, 200)
        self.assertContains(historial, "Descargar")
        self.assertNotContains(historial, ">Exportar</button>")

    def test_corredor_no_genera(self):
        self.crear(self.corredora_a)
        with self.assertLogs("calificaciones.permisos", "WARNING"):
            self.assertEqual(self.generar(usuario=self.corredor_a).status_code, 403)
        self.assertFalse(ReporteTributario.objects.exists())


class ValidacionEstructuraTests(TestCase):
    """RF-45: cada reporte valida columnas y valores antes de guardarse."""

    def fila(self, **cambios):
        valores = dict(zip(reportes.COLUMNAS, ["76000000-0", "11111111-1", "2025", "INST", "1"] + [""] * 30))
        valores.update(cambios)
        return [valores[columna] for columna in reportes.COLUMNAS]

    def test_estructura_valida(self):
        reportes.validar_estructura(reportes.COLUMNAS, [self.fila(**{"Factor 8": "0.5"})], 2025)

    def test_errores_de_estructura(self):
        casos = (
            (reportes.COLUMNAS[:-1], [self.fila()[:-1]], "columnas"),
            (reportes.COLUMNAS, [], "no tiene filas"),
            (reportes.COLUMNAS, [self.fila()[:-1]], "se esperaban"),
            (reportes.COLUMNAS, [self.fila(**{"RUT inversionista": "1-2"})], "RUT inversionista inválido"),
            (reportes.COLUMNAS, [self.fila(Ejercicio="2024")], "período"),
            (reportes.COLUMNAS, [self.fila(**{"Factor 9": "1.5"})], "Factor 9 fuera de rango"),
            (reportes.COLUMNAS, [self.fila(**{"Factor 9": "x"})], "Factor 9 no es un número"),
        )
        for columnas, filas, mensaje in casos:
            with self.subTest(mensaje=mensaje), self.assertRaisesMessage(reportes.ErrorReporte, mensaje):
                reportes.validar_estructura(columnas, filas, 2025)


class DescargaReportesTests(BaseReportes):
    """RF-46: historial y descarga con control de acceso."""

    def setUp(self):
        super().setUp()
        self.crear(self.corredora_a)
        self.crear(self.corredora_b)
        self.generar(usuario=self.admin)
        self.reporte_a = ReporteTributario.objects.get(corredora=self.corredora_a)
        self.reporte_b = ReporteTributario.objects.get(corredora=self.corredora_b)

    def descargar(self, usuario, reporte):
        iniciar_sesion(self.client, usuario)
        return self.client.get(reverse("reporte_descargar", args=[reporte.pk]))

    def test_admin_analista_y_auditor_descargan_cualquiera(self):
        for usuario in (self.admin, self.analista, self.auditor):
            with self.subTest(rol=usuario.rol):
                respuesta = self.descargar(usuario, self.reporte_b)
                self.assertEqual(respuesta.status_code, 200)
                self.assertEqual(respuesta["Content-Type"], "text/csv; charset=utf-8")
                self.assertIn("attachment;", respuesta["Content-Disposition"])
                self.assertEqual(hashlib.sha256(respuesta.content).hexdigest(), self.reporte_b.sha256)

    def test_corredor_descarga_solo_los_de_su_corredora(self):
        self.assertEqual(self.descargar(self.corredor_a, self.reporte_a).status_code, 200)
        with self.assertLogs("calificaciones.permisos", "WARNING") as registro:
            respuesta = self.descargar(self.corredor_a, self.reporte_b)
        self.assertEqual(respuesta.status_code, 403)
        self.assertIn("pagina=reporte_descargar", registro.output[0])
        evento = BitacoraAuditoria.objects.get(accion=auditoria.ACCESO_DENEGADO)
        self.assertEqual(evento.usuario, self.corredor_a)

    def test_historial_lista_reportes_visibles(self):
        iniciar_sesion(self.client, self.auditor)
        historial = list(self.client.get(reverse("reportes")).context["historial"])
        self.assertEqual({r.pk for r in historial}, {self.reporte_a.pk, self.reporte_b.pk})
        self.assertEqual(
            set(reportes.reportes_visibles(self.corredor_a).values_list("pk", flat=True)), {self.reporte_a.pk},
        )

    def test_archivo_alterado_no_se_entrega(self):
        self.almacen.archivos[self.reporte_a.ruta_storage] = b"alterado"
        with self.assertLogs("calificaciones", "ERROR"):
            respuesta = self.descargar(self.admin, self.reporte_a)
        self.assertRedirects(respuesta, f"{reverse('reportes')}?resultado=error_descarga")

    def test_reporte_fallido_o_inexistente_da_404(self):
        self.reporte_a.estado_archivo = "FALLIDO"
        self.reporte_a.save()
        self.assertEqual(self.descargar(self.admin, self.reporte_a).status_code, 404)
        self.assertEqual(
            self.client.get(reverse("reporte_descargar", args=[99999])).status_code, 404,
        )

    def test_calificacion_incluida_en_reporte_no_se_puede_eliminar(self):
        calificacion = self.reporte_a.detalle.get().calificacion
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.post(reverse("calificacion_eliminar", args=[calificacion.pk]))
        self.assertContains(respuesta, "está incluida en un reporte")
        self.assertTrue(CalificacionTributaria.objects.filter(pk=calificacion.pk).exists())


class ExportarReportesTests(BaseReportes):
    """P2 (I6 / HU-07 / image25): botón Exportar, filtro por RUT y formato Excel."""

    def test_pantalla_tiene_los_campos_de_image25(self):
        self.crear(self.corredora_a)
        iniciar_sesion(self.client, self.analista)
        respuesta = self.client.get(reverse("reportes"))
        formulario = respuesta.context["formulario"]
        self.assertEqual(list(formulario.fields), ["tipo", "periodo", "rut_inversionista", "formato"])
        self.assertEqual(formulario["formato"].value(), "XLSX")
        for texto in ("Reporte", "Período anual", "RUT inversionista (opcional)", "Formato",
                      "Excel (formato SII)", ">Exportar</button>", "Descargas recientes"):
            self.assertContains(respuesta, texto)
        self.assertEqual(reportes.FORMATOS, {"CSV": "CSV", "XLSX": "Excel (formato SII)"})

    def test_enlace_preselecciona_la_seleccion(self):
        self.crear(self.corredora_a)
        iniciar_sesion(self.client, self.analista)
        formulario = self.client.get(reverse("reportes"), {"tipo": "CERT70", "periodo": "2025", "formato": "CSV"}).context["formulario"]
        self.assertEqual((formulario["tipo"].value(), formulario["formato"].value()), ("CERT70", "CSV"))

    def test_un_solo_archivo_se_descarga_de_inmediato(self):
        self.crear(self.corredora_a)
        respuesta = self.generar()
        reporte = ReporteTributario.objects.get()
        self.assertRedirects(respuesta, reverse("reporte_descargar", args=[reporte.pk]), fetch_redirect_response=False)
        descarga = self.client.get(respuesta.url)
        self.assertEqual(descarga.status_code, 200)
        self.assertIn(f'.csv"', descarga["Content-Disposition"])

    def test_filtro_por_rut_inversionista_limita_y_se_guarda(self):
        propia = self.crear(self.corredora_a, secuencia=1, rut_inversionista="12345678-5")
        self.crear(self.corredora_a, secuencia=2, rut_inversionista="11111111-1")
        self.crear(self.corredora_b, secuencia=3, rut_inversionista="11111111-1")
        self.generar(rut_inversionista="12.345.678-5")
        reporte = ReporteTributario.objects.get()
        self.assertEqual(reporte.rut_inversionista, "12345678-5")
        self.assertEqual(reporte.corredora, self.corredora_a)
        self.assertEqual(list(reporte.detalle.values_list("calificacion_id", flat=True)), [propia.pk])
        evento = BitacoraAuditoria.objects.get(accion=reportes.GENERAR_REPORTE)
        self.assertEqual(evento.valor_nuevo["rut_inversionista"], "12345678-5")
        historial = self.client.get(reverse("reportes"))
        self.assertContains(historial, "DJ 1949 · 12.345.678-5")

    def test_rut_sin_calificaciones_avisa_sin_elegibles(self):
        self.crear(self.corredora_a)
        respuesta = self.generar(rut_inversionista="12.345.678-5")
        self.assertIn("resultado=sin_elegibles", respuesta.url)
        self.assertIn("rut_inversionista=12345678-5", respuesta.url)
        self.assertFalse(ReporteTributario.objects.exists())

    def test_rut_invalido_no_genera(self):
        self.crear(self.corredora_a)
        respuesta = self.generar(rut_inversionista="12.345.678-9")
        self.assertEqual(respuesta.status_code, 400)
        self.assertContains(respuesta, "RUT inválido", status_code=400)
        self.assertFalse(ReporteTributario.objects.exists())

    def test_sin_openpyxl_el_excel_queda_fallido(self):
        self.crear(self.corredora_a)
        with mock.patch.dict(sys.modules, {"openpyxl": None}), self.assertLogs("calificaciones.reportes", "ERROR"):
            respuesta = self.generar(formato="XLSX")
        self.assertIn("fallidos=1", respuesta.url)
        reporte = ReporteTributario.objects.get()
        self.assertEqual((reporte.formato, reporte.estado_archivo), ("XLSX", "FALLIDO"))
        self.assertIn("openpyxl", reporte.detalle_error)
        self.guardar_archivo.assert_not_called()

    def test_etiqueta_formato(self):
        self.assertEqual(ReporteTributario(formato="XLSX").etiqueta_formato, "Excel")
        self.assertEqual(ReporteTributario(formato="CSV").etiqueta_formato, "CSV")


@unittest.skipUnless(importlib.util.find_spec("openpyxl"), "openpyxl no está instalado")
class ExcelReportesTests(BaseReportes):
    """P2: archivo .xlsx con formato SII."""

    def test_genera_xlsx_con_formato(self):
        from openpyxl import load_workbook

        self.crear(self.corredora_a, instrumento="=HYPERLINK(\"http://x\")", secuencia=7,
                   factores={8: Decimal("0.15"), 9: Decimal("0.08")})
        respuesta = self.generar(formato="XLSX")
        reporte = ReporteTributario.objects.get()
        self.assertEqual((reporte.formato, reporte.estado_archivo), ("XLSX", "COMPLETADO"))
        self.assertTrue(reporte.ruta_storage.endswith(".xlsx"))
        self.assertEqual(self.almacen.tipos, [reportes.MIME_XLSX])
        contenido = self.almacen.archivos[reporte.ruta_storage]
        self.assertEqual(hashlib.sha256(contenido).hexdigest(), reporte.sha256)

        hoja = load_workbook(io.BytesIO(contenido)).active
        encabezado = [celda.value for celda in hoja[1]]
        self.assertEqual(encabezado, reportes.COLUMNAS)
        self.assertTrue(all(celda.font.bold for celda in hoja[1]))
        fila = {columna: celda for columna, celda in zip(encabezado, hoja[2])}
        self.assertEqual(fila["Instrumento"].value, "'=HYPERLINK(\"http://x\")")
        self.assertEqual(fila["Instrumento"].data_type, "s")
        self.assertEqual(fila["Ejercicio"].value, 2025)
        self.assertEqual(fila["Secuencia"].value, 7)
        self.assertAlmostEqual(fila["Factor 8"].value, 0.15)
        self.assertEqual(fila["Factor 8"].data_type, "n")
        self.assertEqual(fila["Factor 8"].number_format, reportes.FORMATO_NUMERO_FACTOR)
        self.assertIsNone(fila["Factor 10"].value)
        self.assertGreaterEqual(hoja.column_dimensions["A"].width, reportes.ANCHO_MINIMO_COLUMNA)
        self.assertEqual(hoja.freeze_panes, "A2")

        descarga = self.client.get(respuesta.url)
        self.assertEqual(descarga["Content-Type"], reportes.MIME_XLSX)
        self.assertIn(f'_{reporte.pk}.xlsx"', descarga["Content-Disposition"])
        self.assertEqual(hashlib.sha256(descarga.content).hexdigest(), reporte.sha256)
        historial = self.client.get(reverse("reportes"))
        self.assertContains(historial, "<td>Excel</td>", html=False)
