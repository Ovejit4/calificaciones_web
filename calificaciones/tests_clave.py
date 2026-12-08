from unittest import mock
from urllib.error import HTTPError

from django.test import TestCase
from django.urls import reverse

from . import clave

ENTORNO = {"SUPABASE_URL": "https://ejemplo.supabase.co", "SUPABASE_KEY": "clave-publica"}
NUEVA = "x" * clave.LARGO_MINIMO


@mock.patch.dict("os.environ", ENTORNO)
@mock.patch.object(clave, "urlopen")
class DefinirClaveTests(TestCase):
    def enviar(self, **extra):
        datos = {"token": "token-del-enlace", "contrasena": NUEVA, "confirmacion": NUEVA}
        datos.update(extra)
        return self.client.post(reverse("definir_clave"), datos)

    def test_se_abre_sin_sesion(self, urlopen):
        self.assertContains(self.client.get(reverse("definir_clave")), "Define tu contraseña")

    def test_guarda_con_el_token_del_enlace(self, urlopen):
        respuesta = self.enviar()
        self.assertRedirects(respuesta, reverse("acceso") + "?aviso=clave")
        peticion = urlopen.call_args.args[0]
        self.assertEqual(peticion.full_url, "https://ejemplo.supabase.co/auth/v1/user")
        self.assertEqual(peticion.get_method(), "PUT")
        self.assertEqual(peticion.get_header("Authorization"), "Bearer token-del-enlace")

    def test_datos_invalidos_no_llaman_a_supabase(self, urlopen):
        for extra, mensaje in (
            ({"token": ""}, clave.MENSAJE_ENLACE),
            ({"contrasena": "x", "confirmacion": "x"}, clave.MENSAJE_CORTA),
            ({"confirmacion": NUEVA + "y"}, clave.MENSAJE_DISTINTAS),
        ):
            with self.subTest(mensaje=mensaje):
                self.assertContains(self.enviar(**extra), mensaje)
        urlopen.assert_not_called()

    def test_enlace_vencido(self, urlopen):
        urlopen.side_effect = HTTPError("u", 403, "x", {}, None)
        self.assertContains(self.enviar(), clave.MENSAJE_ENLACE)
