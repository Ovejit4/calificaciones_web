"""Pruebas de seguridad: PU-05 (contraseñas), PS-01 (inyección en filtros) y
configuración de producción (check --deploy, informe 6.3)."""
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from . import auditoria
from .models import BitacoraAuditoria, CalificacionTributaria, Usuario
from .sesion_pruebas import crear_usuario, iniciar_sesion

INYECCION_SQL = "' OR '1'='1"
INYECCION_HTML = "<script>alert(1)</script>"


class ContrasenasTests(TestCase):
    """PU-05: la aplicación no guarda contraseñas; las valida Supabase Auth."""

    def test_el_modelo_usuario_no_tiene_campo_de_contrasena(self):
        nombres = {campo.name.lower() for campo in Usuario._meta.get_fields()}
        for prohibido in ("password", "contrasena", "contraseña", "clave", "hash"):
            self.assertFalse(any(prohibido in nombre for nombre in nombres), prohibido)
        # Tampoco hay tabla auth_user propia de Django.
        self.assertNotIn("django.contrib.auth", settings.INSTALLED_APPS)

    def test_hasher_por_defecto_es_pbkdf2(self):
        self.assertEqual(settings.PASSWORD_HASHERS[0], "django.contrib.auth.hashers.PBKDF2PasswordHasher")

    @mock.patch("calificaciones.acceso.validar_en_supabase")
    def test_el_ingreso_delega_en_supabase_y_no_guarda_la_contrasena(self, validar):
        usuario = crear_usuario("ANALISTA", rut="12345678-5")
        validar.return_value = str(usuario.auth_user_id)
        clave = "Clave-Unica-De-Prueba-987"
        respuesta = self.client.post(reverse("ingresar"), {
            "rut": "12.345.678-5", "contrasena": clave,
        })
        self.assertRedirects(respuesta, reverse("inicio"), fetch_redirect_response=False)
        validar.assert_called_once_with(usuario.email, clave)
        # La contraseña no queda en la sesión, ni en el usuario, ni en la bitácora.
        for sesion in Session.objects.all():
            self.assertNotIn(clave, str(sesion.get_decoded()))
        fila = Usuario.objects.filter(pk=usuario.pk).values().get()
        self.assertNotIn(clave, str(fila))
        self.assertFalse(any(clave in str(evento) for evento in BitacoraAuditoria.objects.values()))


class InyeccionEnFiltrosTests(TestCase):
    """PS-01: los filtros no fallan, no devuelven datos de más y escapan la salida."""

    def setUp(self):
        self.admin = iniciar_sesion(self.client, crear_usuario("ADMIN", nombre="Admin Uno"))
        self.analista = crear_usuario("ANALISTA", nombre="Analista Dos")
        CalificacionTributaria(
            corredora=self.admin.corredora, ejercicio=2025, mercado="Santiago", instrumento="INST-1",
            secuencia=1, origen="CORREDOR", estado="PENDIENTE", rut_inversionista="11111111-1",
        ).guardar_con_factores({8: Decimal("0.1")}, usuario=self.admin)

    def comprobar_salida(self, respuesta):
        self.assertEqual(respuesta.status_code, 200)
        contenido = respuesta.content.decode()
        self.assertNotIn(INYECCION_HTML, contenido)
        self.assertNotIn("<script>alert", contenido)

    def test_filtros_de_calificaciones(self):
        for valor in (INYECCION_SQL, INYECCION_HTML):
            for campo in ("ejercicio", "mercado", "instrumento", "origen", "corredora", "estado"):
                with self.subTest(campo=campo, valor=valor):
                    respuesta = self.client.get(reverse("calificaciones"), {campo: valor})
                    self.comprobar_salida(respuesta)
                    # Un valor fuera de las opciones invalida el filtro: no lista nada.
                    self.assertEqual(respuesta.context["registros"], [])

    def test_filtro_de_instrumento_encuentra_por_parte_del_nombre(self):
        respuesta = self.client.get(reverse("calificaciones"), {"instrumento": "inst"})
        self.assertEqual([r.instrumento for r in respuesta.context["registros"]], ["INST-1"])

    def test_filtro_de_bitacora(self):
        for valor in (INYECCION_SQL, INYECCION_HTML):
            with self.subTest(valor=valor):
                respuesta = self.client.get(reverse("bitacora"), {"usuario": valor})
                self.comprobar_salida(respuesta)
                self.assertEqual(respuesta.context["total"], 0)
                if valor == INYECCION_HTML:
                    self.assertContains(respuesta, "&lt;script&gt;alert(1)&lt;/script&gt;")
                exportado = self.client.get(reverse("bitacora_exportar"), {"usuario": valor})
                self.assertEqual(exportado.status_code, 200)
                self.assertEqual(len(exportado.content.decode("utf-8-sig").strip().splitlines()), 1)
            with self.subTest(valor=valor, campo="accion"):
                self.comprobar_salida(self.client.get(reverse("bitacora"), {"accion": valor}))

    def test_filtro_de_usuarios(self):
        for valor in (INYECCION_SQL, INYECCION_HTML):
            with self.subTest(valor=valor):
                respuesta = self.client.get(reverse("usuarios"), {"buscar": valor})
                self.comprobar_salida(respuesta)
                self.assertEqual(respuesta.context["registros"], [])
        # Con un nombre real sí encuentra (el filtro funciona).
        respuesta = self.client.get(reverse("usuarios"), {"buscar": "Analista Dos"})
        self.assertEqual([u.pk for u in respuesta.context["registros"]], [self.analista.pk])

    def test_dato_guardado_con_html_se_muestra_escapado(self):
        crear_usuario("AUDITOR", nombre=INYECCION_HTML)
        respuesta = self.client.get(reverse("usuarios"))
        self.comprobar_salida(respuesta)
        self.assertContains(respuesta, "&lt;script&gt;alert(1)&lt;/script&gt;")
        auditoria.registrar_evento(self.admin, auditoria.CREAR, INYECCION_HTML)
        self.comprobar_salida(self.client.get(reverse("bitacora")))


class ConfiguracionProduccionTests(TestCase):
    """Informe 6.3 / OWASP A05: check --deploy sin advertencias en producción."""

    @override_settings(
        DEBUG=False,
        SECRET_KEY="clave-de-prueba-larga-y-aleatoria-" + "x9Kq2LmZ7vT4pR8wN3bY6cH1dF5gJ0sA",
        SESSION_COOKIE_SECURE=True,
        CSRF_COOKIE_SECURE=True,
        SECURE_SSL_REDIRECT=True,
        SECURE_HSTS_SECONDS=31536000,
        SECURE_HSTS_INCLUDE_SUBDOMAINS=True,
        SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"),
    )
    def test_check_deploy_sin_advertencias(self):
        # Mismos valores que settings.py aplica cuando DJANGO_DEBUG no es 1.
        salida, errores = StringIO(), StringIO()
        call_command("check", deploy=True, stdout=salida, stderr=errores)
        texto = salida.getvalue() + errores.getvalue()
        self.assertIn("System check identified no issues", texto)
        self.assertNotIn("WARNINGS", texto)

    def test_cabeceras_de_seguridad(self):
        respuesta = self.client.get(reverse("acceso"))
        self.assertEqual(respuesta["X-Frame-Options"], "DENY")
        self.assertEqual(respuesta["X-Content-Type-Options"], "nosniff")
        self.assertEqual(respuesta["Referrer-Policy"], "same-origin")

    @override_settings(SECURE_SSL_REDIRECT=True, SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"))
    def test_cron_detras_del_proxy_https_no_se_redirige(self):
        # Vercel llama por HTTP interno con X-Forwarded-Proto: https.
        with mock.patch.dict("os.environ", {"CRON_SECRET": "secreto-cron"}), \
                mock.patch("calificaciones.respaldos.motivo_omitir_programado", return_value="fuera de hora"):
            respuesta = self.client.get(
                reverse("respaldo_programado"),
                HTTP_AUTHORIZATION="Bearer secreto-cron", HTTP_X_FORWARDED_PROTO="https",
            )
            sin_proxy = self.client.get(reverse("respaldo_programado"))
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json()["estado"], "omitido")
        self.assertEqual(sin_proxy.status_code, 301)
