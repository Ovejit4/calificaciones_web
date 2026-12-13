"""Estáticos en producción con WhiteNoise (E1).

Con DEBUG=False Django no sirve /static/: lo hace WhiteNoiseMiddleware, que
responde antes de que RequiereSesion revise la sesión. Se prueba sin
collectstatic (WHITENOISE_USE_FINDERS), como corre en Vercel.
"""
from importlib.util import find_spec
from unittest import skipUnless

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

HAY_WHITENOISE = find_spec("whitenoise") is not None
MIDDLEWARE_WHITENOISE = "whitenoise.middleware.WhiteNoiseMiddleware"
ESTATICOS = {
    "/static/portal/base.css": "text/css",
    "/static/vendor/bootstrap/bootstrap.min.css": "text/css",
}


class ConfiguracionEstaticosTests(SimpleTestCase):
    def test_static_root_y_finders(self):
        self.assertEqual(settings.STATIC_ROOT, settings.BASE_DIR / "staticfiles")
        self.assertTrue(settings.WHITENOISE_USE_FINDERS)

    @skipUnless(HAY_WHITENOISE, "whitenoise no está instalado")
    def test_whitenoise_va_justo_despues_de_security_y_antes_de_la_sesion(self):
        orden = settings.MIDDLEWARE
        self.assertEqual(orden.index(MIDDLEWARE_WHITENOISE), orden.index("django.middleware.security.SecurityMiddleware") + 1)
        self.assertLess(orden.index(MIDDLEWARE_WHITENOISE), orden.index("calificaciones.permisos.RequiereSesion"))


@skipUnless(HAY_WHITENOISE, "whitenoise no está instalado")
@override_settings(DEBUG=False, SECURE_SSL_REDIRECT=True, SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"))
class EstaticosProduccionTests(TestCase):
    """Como en Vercel: DEBUG=False y HTTPS informado por el proxy."""

    def get(self, ruta):
        return self.client.get(ruta, HTTP_X_FORWARDED_PROTO="https")

    def test_estaticos_responden_200_sin_sesion(self):
        for ruta, tipo in ESTATICOS.items():
            with self.subTest(ruta=ruta):
                respuesta = self.get(ruta)
                self.assertEqual(respuesta.status_code, 200)
                self.assertTrue(respuesta["Content-Type"].startswith(tipo))
                self.assertGreater(len(b"".join(respuesta.streaming_content)), 0)
                # Las cabeceras de seguridad también se aplican a los estáticos.
                self.assertEqual(respuesta["X-Content-Type-Options"], "nosniff")

    def test_estatico_inexistente_responde_404_y_no_pide_sesion(self):
        respuesta = self.get("/static/portal/no-existe.css")
        self.assertEqual(respuesta.status_code, 404)

    def test_las_pantallas_siguen_exigiendo_sesion(self):
        self.assertRedirects(self.get(reverse("inicio")), reverse("acceso"), fetch_redirect_response=False)

    def test_sin_https_se_redirige_antes_de_servir(self):
        respuesta = self.client.get("/static/portal/base.css")
        self.assertEqual(respuesta.status_code, 301)
        self.assertTrue(respuesta["Location"].startswith("https://"))
