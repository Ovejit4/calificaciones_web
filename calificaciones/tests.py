from unittest import mock

from django.conf import settings
from django.contrib.sessions.models import Session
from django.test import TestCase
from django.urls import reverse

from .permisos import COOKIE_SESION_INICIADA, PERMISOS, puede_ver
from .sesion_pruebas import crear_usuario, iniciar_sesion

# Acciones del mantenedor: tienen permiso propio pero no son pantallas del menú
# (editar y eliminar además requieren un id). Se prueban en tests_mantenedor.
ACCIONES_MANTENEDOR = {
    "calificacion_nueva", "calificacion_editar", "calificacion_eliminar", "carga_confirmar",
    # Administración y exportación: se prueban en tests_admin y tests_bitacora_consulta.
    "usuario_nuevo", "usuario_editar", "usuario_accion",
    "corredora_nueva", "corredora_editar", "corredora_eliminar", "bitacora_exportar",
    # Generar (POST) y descargar (requiere id) reportes: se prueban en tests_reportes.
    "reporte_generar", "reporte_descargar",
    # Resolver alertas (POST con id): se prueba en tests_alertas.
    "alerta_resolver",
    # Respaldar, reintentar y restaurar (POST o con id): se prueban en tests_respaldos.
    "respaldo_crear", "respaldo_reintentar", "respaldo_restaurar",
}
PANTALLAS = tuple(pagina for pagina in PERMISOS if pagina not in ACCIONES_MANTENEDOR)


class SinSesionTests(TestCase):
    def test_pantallas_internas_redirigen_al_acceso(self):
        for pantalla in PANTALLAS:
            with self.subTest(pantalla=pantalla):
                self.assertRedirects(
                    self.client.get(reverse(pantalla)), reverse("acceso"), fetch_redirect_response=False,
                )

    def test_acceso_es_publico_y_no_crea_sesion(self):
        respuesta = self.client.get(reverse("acceso"))
        self.assertEqual(respuesta.status_code, 200)
        self.assertNotIn(settings.SESSION_COOKIE_NAME, respuesta.cookies)
        self.assertNotContains(respuesta, "Sesión expirada")

    def test_sesion_expirada_muestra_aviso(self):
        self.client.cookies[COOKIE_SESION_INICIADA] = "1"
        self.client.cookies[settings.SESSION_COOKIE_NAME] = "clave-que-ya-no-existe"
        respuesta = self.client.get(reverse("calificaciones"), follow=True)
        self.assertRedirects(respuesta, reverse("acceso"))
        self.assertContains(respuesta, "Sesión expirada, ingrese nuevamente")
        # El aviso se muestra una sola vez.
        self.assertNotContains(self.client.get(reverse("acceso")), "Sesión expirada")


@mock.patch("calificaciones.acceso.validar_en_supabase")
class IngresoTests(TestCase):
    def setUp(self):
        self.usuario = crear_usuario("ANALISTA")

    def ingresar(self, rol):
        return self.client.post(reverse("ingresar"), {
            "rol": rol, "correo": self.usuario.email, "contrasena": "secreta",
        }, follow=True)

    def test_ingreso_correcto_crea_sesion_en_base_de_datos(self, validar):
        validar.return_value = str(self.usuario.auth_user_id)
        respuesta = self.ingresar("ANALISTA")
        self.assertRedirects(respuesta, reverse("inicio"))
        self.assertEqual(Session.objects.count(), 1)
        self.assertContains(respuesta, self.usuario.nombre)

    def test_credenciales_invalidas(self, validar):
        validar.return_value = None
        respuesta = self.ingresar("ANALISTA")
        self.assertContains(respuesta, "Credenciales inválidas")
        self.assertEqual(Session.objects.count(), 0)

    def test_perfil_distinto_al_registrado(self, validar):
        validar.return_value = str(self.usuario.auth_user_id)
        respuesta = self.ingresar("ADMIN")
        self.assertContains(respuesta, "No tiene acceso con el perfil seleccionado")
        self.assertNotContains(respuesta, "Credenciales inválidas")
        self.assertEqual(Session.objects.count(), 0)

    def test_usuario_inactivo_no_ingresa(self, validar):
        self.usuario.is_active = False
        self.usuario.save()
        validar.return_value = str(self.usuario.auth_user_id)
        self.assertContains(self.ingresar("ANALISTA"), "Credenciales inválidas")


class PermisosPorRolTests(TestCase):
    def test_matriz_de_privilegios(self):
        esperado = {
            "ADMIN": set(PANTALLAS),
            "ANALISTA": {"inicio", "calificaciones", "declaraciones", "calculo", "carga", "alertas", "reportes"},
            "CORREDOR": {"inicio", "calificaciones", "declaraciones", "carga"},
            "AUDITOR": {"inicio", "calificaciones", "declaraciones", "reportes", "bitacora"},
        }
        for rol, pantallas in esperado.items():
            self.assertEqual({p for p in PANTALLAS if puede_ver(rol, p)}, pantallas, rol)

    def test_cada_rol_recibe_200_o_403_segun_la_matriz(self):
        for rol in ("ADMIN", "ANALISTA", "CORREDOR", "AUDITOR"):
            iniciar_sesion(self.client, crear_usuario(rol))
            for pantalla in PANTALLAS:
                with self.subTest(rol=rol, pantalla=pantalla):
                    estado = self.client.get(reverse(pantalla)).status_code
                    self.assertEqual(estado, 200 if puede_ver(rol, pantalla) else 403)

    def test_auditor_no_puede_cargar(self):
        iniciar_sesion(self.client, crear_usuario("AUDITOR"))
        with self.assertLogs("calificaciones.permisos", "WARNING") as registro:
            respuesta = self.client.get(reverse("carga"))
        self.assertEqual(respuesta.status_code, 403)
        self.assertTemplateUsed(respuesta, "403.html")
        self.assertContains(respuesta, "Acceso denegado", status_code=403)
        self.assertIn("pagina=carga", registro.output[0])
        # Tampoco por POST.
        self.assertEqual(self.client.post(reverse("carga")).status_code, 403)

    def test_corredor_no_puede_administrar_usuarios(self):
        iniciar_sesion(self.client, crear_usuario("CORREDOR"))
        self.assertEqual(self.client.get(reverse("usuarios")).status_code, 403)

    def test_no_confia_en_el_rol_guardado_en_la_sesion(self):
        usuario = iniciar_sesion(self.client, crear_usuario("CORREDOR"))
        sesion = self.client.session
        sesion["rol"] = "ADMIN"
        sesion.save()
        self.assertEqual(self.client.get(reverse("usuarios")).status_code, 403)
        self.assertEqual(self.client.session["rol"], usuario.rol)

    def test_cambio_de_rol_rige_en_la_siguiente_solicitud(self):
        usuario = iniciar_sesion(self.client, crear_usuario("ANALISTA"))
        self.assertEqual(self.client.get(reverse("carga")).status_code, 200)
        usuario.rol = "AUDITOR"
        usuario.save()
        self.assertEqual(self.client.get(reverse("carga")).status_code, 403)
        self.assertEqual(self.client.get(reverse("bitacora")).status_code, 200)

    def test_usuario_inactivo_pierde_acceso(self):
        usuario = iniciar_sesion(self.client, crear_usuario("ADMIN"))
        self.assertEqual(self.client.get(reverse("inicio")).status_code, 200)
        usuario.is_active = False
        usuario.save()
        self.assertRedirects(self.client.get(reverse("inicio")), reverse("acceso"), fetch_redirect_response=False)
        self.assertEqual(Session.objects.count(), 0)
        usuario.is_active = True
        usuario.save()
        self.assertEqual(self.client.get(reverse("inicio")).status_code, 302)


class CierreDeSesionTests(TestCase):
    def test_cerrar_sesion_invalida_la_cookie(self):
        iniciar_sesion(self.client, crear_usuario("ADMIN"))
        cookie_anterior = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        respuesta = self.client.post(reverse("salir"))
        self.assertRedirects(respuesta, reverse("acceso"), fetch_redirect_response=False)
        self.assertFalse(Session.objects.filter(session_key=cookie_anterior).exists())
        # Reutilizar la cookie anterior ya no da acceso.
        self.client.cookies[settings.SESSION_COOKIE_NAME] = cookie_anterior
        self.assertEqual(self.client.get(reverse("inicio")).status_code, 302)
        acceso = self.client.get(reverse("acceso"))
        self.assertNotContains(acceso, "Sesión expirada")

    def test_salir_solo_acepta_post(self):
        iniciar_sesion(self.client, crear_usuario("ADMIN"))
        self.assertEqual(self.client.get(reverse("salir")).status_code, 405)
        self.assertEqual(self.client.get(reverse("inicio")).status_code, 200)


class MenuPorRolTests(TestCase):
    def test_menu_muestra_solo_opciones_permitidas(self):
        for rol in ("ADMIN", "ANALISTA", "CORREDOR", "AUDITOR"):
            iniciar_sesion(self.client, crear_usuario(rol))
            respuesta = self.client.get(reverse("inicio"))
            with self.subTest(rol=rol):
                self.assertContains(respuesta, "Cerrar sesión")
                self.assertNotContains(respuesta, f'href="{reverse("acceso")}"')
                for pantalla in PANTALLAS:
                    enlace = f'class="nav-item" href="{reverse(pantalla)}"'
                    if pantalla == "inicio":
                        continue
                    if puede_ver(rol, pantalla):
                        self.assertContains(respuesta, enlace)
                    else:
                        self.assertNotContains(respuesta, f'href="{reverse(pantalla)}"')
                self.assertEqual(
                    "Administración" in respuesta.content.decode(),
                    rol in ("ADMIN", "AUDITOR"),
                )


class PaginasDeErrorTests(TestCase):
    def test_404_usa_la_plantilla_del_portal(self):
        respuesta = self.client.get("/no-existe/")
        self.assertEqual(respuesta.status_code, 404)
        self.assertTemplateUsed(respuesta, "404.html")
