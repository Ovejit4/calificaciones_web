"""Alertas por variación de factores (RF-47 a RF-50), mensaje de bloqueo y
acciones de reportes en el filtro de la bitácora."""
from decimal import Decimal
from unittest import mock

from django.core import mail
from django.db import DatabaseError
from django.test import TestCase, override_settings
from django.urls import reverse

from cargas.tests_importacion import LOTE_VALIDO, CargaMasivaBase

from . import alertas, auditoria
from .acceso import MENSAJE_BLOQUEADA
from .models import Alerta, BitacoraAuditoria, CalificacionTributaria, Corredora
from .sesion_pruebas import crear_usuario, iniciar_sesion
from .tests_mantenedor import datos_formulario


def crear_calificacion(usuario, corredora, ejercicio, factores, **campos):
    datos = {
        "corredora": corredora, "ejercicio": ejercicio, "mercado": "Santiago", "instrumento": "FALABELLA",
        "secuencia": 1, "origen": "CORREDOR", "estado": "PENDIENTE", "rut_inversionista": "11111111-1",
    }
    datos.update(campos)
    return CalificacionTributaria(**datos).guardar_con_factores(factores, usuario=usuario)


class BaseAlertas(TestCase):
    def setUp(self):
        self.admin = crear_usuario("ADMIN")
        self.corredora_a = self.admin.corredora
        self.corredora_b = Corredora.objects.create(rut="77000000-0", razon_social="Corredora B", mercado="Lima")
        self.analista = crear_usuario("ANALISTA")
        self.analista_b = crear_usuario("ANALISTA", corredora=self.corredora_b)

    def anterior(self, factores=None, **campos):
        return crear_calificacion(
            self.admin, self.corredora_a, 2024, factores or {8: Decimal("0.10"), 9: Decimal("0.08")}, **campos,
        )

    def ingresar(self, usuario=None, **cambios):
        iniciar_sesion(self.client, usuario or self.analista)
        return self.client.post(reverse("calificacion_nueva"), datos_formulario(corredora=self.corredora_a.pk, **cambios))

    def actual(self):
        return CalificacionTributaria.objects.get(ejercicio=2025)


class DeteccionTests(BaseAlertas):
    """RF-47."""

    def test_variacion_sobre_el_umbral_crea_alerta_y_deja_en_revision(self):
        previa = self.anterior()
        respuesta = self.ingresar(factor_8="0.16", factor_9="0.08")
        # I5: el aviso informa que se generó la alerta (y que se notificó).
        self.assertRedirects(respuesta, f"{reverse('calificaciones')}?aviso=creada_alerta")
        self.assertContains(self.client.get(respuesta.url), "Se generó una alerta por variación de factores")
        calificacion = self.actual()
        self.assertEqual(calificacion.estado, "EN_REVISION")
        alerta = Alerta.objects.get()
        self.assertEqual(
            (alerta.calificacion, alerta.calificacion_anterior, alerta.numero_factor, alerta.estado),
            (calificacion, previa, 8, "ABIERTA"),
        )
        self.assertEqual((alerta.valor_anterior, alerta.valor_actual), (Decimal("0.10"), Decimal("0.16")))
        self.assertEqual(alerta.desviacion, Decimal("0.6"))
        evento = BitacoraAuditoria.objects.get(accion=auditoria.ALERTA)
        self.assertEqual(evento.origen, auditoria.ORIGEN_MANUAL)
        self.assertEqual(evento.calificacion_id, calificacion.pk)
        self.assertEqual(evento.valor_anterior, {"estado": "PENDIENTE"})
        self.assertEqual(evento.valor_nuevo["estado"], "EN_REVISION")
        self.assertEqual([a["factor"] for a in evento.valor_nuevo["alertas"]], [8])
        # El guardado deja su propio evento CREAR, sin duplicarlo.
        self.assertEqual(BitacoraAuditoria.objects.filter(accion=auditoria.CREAR, calificacion_id=calificacion.pk).count(), 1)

    def test_variacion_igual_o_bajo_el_umbral_no_crea_alerta(self):
        self.anterior()
        # Umbral 50 % (D-10): 0.10 -> 0.15 y 0.08 -> 0.12 son exactamente 50 %: no lo superan.
        self.assertEqual(alertas.umbral(), Decimal("0.50"))
        self.ingresar(factor_8="0.15", factor_9="0.12")
        self.assertFalse(Alerta.objects.exists())
        self.assertEqual(self.actual().estado, "PENDIENTE")
        self.assertFalse(BitacoraAuditoria.objects.filter(accion=auditoria.ALERTA).exists())

    @override_settings(ALERTA_UMBRAL_DESVIACION=Decimal("0.60"))
    def test_el_umbral_se_lee_de_settings(self):
        self.anterior()
        self.ingresar(factor_8="0.16", factor_9="0.08")
        self.assertFalse(Alerta.objects.exists())

    def test_sin_ejercicio_anterior_no_hay_alerta(self):
        # Otra secuencia u otro origen no cuentan como el ejercicio anterior.
        self.anterior(secuencia=2)
        self.anterior(origen="BOLSA")
        self.ingresar(factor_8="0.5", factor_9="0.08")
        self.assertFalse(Alerta.objects.exists())
        self.assertEqual(self.actual().estado, "PENDIENTE")

    def test_anterior_cero(self):
        self.anterior({8: Decimal("0"), 9: Decimal("0")})
        self.ingresar(factor_8="0.15", factor_9="0")
        alerta = Alerta.objects.get()
        self.assertEqual((alerta.numero_factor, alerta.desviacion), (8, Decimal("0.15")))

    def test_factor_ausente_cuenta_como_cero(self):
        self.anterior({8: Decimal("0.15")})
        self.ingresar(factor_8="0.15", factor_9="0.08")
        alerta = Alerta.objects.get()
        self.assertEqual((alerta.numero_factor, alerta.valor_anterior), (9, Decimal("0")))

    def test_no_duplica_alertas_abiertas(self):
        self.anterior()
        self.ingresar(factor_8="0.16", factor_9="0.08")
        calificacion = self.actual()
        primera = Alerta.objects.get()
        primera.notificada_en = primera.creado_en
        primera.save()
        respuesta = self.client.post(
            reverse("calificacion_editar", args=[calificacion.pk]),
            datos_formulario(corredora=self.corredora_a.pk, factor_8="0.2", factor_9="0.08", estado="EN_REVISION"),
        )
        self.assertEqual(respuesta.status_code, 302)
        alerta = Alerta.objects.get()
        self.assertEqual(alerta.pk, primera.pk)
        self.assertEqual((alerta.valor_actual, alerta.desviacion), (Decimal("0.2"), Decimal("1")))
        # Cambió el valor: se volvió a notificar (después de guardar).
        self.assertGreater(alerta.notificada_en, primera.notificada_en)
        self.assertEqual(len(mail.outbox), 2)
        # Una alerta resuelta no impide abrir otra nueva.
        alertas.resolver_alerta(alerta.pk, alertas.ACCION_VALIDAR, "Revisado", self.analista)
        self.client.post(
            reverse("calificacion_editar", args=[calificacion.pk]),
            datos_formulario(corredora=self.corredora_a.pk, factor_8="0.3", factor_9="0.08", estado="PENDIENTE"),
        )
        self.assertEqual(Alerta.objects.filter(estado="ABIERTA").count(), 1)
        self.assertEqual(Alerta.objects.count(), 2)
        self.assertEqual(self.actual().estado, "EN_REVISION")

    def test_fallo_de_bitacora_revierte_calificacion_y_alerta(self):
        self.anterior()
        original = auditoria.registrar_evento

        def falla_en_alerta(usuario, accion, *args, **kwargs):
            if accion == auditoria.ALERTA:
                raise DatabaseError("caída")
            return original(usuario, accion, *args, **kwargs)

        eventos = BitacoraAuditoria.objects.count()
        with mock.patch.object(auditoria, "registrar_evento", side_effect=falla_en_alerta), \
                self.assertLogs("calificaciones.vistas_mantenedor", "ERROR"), \
                self.captureOnCommitCallbacks(execute=True):
            respuesta = self.ingresar(factor_8="0.16", factor_9="0.08")
        self.assertContains(respuesta, auditoria.MENSAJE_ERROR_AUDITORIA)
        self.assertFalse(CalificacionTributaria.objects.filter(ejercicio=2025).exists())
        self.assertFalse(Alerta.objects.exists())
        self.assertEqual(BitacoraAuditoria.objects.count(), eventos)
        self.assertEqual(mail.outbox, [])

    def test_desviacion_enorme_se_guarda_en_el_maximo(self):
        self.anterior({8: Decimal("0.00000001")})
        self.ingresar(factor_8="0.9", factor_9="0")
        self.assertEqual(Alerta.objects.get(numero_factor=8).desviacion, alertas.DESVIACION_MAXIMA)


class CargaCsvTests(CargaMasivaBase):
    def test_carga_csv_genera_alertas(self):
        previa = CalificacionTributaria(
            corredora=self.corredora, ejercicio=2024, mercado="ACN", instrumento="INST-A", secuencia=1,
            origen="CORREDOR", estado="DECLARADO", rut_inversionista="22222222-2",
        ).guardar_con_factores({8: Decimal("0.10"), 9: Decimal("0.5")}, usuario=self.usuario)
        with self.captureOnCommitCallbacks(execute=True):
            respuesta, _ = self.subir_y_confirmar(LOTE_VALIDO)
        self.assertEqual(respuesta.status_code, 200)
        nueva = CalificacionTributaria.objects.get(ejercicio=2025, instrumento="INST-A")
        self.assertEqual(nueva.estado, "EN_REVISION")
        alerta = Alerta.objects.get()
        self.assertEqual((alerta.calificacion, alerta.calificacion_anterior, alerta.numero_factor), (nueva, previa, 8))
        self.assertEqual(alerta.desviacion, Decimal("1.5"))
        evento = BitacoraAuditoria.objects.get(accion=auditoria.ALERTA)
        self.assertEqual(evento.origen, auditoria.ORIGEN_CARGA_MASIVA)
        self.assertEqual(CalificacionTributaria.objects.get(instrumento="INST-B").estado, "PENDIENTE")

    def test_fallo_de_bitacora_de_alerta_revierte_el_lote(self):
        CalificacionTributaria(
            corredora=self.corredora, ejercicio=2024, mercado="ACN", instrumento="INST-A", secuencia=1,
            origen="CORREDOR", estado="DECLARADO", rut_inversionista="22222222-2",
        ).guardar_con_factores({8: Decimal("0.10")}, usuario=self.usuario)
        archivo = self.subir(LOTE_VALIDO).context["archivo_pendiente"]
        original = auditoria.registrar_evento

        def falla_en_alerta(usuario, accion, *args, **kwargs):
            if accion == auditoria.ALERTA:
                raise DatabaseError("caída")
            return original(usuario, accion, *args, **kwargs)

        with mock.patch.object(auditoria, "registrar_evento", side_effect=falla_en_alerta), \
                self.assertLogs("cargas.views", "ERROR"):
            respuesta = self.confirmar(archivo.pk)
        self.assertContains(respuesta, "Error de Auditoría: No se puede completar la modificación sin registrar en la bitácora")
        self.assertFalse(CalificacionTributaria.objects.filter(ejercicio=2025).exists())
        self.assertFalse(Alerta.objects.exists())
        archivo.refresh_from_db()
        self.assertEqual(archivo.estado, "PENDIENTE")


class NotificacionTests(BaseAlertas):
    """RF-48."""

    def test_correo_a_los_analistas_de_la_corredora(self):
        self.anterior()
        with self.captureOnCommitCallbacks(execute=True):
            self.ingresar(factor_8="0.16", factor_9="0.08")
        self.assertEqual(len(mail.outbox), 1)
        correo = mail.outbox[0]
        self.assertEqual(correo.to, [self.analista.email])
        self.assertEqual(correo.subject, alertas.ASUNTO_CORREO)
        self.assertIn("factor 8", correo.body)
        self.assertIn("60.00 %", correo.body)
        self.assertIsNotNone(Alerta.objects.get().notificada_en)

    def test_sin_analistas_de_la_corredora_avisa_a_todos_los_activos(self):
        self.analista.is_active = False
        self.analista.save()
        bloqueado = crear_usuario("ANALISTA", bloqueado=True)
        self.anterior()
        with self.captureOnCommitCallbacks(execute=True):
            self.ingresar(usuario=self.admin, factor_8="0.16", factor_9="0.08")
        self.assertEqual(mail.outbox[0].to, [self.analista_b.email])
        self.assertNotIn(bloqueado.email, mail.outbox[0].to)

    def test_fallo_del_correo_no_rompe_el_guardado(self):
        self.anterior()
        with mock.patch.object(alertas, "send_mail", side_effect=OSError("smtp caído")), \
                self.assertLogs("calificaciones.alertas", "ERROR"), \
                self.captureOnCommitCallbacks(execute=True):
            respuesta = self.ingresar(factor_8="0.16", factor_9="0.08")
        self.assertRedirects(respuesta, f"{reverse('calificaciones')}?aviso=creada_alerta_correo_fallido")
        self.assertContains(
            self.client.get(respuesta.url), "Anomalía detectada en los cálculos, pero el correo de notificación falló",
        )
        self.assertEqual(self.actual().estado, "EN_REVISION")
        self.assertIsNone(Alerta.objects.get().notificada_en)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend", EMAIL_HOST="")
    def test_sin_correo_configurado_solo_registra_en_el_log(self):
        self.anterior()
        with mock.patch.object(alertas, "send_mail") as enviar, \
                self.assertLogs("calificaciones.alertas", "WARNING"), \
                self.captureOnCommitCallbacks(execute=True):
            self.ingresar(factor_8="0.16", factor_9="0.08")
        enviar.assert_not_called()
        self.assertIsNone(Alerta.objects.get().notificada_en)


class PantallaAlertasTests(BaseAlertas):
    """RF-49 y RF-50."""

    def setUp(self):
        super().setUp()
        self.cal_a = crear_calificacion(self.admin, self.corredora_a, 2025, {8: Decimal("0.2")}, instrumento="ALFA", estado="EN_REVISION")
        self.cal_b = crear_calificacion(self.admin, self.corredora_b, 2025, {8: Decimal("0.2")}, instrumento="BETA", estado="EN_REVISION")
        self.abierta_a = self.alerta(self.cal_a)
        self.abierta_b = self.alerta(self.cal_b)
        self.validada_a = self.alerta(self.cal_a, numero_factor=9, estado="VALIDADA")
        iniciar_sesion(self.client, self.analista)

    def alerta(self, calificacion, **campos):
        datos = {
            "calificacion": calificacion, "numero_factor": 8, "valor_anterior": Decimal("0.1"),
            "valor_actual": Decimal("0.2"), "desviacion": Decimal("1"),
        }
        datos.update(campos)
        return Alerta.objects.create(**datos)

    def ids(self, respuesta):
        return {alerta.pk for alerta in respuesta.context["registros"]}

    def test_por_defecto_muestra_abiertas_con_sus_datos(self):
        respuesta = self.client.get(reverse("alertas"))
        self.assertEqual(self.ids(respuesta), {self.abierta_a.pk, self.abierta_b.pk})
        self.assertContains(respuesta, "100,00 %")
        self.assertContains(respuesta, f'href="{reverse("calificacion_editar", args=[self.cal_a.pk])}"')
        self.assertContains(respuesta, f'action="{reverse("alerta_resolver", args=[self.abierta_a.pk])}"')
        self.assertNotContains(respuesta, "Datos ficticios de demostración")

    def test_filtros_por_estado_instrumento_y_corredora(self):
        ruta = reverse("alertas")
        todas = self.client.get(ruta, {"estado": ""})
        self.assertEqual(self.ids(todas), {self.abierta_a.pk, self.abierta_b.pk, self.validada_a.pk})
        self.assertEqual(self.ids(self.client.get(ruta, {"estado": "VALIDADA"})), {self.validada_a.pk})
        self.assertEqual(self.ids(self.client.get(ruta, {"instrumento": "alf"})), {self.abierta_a.pk})
        self.assertEqual(
            self.ids(self.client.get(ruta, {"corredora": self.corredora_b.pk, "estado": ""})), {self.abierta_b.pk},
        )
        invalido = self.client.get(ruta, {"estado": "OTRO"})
        self.assertEqual(invalido.context["registros"], [])
        self.assertContains(invalido, "Revisa los filtros indicados.")

    def test_respeta_el_ambito_de_calificaciones_visibles(self):
        # La versión BOLSA queda oculta si existe la CORREDOR (RF-12): sus alertas también.
        bolsa = crear_calificacion(self.admin, self.corredora_a, 2025, {8: Decimal("0.2")}, instrumento="ALFA", origen="BOLSA")
        oculta = self.alerta(bolsa)
        respuesta = self.client.get(reverse("alertas"))
        self.assertNotIn(oculta.pk, self.ids(respuesta))
        respuesta = self.client.post(
            reverse("alerta_resolver", args=[oculta.pk]), {"accion": "validar", "comentario": "x"},
        )
        self.assertEqual(respuesta.status_code, 404)

    def test_validar_exige_comentario(self):
        ruta = reverse("alerta_resolver", args=[self.abierta_a.pk])
        respuesta = self.client.post(ruta, {"accion": "validar", "comentario": "   "})
        self.assertRedirects(respuesta, f"{reverse('alertas')}?error=comentario")
        self.assertContains(self.client.get(respuesta.url), alertas.MENSAJE_COMENTARIO)
        self.abierta_a.refresh_from_db()
        self.assertEqual(self.abierta_a.estado, "ABIERTA")
        self.assertFalse(BitacoraAuditoria.objects.filter(accion=auditoria.VALIDAR_ALERTA).exists())

    def test_validar_y_corregir_dejan_evento(self):
        for alerta, accion, estado in (
            (self.abierta_a, "validar", "VALIDADA"), (self.abierta_b, "corregir", "CORREGIDA"),
        ):
            with self.subTest(accion=accion):
                respuesta = self.client.post(
                    reverse("alerta_resolver", args=[alerta.pk]), {"accion": accion, "comentario": "Revisado con la corredora"},
                )
                self.assertRedirects(respuesta, f"{reverse('alertas')}?aviso={estado.lower()}")
                alerta.refresh_from_db()
                self.assertEqual((alerta.estado, alerta.resuelta_por, alerta.comentario), (estado, self.analista, "Revisado con la corredora"))
                self.assertIsNotNone(alerta.resuelta_en)
                evento = BitacoraAuditoria.objects.get(accion=auditoria.VALIDAR_ALERTA, calificacion_id=alerta.calificacion_id)
                self.assertEqual(evento.origen, auditoria.ORIGEN_MANUAL)
                self.assertEqual(evento.usuario, self.analista)
                self.assertEqual(evento.valor_nuevo["estado"], estado)
                # El estado de la calificación no cambia solo.
                alerta.calificacion.refresh_from_db()
                self.assertEqual(alerta.calificacion.estado, "EN_REVISION")
        # Una alerta ya resuelta no se vuelve a resolver.
        respuesta = self.client.post(
            reverse("alerta_resolver", args=[self.abierta_a.pk]), {"accion": "corregir", "comentario": "otra vez"},
        )
        self.assertRedirects(respuesta, f"{reverse('alertas')}?error=resuelta")
        self.assertEqual(BitacoraAuditoria.objects.filter(accion=auditoria.VALIDAR_ALERTA).count(), 2)

    def test_accion_invalida_y_solo_post(self):
        ruta = reverse("alerta_resolver", args=[self.abierta_a.pk])
        self.assertRedirects(self.client.post(ruta, {"accion": "borrar", "comentario": "x"}), f"{reverse('alertas')}?error=accion")
        self.assertEqual(self.client.get(ruta).status_code, 405)

    def test_fallo_de_bitacora_al_resolver_no_cambia_la_alerta(self):
        with mock.patch.object(auditoria, "registrar_evento", side_effect=DatabaseError("caída")), \
                self.assertLogs("portal.operacion", "ERROR"):
            respuesta = self.client.post(
                reverse("alerta_resolver", args=[self.abierta_a.pk]), {"accion": "validar", "comentario": "ok"},
            )
        self.assertRedirects(respuesta, f"{reverse('alertas')}?error=auditoria")
        self.abierta_a.refresh_from_db()
        self.assertEqual((self.abierta_a.estado, self.abierta_a.resuelta_por), ("ABIERTA", None))

    def test_admin_puede_resolver(self):
        iniciar_sesion(self.client, self.admin)
        self.client.post(reverse("alerta_resolver", args=[self.abierta_a.pk]), {"accion": "validar", "comentario": "ok"})
        self.abierta_a.refresh_from_db()
        self.assertEqual(self.abierta_a.resuelta_por, self.admin)

    def test_corredor_y_auditor_reciben_403(self):
        for rol in ("CORREDOR", "AUDITOR"):
            with self.subTest(rol=rol):
                iniciar_sesion(self.client, crear_usuario(rol))
                self.assertEqual(self.client.get(reverse("alertas")).status_code, 403)
                respuesta = self.client.post(
                    reverse("alerta_resolver", args=[self.abierta_a.pk]), {"accion": "validar", "comentario": "x"},
                )
                self.assertEqual(respuesta.status_code, 403)
        self.abierta_a.refresh_from_db()
        self.assertEqual(self.abierta_a.estado, "ABIERTA")


class BloqueoEnSesionTests(TestCase):
    def test_bloqueo_manual_cierra_la_sesion_con_mensaje(self):
        usuario = iniciar_sesion(self.client, crear_usuario("ANALISTA"))
        usuario.bloqueado = True
        usuario.save()
        respuesta = self.client.get(reverse("inicio"))
        self.assertRedirects(respuesta, f"{reverse('acceso')}?error=bloqueada")
        self.assertContains(self.client.get(respuesta.url), MENSAJE_BLOQUEADA)

    def test_usuario_desactivado_vuelve_al_acceso_sin_mensaje_de_bloqueo(self):
        usuario = iniciar_sesion(self.client, crear_usuario("ANALISTA"))
        usuario.is_active = False
        usuario.save()
        respuesta = self.client.get(reverse("inicio"))
        self.assertRedirects(respuesta, reverse("acceso"))
        self.assertNotContains(self.client.get(respuesta.url), MENSAJE_BLOQUEADA)


class FiltroBitacoraTests(TestCase):
    def test_filtro_ofrece_las_acciones_de_reportes_y_alertas(self):
        self.assertIn(auditoria.ORIGEN_REPORTES, auditoria.ORIGENES)
        iniciar_sesion(self.client, crear_usuario("ADMIN"))
        respuesta = self.client.get(reverse("bitacora"))
        for accion in (auditoria.GENERAR_REPORTE, auditoria.ALERTA, auditoria.VALIDAR_ALERTA):
            self.assertContains(respuesta, f'<option value="{accion}">')
        self.assertEqual(self.client.get(reverse("bitacora"), {"accion": "GENERAR_REPORTE"}).status_code, 200)
