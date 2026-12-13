"""Pruebas de la tercera pasada de Robin.

P2: "Crear versión" de un registro de la Bolsa (image20).
P3: textos legibles en la bitácora, estados del historial de reportes,
paginación de la grilla, períodos de reportes (HU-07), permisos por rol y
próximo respaldo automático (image29).
"""
from datetime import datetime
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import auditoria, bitacora_legible, respaldos, vistas_reportes
from .forms import MENSAJE_DUPLICADA
from .models import BitacoraAuditoria, CalificacionTributaria, Corredora, ReporteTributario
from .reportes import MENSAJE_SIN_ELEGIBLES
from .sesion_pruebas import crear_usuario, iniciar_sesion


class Base(TestCase):
    def setUp(self):
        self.admin = crear_usuario("ADMIN")
        self.analista = crear_usuario("ANALISTA")
        self.corredor = crear_usuario("CORREDOR")
        self.corredora = self.admin.corredora
        self.otra = Corredora.objects.create(rut="77000000-0", razon_social="Corredora B", mercado="Lima")
        self.corredor_otra = crear_usuario("CORREDOR", corredora=self.otra)

    def crear(self, corredora=None, origen="BOLSA", factores=None, montos=None, **campos):
        datos = {
            "corredora": corredora or self.corredora, "ejercicio": 2025, "mercado": "Santiago",
            "instrumento": "FALABELLA", "secuencia": 1002, "origen": origen, "estado": "PENDIENTE",
            "rut_inversionista": "11111111-1",
        }
        datos.update(campos)
        return CalificacionTributaria(**datos).guardar_con_factores(
            factores if factores is not None else {8: Decimal("0.11"), 9: Decimal("0.121")},
            montos if montos is not None else {1: Decimal("1000"), 2: Decimal("2500.50")},
            usuario=self.admin,
        )


def datos_version(**cambios):
    datos = {
        "ejercicio": "2025", "mercado": "Santiago", "instrumento": "FALABELLA", "secuencia": "1002",
        "origen": "CORREDOR", "estado": "PENDIENTE", "rut_inversionista": "11.111.111-1",
        "monto_1": "1000", "monto_2": "2500,50", "factor_8": "0.11", "factor_9": "0.121",
    }
    datos.update(cambios)
    return datos


class CrearVersionTests(Base):
    def test_grilla_muestra_crear_version_para_bolsa_y_editar_para_corredor(self):
        bolsa = self.crear()
        propia = self.crear(origen="CORREDOR", instrumento="SQM-B", secuencia=1001)
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.get(reverse("calificaciones"))
        self.assertContains(respuesta, f'href="{reverse("calificacion_version", args=[bolsa.pk])}"')
        self.assertContains(respuesta, ">Crear versión</a>", count=1)
        self.assertNotContains(respuesta, f'href="{reverse("calificacion_editar", args=[bolsa.pk])}"')
        self.assertContains(respuesta, f'href="{reverse("calificacion_editar", args=[propia.pk])}"')

    def test_editar_un_registro_bolsa_redirige_a_crear_version(self):
        bolsa = self.crear()
        iniciar_sesion(self.client, self.admin)
        destino = reverse("calificacion_version", args=[bolsa.pk])
        self.assertRedirects(self.client.get(reverse("calificacion_editar", args=[bolsa.pk])), destino)
        # Un POST a editar tampoco modifica el registro de la Bolsa.
        respuesta = self.client.post(reverse("calificacion_editar", args=[bolsa.pk]), datos_version(estado="DECLARADO"))
        self.assertRedirects(respuesta, destino)
        bolsa.refresh_from_db()
        self.assertEqual((bolsa.origen, bolsa.estado), ("BOLSA", "PENDIENTE"))

    def test_formulario_trae_los_datos_de_la_bolsa_con_origen_corredor(self):
        bolsa = self.crear()
        iniciar_sesion(self.client, self.analista)
        respuesta = self.client.get(reverse("calificacion_version", args=[bolsa.pk]))
        formulario = respuesta.context["formulario"]
        self.assertEqual(formulario["origen"].value(), "CORREDOR")
        self.assertEqual(formulario.fields["origen"].choices, [("CORREDOR", "Corredor")])
        self.assertEqual(formulario["corredora"].value(), self.corredora.pk)
        self.assertEqual(formulario["instrumento"].value(), "FALABELLA")
        self.assertEqual(formulario["factor_8"].value(), Decimal("0.11"))
        self.assertEqual(formulario["monto_2"].value(), Decimal("2500.50"))
        self.assertContains(respuesta, "Crear versión de la corredora")

    def test_admin_crea_la_version_y_la_bitacora_referencia_la_bolsa(self):
        bolsa = self.crear()
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.post(
            reverse("calificacion_version", args=[bolsa.pk]),
            datos_version(corredora=self.corredora.pk, factor_9="0.13"),
        )
        self.assertRedirects(respuesta, f"{reverse('calificaciones')}?aviso=creada")
        version = CalificacionTributaria.objects.get(origen="CORREDOR")
        self.assertNotEqual(version.pk, bolsa.pk)
        self.assertEqual(version.corredora, self.corredora)
        # Admin y Analista pueden ajustar los factores copiados.
        self.assertEqual(
            {f.numero_factor: f.valor for f in version.factores.all()}, {8: Decimal("0.11"), 9: Decimal("0.13")},
        )
        self.assertEqual({m.numero_monto: m.valor for m in version.montos.all()}, {1: Decimal("1000"), 2: Decimal("2500.50")})
        # El registro de la Bolsa queda intacto.
        self.assertEqual({f.numero_factor: f.valor for f in bolsa.factores.all()}, {8: Decimal("0.11"), 9: Decimal("0.121")})
        evento = BitacoraAuditoria.objects.get(calificacion_id=version.pk)
        self.assertEqual(evento.accion, auditoria.CREAR)
        self.assertIsNone(evento.valor_anterior)
        self.assertEqual(evento.valor_nuevo["version_de_bolsa_id"], bolsa.pk)
        self.assertEqual(evento.valor_nuevo["origen"], "CORREDOR")
        self.assertEqual(bitacora_legible.describir(evento), f"Crear versión del registro Bolsa #{bolsa.pk}")
        # RF-12: la grilla ahora muestra la versión de la corredora en lugar de la Bolsa.
        registros = self.client.get(reverse("calificaciones")).context["registros"]
        self.assertEqual([r.pk for r in registros], [version.pk])

    def test_corredor_copia_los_factores_de_la_bolsa_sin_poder_cambiarlos(self):
        bolsa = self.crear()
        iniciar_sesion(self.client, self.corredor)
        formulario = self.client.get(reverse("calificacion_version", args=[bolsa.pk])).context["formulario"]
        self.assertTrue(formulario.fields["factor_8"].disabled)
        self.assertNotIn("corredora", formulario.fields)
        # Aunque envíe otros factores u otra corredora, el servidor copia los de la Bolsa.
        respuesta = self.client.post(
            reverse("calificacion_version", args=[bolsa.pk]),
            datos_version(factor_8="0.9", factor_10="0.05", corredora=self.otra.pk, monto_1="1200"),
        )
        self.assertEqual(respuesta.status_code, 302)
        version = CalificacionTributaria.objects.get(origen="CORREDOR")
        self.assertEqual(version.corredora, self.corredora)
        self.assertEqual(
            {f.numero_factor: f.valor for f in version.factores.all()}, {8: Decimal("0.11"), 9: Decimal("0.121")},
        )
        self.assertEqual(version.montos.get(numero_monto=1).valor, Decimal("1200"))

    def test_corredor_de_otra_corredora_recibe_403(self):
        bolsa = self.crear()
        iniciar_sesion(self.client, self.corredor_otra)
        self.assertEqual(self.client.get(reverse("calificacion_version", args=[bolsa.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("calificacion_version", args=[bolsa.pk]), datos_version()).status_code, 403)
        self.assertFalse(CalificacionTributaria.objects.filter(origen="CORREDOR").exists())

    def test_auditor_no_crea_versiones(self):
        bolsa = self.crear()
        iniciar_sesion(self.client, crear_usuario("AUDITOR"))
        self.assertEqual(self.client.get(reverse("calificacion_version", args=[bolsa.pk])).status_code, 403)

    def test_version_que_choca_con_la_llave_muestra_el_error_normal(self):
        bolsa = self.crear()
        self.crear(origen="CORREDOR")
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.post(
            reverse("calificacion_version", args=[bolsa.pk]), datos_version(corredora=self.corredora.pk),
        )
        self.assertContains(respuesta, MENSAJE_DUPLICADA)
        self.assertEqual(CalificacionTributaria.objects.count(), 2)

    def test_la_version_no_puede_quedar_como_bolsa(self):
        bolsa = self.crear()
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.post(
            reverse("calificacion_version", args=[bolsa.pk]),
            datos_version(corredora=self.otra.pk, origen="BOLSA"),
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn("origen", respuesta.context["formulario"].errors)
        self.assertEqual(CalificacionTributaria.objects.count(), 1)

    def test_la_version_queda_en_la_corredora_de_la_bolsa_aunque_el_admin_envie_otra(self):
        bolsa = self.crear()
        iniciar_sesion(self.client, self.admin)
        self.client.post(reverse("calificacion_version", args=[bolsa.pk]), datos_version(corredora=self.otra.pk))
        self.assertEqual(CalificacionTributaria.objects.get(origen="CORREDOR").corredora, self.corredora)

    def test_grilla_no_ofrece_eliminar_registros_bolsa(self):
        bolsa = self.crear()
        propia = self.crear(origen="CORREDOR", instrumento="SQM-B", secuencia=1001)
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.get(reverse("calificaciones"))
        self.assertNotContains(respuesta, f'href="{reverse("calificacion_eliminar", args=[bolsa.pk])}"')
        self.assertContains(respuesta, f'href="{reverse("calificacion_eliminar", args=[propia.pk])}"')

    def test_nadie_elimina_un_registro_bolsa(self):
        bolsa = self.crear()
        for usuario in (self.admin, self.analista, self.corredor):
            iniciar_sesion(self.client, usuario)
            url = reverse("calificacion_eliminar", args=[bolsa.pk])
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url).status_code, 403)
        self.assertTrue(CalificacionTributaria.objects.filter(pk=bolsa.pk).exists())

    def test_version_de_un_registro_corredor_redirige_a_editar(self):
        propia = self.crear(origen="CORREDOR")
        iniciar_sesion(self.client, self.admin)
        self.assertRedirects(
            self.client.get(reverse("calificacion_version", args=[propia.pk])),
            reverse("calificacion_editar", args=[propia.pk]),
        )


class PaginacionGrillaTests(Base):
    def test_50_por_pagina_conservando_filtros(self):
        for secuencia in range(51):
            self.crear(origen="CORREDOR", secuencia=secuencia, factores={}, montos={})
        iniciar_sesion(self.client, self.admin)
        primera = self.client.get(reverse("calificaciones"), {"ejercicio": "2025"})
        self.assertEqual(len(primera.context["registros"]), 50)
        self.assertContains(primera, "51 resultados")
        self.assertContains(primera, "Página 1 de 2")
        self.assertContains(primera, 'href="?ejercicio=2025&amp;pagina=2"')
        segunda = self.client.get(reverse("calificaciones"), {"ejercicio": "2025", "pagina": "2"})
        self.assertEqual(len(segunda.context["registros"]), 1)
        self.assertNotIn("aviso=", segunda.context["filtros"])

    def test_prefetch_solo_de_la_pagina(self):
        for secuencia in range(60):
            self.crear(origen="CORREDOR", secuencia=secuencia)
        iniciar_sesion(self.client, self.admin)
        with mock.patch("calificaciones.vistas_mantenedor.anotar_factores", wraps=lambda r: r) as anotar:
            self.client.get(reverse("calificaciones"))
        self.assertEqual(anotar.call_count, 50)


class BitacoraLegibleTests(Base):
    def test_resumen_y_filtro_con_textos_legibles(self):
        self.crear()
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.get(reverse("bitacora"), {"accion": auditoria.CREAR})
        self.assertEqual(respuesta.context["resumen"][0]["texto"], "Crear calificación")
        self.assertEqual(respuesta.context["resumen"][0]["accion"], auditoria.CREAR)
        self.assertContains(respuesta, '<th scope="row">Crear calificación</th>')
        opciones = dict(respuesta.context["formulario"].fields["accion"].choices)
        self.assertEqual(opciones[auditoria.CREAR], "Crear calificación")
        self.assertEqual(opciones[auditoria.CARGA_MASIVA], "Carga masiva CSV")
        # El valor del filtro sigue siendo el código.
        self.assertContains(respuesta, f'<option value="{auditoria.CREAR}" selected>Crear calificación</option>')


class ReportesTests(Base):
    def test_historial_con_etiquetas_correcto_fallo_pendiente(self):
        for estado in ("COMPLETADO", "FALLIDO", "PENDIENTE"):
            ReporteTributario.objects.create(
                tipo="DJ1949", periodo=2025, formato="CSV", corredora=self.corredora,
                generado_por=self.admin, estado_archivo=estado, ruta_storage="x.csv",
            )
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.get(reverse("reportes"))
        for texto in (">Correcto</span>", ">Falló</span>", ">Pendiente</span>"):
            self.assertContains(respuesta, texto)
        self.assertNotContains(respuesta, ">Completado</span>")

    def test_periodos_recientes_mas_los_que_tienen_datos(self):
        self.crear(ejercicio=2010, origen="CORREDOR")
        iniciar_sesion(self.client, self.admin)
        with mock.patch.object(vistas_reportes.timezone, "localdate", return_value=datetime(2026, 12, 5).date()):
            formulario = self.client.get(reverse("reportes")).context["formulario"]
        self.assertEqual(
            [valor for valor, _ in formulario.fields["periodo"].choices],
            ["2025", "2024", "2023", "2022", "2021", "2020", "2010"],
        )

    def test_exportar_2021_sin_datos_muestra_el_mensaje_hu07(self):
        self.crear(ejercicio=2025, origen="CORREDOR", estado="DECLARADO")
        iniciar_sesion(self.client, self.admin)
        with mock.patch.object(vistas_reportes.timezone, "localdate", return_value=datetime(2026, 12, 5).date()):
            respuesta = self.client.post(
                reverse("reporte_generar"), {"tipo": "DJ1949", "periodo": "2021", "formato": "CSV"}, follow=True,
            )
        self.assertContains(respuesta, MENSAJE_SIN_ELEGIBLES)
        self.assertEqual(
            MENSAJE_SIN_ELEGIBLES, "No existen registros tributarios consolidados para el período seleccionado",
        )
        self.assertFalse(ReporteTributario.objects.exists())


class ProximoRespaldoTests(Base):
    def test_proxima_medianoche_de_santiago(self):
        ahora = timezone.make_aware(datetime(2026, 11, 8, 15, 30))
        proximo = respaldos.proximo_programado(ahora)
        self.assertEqual(timezone.localtime(proximo).strftime("%d-%m-%Y %H:%M"), "09-11-2026 00:00")
        # 23:59 de Santiago ya es otro día en UTC: igual corresponde la medianoche siguiente local.
        tarde = timezone.make_aware(datetime(2026, 11, 8, 23, 59))
        self.assertEqual(respaldos.proximo_programado(tarde).strftime("%d-%m-%Y %H:%M"), "09-11-2026 00:00")

    def test_pantalla_muestra_el_indicador(self):
        iniciar_sesion(self.client, self.admin)
        ahora = timezone.make_aware(datetime(2026, 11, 8, 10, 0))
        original = respaldos.proximo_programado
        with mock.patch.object(respaldos, "proximo_programado", side_effect=lambda: original(ahora)):
            respuesta = self.client.get(reverse("respaldos"))
        self.assertContains(respuesta, "Próximo respaldo automático: 09-11-2026 00:00")
