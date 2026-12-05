"""Bloqueo por intentos fallidos (RF-04, D-13) y bloqueo manual (RF-51)."""
from datetime import timedelta
from unittest import mock

from django.contrib.sessions.models import Session
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import auditoria
from .acceso import DURACION_BLOQUEO, MAX_INTENTOS, MENSAJE_BLOQUEADA
from .models import BitacoraAuditoria
from .sesion_pruebas import crear_usuario


@mock.patch("calificaciones.acceso.validar_en_supabase")
class BloqueoPorIntentosTests(TestCase):
    def setUp(self):
        self.usuario = crear_usuario("ANALISTA")

    def ingresar(self, correo=None):
        return self.client.post(reverse("ingresar"), {
            "rol": "ANALISTA", "correo": correo or self.usuario.email, "contrasena": "x",
        }, follow=True)

    def fallar(self, validar, veces):
        validar.return_value = None
        for _ in range(veces):
            respuesta = self.ingresar()
        return respuesta

    def test_cinco_fallos_bloquean_aunque_la_clave_sea_correcta(self, validar):
        self.assertContains(self.fallar(validar, MAX_INTENTOS - 1), "Credenciales inválidas")
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.intentos_fallidos, MAX_INTENTOS - 1)
        with self.assertLogs("calificaciones.acceso", "WARNING"):
            self.assertContains(self.fallar(validar, 1), MENSAJE_BLOQUEADA)
        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.esta_bloqueado())
        evento = BitacoraAuditoria.objects.get(accion=auditoria.BLOQUEO)
        self.assertEqual(evento.origen, auditoria.ORIGEN_SEGURIDAD)
        self.assertEqual(evento.usuario, self.usuario)
        # Con la clave correcta tampoco entra mientras dure el bloqueo.
        validar.reset_mock()
        validar.return_value = str(self.usuario.auth_user_id)
        self.assertContains(self.ingresar(), MENSAJE_BLOQUEADA)
        validar.assert_not_called()
        self.assertEqual(Session.objects.count(), 0)

    def test_los_intentos_se_cuentan_por_correo_sin_distinguir_mayusculas(self, validar):
        validar.return_value = None
        self.ingresar(self.usuario.email.upper())
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.intentos_fallidos, 1)

    def test_se_desbloquea_pasados_15_minutos(self, validar):
        with self.assertLogs("calificaciones.acceso", "WARNING"):
            self.fallar(validar, MAX_INTENTOS)
        validar.return_value = str(self.usuario.auth_user_id)
        casi = timezone.now() + DURACION_BLOQUEO - timedelta(minutes=1)
        with mock.patch("django.utils.timezone.now", return_value=casi):
            self.assertContains(self.ingresar(), MENSAJE_BLOQUEADA)
        despues = timezone.now() + DURACION_BLOQUEO + timedelta(seconds=1)
        with mock.patch("django.utils.timezone.now", return_value=despues):
            self.assertRedirects(self.ingresar(), reverse("inicio"))
        self.usuario.refresh_from_db()
        self.assertEqual((self.usuario.intentos_fallidos, self.usuario.bloqueado_hasta), (0, None))

    def test_ingreso_exitoso_reinicia_el_contador(self, validar):
        self.fallar(validar, MAX_INTENTOS - 1)
        validar.return_value = str(self.usuario.auth_user_id)
        self.assertRedirects(self.ingresar(), reverse("inicio"))
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.intentos_fallidos, 0)
        self.client.post(reverse("salir"))
        # Tras reiniciar, hacen falta otros 5 fallos para bloquear.
        self.assertContains(self.fallar(validar, MAX_INTENTOS - 1), "Credenciales inválidas")
        self.usuario.refresh_from_db()
        self.assertFalse(self.usuario.esta_bloqueado())

    def test_bloqueo_manual_impide_ingresar(self, validar):
        self.usuario.bloqueado = True
        self.usuario.save()
        validar.return_value = str(self.usuario.auth_user_id)
        self.assertContains(self.ingresar(), MENSAJE_BLOQUEADA)
        self.assertEqual(Session.objects.count(), 0)

    def test_correo_desconocido_no_falla(self, validar):
        validar.return_value = None
        self.assertContains(self.ingresar("nadie@prueba.cl"), "Credenciales inválidas")
        self.assertFalse(BitacoraAuditoria.objects.exists())
