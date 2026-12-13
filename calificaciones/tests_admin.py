"""Administración de usuarios y corredoras (RF-38, RF-51, RF-52, RF-53)."""
import io
import json
import uuid
from unittest import mock
from urllib.error import HTTPError

from django.contrib.sessions.models import Session
from django.db import DatabaseError
from django.test import TestCase
from django.urls import reverse

from . import auditoria, supabase_auth
from .models import BitacoraAuditoria, CalificacionTributaria, Corredora, Usuario
from .sesion_pruebas import crear_usuario, iniciar_sesion
from .validadores import _calcular_dv

ENTORNO_SUPABASE = {"SUPABASE_URL": "https://ejemplo.supabase.co", "SUPABASE_SERVICE_KEY": "clave-servicio"}


def rut_valido(cuerpo):
    return f"{cuerpo}-{_calcular_dv(str(cuerpo))}"


def con_puntos(rut):
    cuerpo, dv = rut.split("-")
    return f"{int(cuerpo):,}".replace(",", ".") + f"-{dv}"


class BaseAdmin(TestCase):
    def setUp(self):
        self.admin = iniciar_sesion(self.client, crear_usuario("ADMIN", nombre="Admin Principal"))
        self.corredora = self.admin.corredora
        self.otra = Corredora.objects.create(rut=rut_valido(77111222), razon_social="Corredora Andes", mercado="Lima")

    def eventos(self, accion):
        return BitacoraAuditoria.objects.filter(accion=accion, origen=auditoria.ORIGEN_ADMINISTRACION)


@mock.patch.object(supabase_auth, "enviar_recuperacion")
@mock.patch.object(supabase_auth, "eliminar_usuario_auth")
@mock.patch.object(supabase_auth, "crear_usuario_auth")
class AltaUsuarioTests(BaseAdmin):
    def datos(self, **extra):
        datos = {
            "nombre": "Ana Pérez", "rut": con_puntos(rut_valido(15123456)), "email": "Ana@Nuam.cl",
            "rol": "ANALISTA", "corredora": str(self.corredora.pk),
        }
        datos.update(extra)
        return datos

    def test_crea_usuario_en_supabase_con_rut_normalizado_y_evento(self, crear, eliminar, recuperar):
        auth_id = str(uuid.uuid4())
        crear.return_value = auth_id
        respuesta = self.client.post(reverse("usuario_nuevo"), self.datos())
        self.assertRedirects(respuesta, reverse("usuarios") + "?aviso=creado", fetch_redirect_response=False)
        nuevo = Usuario.objects.get(email="ana@nuam.cl")
        self.assertEqual(nuevo.rut, rut_valido(15123456))
        self.assertEqual(str(nuevo.auth_user_id), auth_id)
        self.assertEqual(nuevo.creado_por, self.admin)
        crear.assert_called_once_with("ana@nuam.cl", "Ana Pérez")
        recuperar.assert_called_once_with("ana@nuam.cl", "http://testserver/clave/")
        eliminar.assert_not_called()
        evento = self.eventos(auditoria.ALTA_USUARIO).get()
        self.assertEqual(evento.usuario, self.admin)
        self.assertEqual(evento.valor_nuevo["usuario_id"], nuevo.pk)
        self.assertEqual(evento.valor_nuevo["rol"], "ANALISTA")

    def test_rut_invalido_o_duplicado_no_llama_a_supabase(self, crear, eliminar, recuperar):
        crear_usuario("CORREDOR", rut=rut_valido(15123456), email="otro@nuam.cl")
        for datos, mensaje in (
            (self.datos(rut="12.345.678-9"), "RUT inválido."),
            (self.datos(), "Ya existe un usuario con este RUT."),
            (self.datos(rut=rut_valido(9876543), email="OTRO@nuam.cl"), "Ya existe un usuario con este correo."),
        ):
            with self.subTest(mensaje=mensaje):
                respuesta = self.client.post(reverse("usuario_nuevo"), datos)
                self.assertContains(respuesta, mensaje)
        crear.assert_not_called()
        self.assertFalse(self.eventos(auditoria.ALTA_USUARIO).exists())

    def test_sin_clave_de_servicio_muestra_mensaje_y_no_guarda(self, crear, eliminar, recuperar):
        crear.side_effect = supabase_auth.ErrorSupabaseAuth(supabase_auth.MENSAJE_SIN_CONFIGURAR)
        antes = Usuario.objects.count()
        respuesta = self.client.post(reverse("usuario_nuevo"), self.datos())
        self.assertContains(respuesta, "SUPABASE_SERVICE_KEY")
        self.assertEqual(Usuario.objects.count(), antes)
        self.assertFalse(self.eventos(auditoria.ALTA_USUARIO).exists())

    def test_fallo_de_bitacora_revierte_y_borra_la_cuenta_de_supabase(self, crear, eliminar, recuperar):
        crear.return_value = str(uuid.uuid4())
        antes = Usuario.objects.count()
        with mock.patch.object(auditoria, "registrar_evento", side_effect=DatabaseError("caída")), \
                self.assertLogs("calificaciones.vistas_admin", "ERROR"):
            respuesta = self.client.post(reverse("usuario_nuevo"), self.datos())
        self.assertContains(respuesta, "Error de Auditoría: No se puede completar la modificación sin registrar en la bitácora")
        self.assertEqual(Usuario.objects.count(), antes)
        eliminar.assert_called_once_with(crear.return_value)
        recuperar.assert_not_called()


class SupabaseAuthTests(TestCase):
    """Las llamadas HTTP a la Admin API se simulan (nunca salen a la red)."""

    def test_sin_clave_de_servicio_lanza_error_claro(self):
        with mock.patch.dict("os.environ", {"SUPABASE_URL": "https://x.supabase.co", "SUPABASE_SERVICE_KEY": ""}), \
                self.assertLogs("calificaciones.supabase_auth", "ERROR"):
            with self.assertRaisesMessage(supabase_auth.ErrorSupabaseAuth, "SUPABASE_SERVICE_KEY"):
                supabase_auth.crear_usuario_auth("a@b.cl", "A")

    @mock.patch.dict("os.environ", ENTORNO_SUPABASE)
    @mock.patch.object(supabase_auth, "urlopen")
    def test_crear_usuario_llama_a_la_admin_api(self, urlopen):
        urlopen.return_value.__enter__.return_value = io.BytesIO(b'{"id": "abc-123"}')
        self.assertEqual(supabase_auth.crear_usuario_auth("a@b.cl", "Ana"), "abc-123")
        peticion = urlopen.call_args.args[0]
        self.assertEqual(peticion.full_url, "https://ejemplo.supabase.co/auth/v1/admin/users")
        self.assertEqual(peticion.get_method(), "POST")
        self.assertEqual(peticion.get_header("Authorization"), "Bearer clave-servicio")
        self.assertEqual(json.loads(peticion.data)["email"], "a@b.cl")

    @mock.patch.dict("os.environ", ENTORNO_SUPABASE)
    @mock.patch.object(supabase_auth, "urlopen")
    def test_recuperacion_y_correo_ya_registrado(self, urlopen):
        urlopen.return_value.__enter__.return_value = io.BytesIO(b"{}")
        supabase_auth.enviar_recuperacion("a@b.cl", "https://nuam.example/clave/")
        self.assertEqual(
            urlopen.call_args.args[0].full_url,
            "https://ejemplo.supabase.co/auth/v1/recover?redirect_to=https%3A%2F%2Fnuam.example%2Fclave%2F",
        )
        urlopen.side_effect = HTTPError("u", 422, "x", {}, None)
        with self.assertLogs("calificaciones.supabase_auth", "ERROR"), \
                self.assertRaisesMessage(supabase_auth.ErrorSupabaseAuth, "ya está registrado"):
            supabase_auth.crear_usuario_auth("a@b.cl", "Ana")


class CambiosDeUsuarioTests(BaseAdmin):
    def setUp(self):
        super().setUp()
        self.analista = crear_usuario("ANALISTA", nombre="Bruno Soto")

    def accion(self, usuario, accion):
        return self.client.post(reverse("usuario_accion", args=[usuario.pk, accion]))

    def test_cambio_de_rol_y_corredora_deja_dos_eventos(self):
        respuesta = self.client.post(
            reverse("usuario_editar", args=[self.analista.pk]), {"rol": "AUDITOR", "corredora": self.otra.pk},
        )
        self.assertRedirects(respuesta, reverse("usuarios") + "?aviso=editado", fetch_redirect_response=False)
        self.analista.refresh_from_db()
        self.assertEqual((self.analista.rol, self.analista.corredora), ("AUDITOR", self.otra))
        rol = self.eventos(auditoria.CAMBIO_ROL).get()
        self.assertEqual(rol.valor_anterior, {"usuario_id": self.analista.pk, "rol": "ANALISTA"})
        self.assertEqual(rol.valor_nuevo, {"usuario_id": self.analista.pk, "rol": "AUDITOR"})
        self.assertEqual(self.eventos(auditoria.CAMBIO_CORREDORA).get().valor_nuevo["corredora_id"], self.otra.pk)

    def test_fallo_de_bitacora_no_cambia_el_rol(self):
        with mock.patch.object(auditoria, "registrar_evento", side_effect=DatabaseError("caída")), \
                self.assertLogs("calificaciones.vistas_admin", "ERROR"):
            respuesta = self.client.post(
                reverse("usuario_editar", args=[self.analista.pk]), {"rol": "AUDITOR", "corredora": self.corredora.pk},
            )
        self.assertContains(respuesta, "Error de Auditoría: No se puede completar la modificación sin registrar en la bitácora")
        self.analista.refresh_from_db()
        self.assertEqual(self.analista.rol, "ANALISTA")

    def test_admin_no_se_quita_el_rol_ni_se_desactiva_ni_bloquea(self):
        respuesta = self.client.post(
            reverse("usuario_editar", args=[self.admin.pk]), {"rol": "ANALISTA", "corredora": self.corredora.pk},
        )
        self.assertContains(respuesta, "No puede quitarse a sí mismo el rol de Administrador.")
        for accion in ("desactivar", "bloquear"):
            with self.subTest(accion=accion):
                respuesta = self.accion(self.admin, accion)
                self.assertRedirects(respuesta, reverse("usuarios") + "?error=propio", fetch_redirect_response=False)
        self.admin.refresh_from_db()
        self.assertEqual((self.admin.rol, self.admin.is_active, self.admin.bloqueado), ("ADMIN", True, False))
        self.assertFalse(BitacoraAuditoria.objects.filter(origen=auditoria.ORIGEN_ADMINISTRACION).exists())
        # Sí puede cambiar su propia corredora manteniendo el rol.
        self.client.post(reverse("usuario_editar", args=[self.admin.pk]), {"rol": "ADMIN", "corredora": self.otra.pk})
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.corredora, self.otra)

    def test_reactivar_una_cuenta_desactivada_queda_en_bitacora(self):
        self.accion(self.analista, "desactivar")
        self.assertContains(
            self.client.get(reverse("usuarios")),
            reverse("usuario_accion", args=[self.analista.pk, "reactivar"]),
        )
        respuesta = self.accion(self.analista, "reactivar")
        self.assertRedirects(respuesta, reverse("usuarios") + "?aviso=reactivar", fetch_redirect_response=False)
        self.analista.refresh_from_db()
        self.assertTrue(self.analista.is_active)
        evento = self.eventos(auditoria.REACTIVACION).get()
        self.assertEqual(evento.valor_anterior["is_active"], False)
        self.assertEqual(evento.valor_nuevo["is_active"], True)

    def test_bloquear_desbloquear_y_desactivar_quedan_en_bitacora(self):
        self.assertRedirects(self.accion(self.analista, "bloquear"), reverse("usuarios") + "?aviso=bloquear",
                             fetch_redirect_response=False)
        self.analista.refresh_from_db()
        self.assertTrue(self.analista.bloqueado)
        self.assertEqual(self.analista.estado, Usuario.ESTADO_BLOQUEADO)
        self.accion(self.analista, "desbloquear")
        self.analista.refresh_from_db()
        self.assertEqual(self.analista.estado, Usuario.ESTADO_ACTIVO)
        self.accion(self.analista, "desactivar")
        self.analista.refresh_from_db()
        self.assertEqual(self.analista.estado, Usuario.ESTADO_INACTIVO)
        for accion in (auditoria.BLOQUEO, auditoria.DESBLOQUEO, auditoria.DESACTIVACION):
            evento = self.eventos(accion).get()
            self.assertEqual(evento.usuario, self.admin)
            self.assertEqual(evento.valor_nuevo["usuario_id"], self.analista.pk)
        self.assertEqual(self.eventos(auditoria.DESACTIVACION).get().valor_anterior["is_active"], True)

    def test_acciones_solo_por_post_y_accion_desconocida_404(self):
        self.assertEqual(self.client.get(reverse("usuario_accion", args=[self.analista.pk, "bloquear"])).status_code, 405)
        self.assertEqual(self.accion(self.analista, "borrar").status_code, 404)

    def test_bloqueo_manual_corta_la_sesion_activa(self):
        cliente = self.client_class()
        iniciar_sesion(cliente, self.analista)
        self.assertEqual(cliente.get(reverse("inicio")).status_code, 200)
        self.accion(self.analista, "bloquear")
        self.assertRedirects(
            cliente.get(reverse("inicio")), f"{reverse('acceso')}?error=bloqueada", fetch_redirect_response=False,
        )
        self.assertEqual(Session.objects.filter(session_key=cliente.session.session_key).count(), 0)

    @mock.patch.object(supabase_auth, "enviar_recuperacion")
    def test_restablecer_clave_envia_correo_y_registra(self, recuperar):
        respuesta = self.accion(self.analista, "restablecer")
        self.assertRedirects(respuesta, reverse("usuarios") + "?aviso=restablecer", fetch_redirect_response=False)
        recuperar.assert_called_once_with(self.analista.email, "http://testserver/clave/")
        self.assertEqual(self.eventos(auditoria.RESTABLECER_CLAVE).get().valor_nuevo["usuario_id"], self.analista.pk)

    @mock.patch.object(supabase_auth, "enviar_recuperacion")
    def test_restablecer_sin_supabase_no_deja_evento(self, recuperar):
        recuperar.side_effect = supabase_auth.ErrorSupabaseAuth(supabase_auth.MENSAJE_SIN_CONFIGURAR)
        respuesta = self.accion(self.analista, "restablecer")
        self.assertRedirects(respuesta, reverse("usuarios") + "?error=supabase_config", fetch_redirect_response=False)
        self.assertFalse(self.eventos(auditoria.RESTABLECER_CLAVE).exists())
        self.assertContains(self.client.get(respuesta.url), "SUPABASE_SERVICE_KEY")


class BusquedaUsuariosTests(BaseAdmin):
    def setUp(self):
        super().setUp()
        self.rut = rut_valido(12345678)
        self.diego = crear_usuario("CORREDOR", nombre="Diego Rojas", rut=self.rut, bloqueado=True)
        self.celia = crear_usuario("AUDITOR", nombre="Celia Mora", rut=rut_valido(9876543), is_active=False)

    def nombres(self, **filtros):
        respuesta = self.client.get(reverse("usuarios"), filtros)
        self.assertEqual(respuesta.status_code, 200)
        return {usuario.nombre for usuario in respuesta.context["registros"]}

    def test_busca_por_rut_con_o_sin_puntos_y_por_nombre(self):
        self.assertEqual(self.nombres(buscar=con_puntos(self.rut)), {"Diego Rojas"})
        self.assertEqual(self.nombres(buscar=self.rut.replace("-", "")), {"Diego Rojas"})
        self.assertEqual(self.nombres(buscar="diego"), {"Diego Rojas"})

    def test_filtra_por_rol_y_estado(self):
        self.assertEqual(self.nombres(estado="bloqueado"), {"Diego Rojas"})
        self.assertEqual(self.nombres(estado="inactivo"), {"Celia Mora"})
        self.assertEqual(self.nombres(estado="activo"), {"Admin Principal"})
        self.assertEqual(self.nombres(rol="CORREDOR", estado="activo"), set())
        self.assertEqual(self.nombres(rol="AUDITOR"), {"Celia Mora"})
        self.assertContains(self.client.get(reverse("usuarios"), {"estado": "activo", "rol": "CORREDOR"}),
                            "No hay usuarios para estos filtros.")

    def test_listado_solo_lectura_por_get(self):
        self.assertEqual(self.client.post(reverse("usuarios")).status_code, 405)


class CorredorasTests(BaseAdmin):
    def test_registrar_corredora_normaliza_rut_y_audita(self):
        rut = rut_valido(76543210)
        respuesta = self.client.post(reverse("corredora_nueva"), {
            "rut": con_puntos(rut), "razon_social": " Corredora Sur ", "mercado": "Santiago",
        })
        self.assertRedirects(respuesta, reverse("corredoras") + "?aviso=creada", fetch_redirect_response=False)
        corredora = Corredora.objects.get(rut=rut)
        self.assertEqual(corredora.razon_social, "Corredora Sur")
        evento = self.eventos(auditoria.ALTA_CORREDORA).get()
        self.assertEqual(evento.valor_nuevo["corredora_id"], corredora.pk)

    def test_rut_duplicado_o_invalido(self):
        for rut, mensaje in (
            (con_puntos(self.otra.rut), "Ya existe una corredora con este RUT."),
            ("12.345.678-9", "RUT inválido."),
        ):
            with self.subTest(rut=rut):
                respuesta = self.client.post(reverse("corredora_nueva"), {
                    "rut": rut, "razon_social": "X", "mercado": "Lima",
                })
                self.assertContains(respuesta, mensaje)
        self.assertEqual(Corredora.objects.count(), 2)
        self.assertFalse(self.eventos(auditoria.ALTA_CORREDORA).exists())

    def test_editar_conserva_su_propio_rut_y_audita_antes_y_despues(self):
        respuesta = self.client.post(reverse("corredora_editar", args=[self.otra.pk]), {
            "rut": self.otra.rut, "razon_social": "Corredora Andes SpA", "mercado": "Lima",
        })
        self.assertRedirects(respuesta, reverse("corredoras") + "?aviso=editada", fetch_redirect_response=False)
        evento = self.eventos(auditoria.MODIFICAR_CORREDORA).get()
        self.assertEqual(evento.valor_anterior["razon_social"], "Corredora Andes")
        self.assertEqual(evento.valor_nuevo["razon_social"], "Corredora Andes SpA")

    def test_no_elimina_corredora_con_usuarios_y_si_una_libre(self):
        respuesta = self.client.post(reverse("corredora_eliminar", args=[self.corredora.pk]))
        self.assertContains(respuesta, "No se puede eliminar")
        self.assertTrue(Corredora.objects.filter(pk=self.corredora.pk).exists())
        self.assertFalse(self.eventos(auditoria.ELIMINAR_CORREDORA).exists())
        respuesta = self.client.post(reverse("corredora_eliminar", args=[self.otra.pk]))
        self.assertRedirects(respuesta, reverse("corredoras") + "?aviso=eliminada", fetch_redirect_response=False)
        self.assertFalse(Corredora.objects.filter(pk=self.otra.pk).exists())
        self.assertEqual(self.eventos(auditoria.ELIMINAR_CORREDORA).get().valor_anterior["rut"], self.otra.rut)

    def test_conteos_propias_priorizadas_y_enlace_a_calificaciones(self):
        base = {"corredora": self.otra, "ejercicio": 2025, "mercado": "Lima", "estado": "PENDIENTE",
                "rut_inversionista": "11111111-1"}
        CalificacionTributaria.objects.create(instrumento="A", secuencia=1, origen="CORREDOR", **base)
        CalificacionTributaria.objects.create(instrumento="A", secuencia=1, origen="BOLSA", **base)
        CalificacionTributaria.objects.create(instrumento="B", secuencia=2, origen="CORREDOR", **base)
        respuesta = self.client.get(reverse("corredoras"), {"buscar": con_puntos(self.otra.rut)})
        [fila] = respuesta.context["registros"]
        self.assertEqual((fila.propias, fila.priorizadas), (2, 1))
        self.assertContains(respuesta, f'href="{reverse("calificaciones")}?corredora={self.otra.pk}"')
        self.assertEqual(self.client.get(reverse("corredoras"), {"mercado": "Lima"}).context["registros"], [fila])


class PermisosAdminTests(TestCase):
    def test_solo_admin_entra_a_las_pantallas_de_administracion(self):
        otro = crear_usuario("ANALISTA")
        rutas = [
            ("get", reverse("usuario_nuevo")), ("get", reverse("usuario_editar", args=[otro.pk])),
            ("post", reverse("usuario_accion", args=[otro.pk, "bloquear"])), ("get", reverse("corredora_nueva")),
            ("get", reverse("corredora_editar", args=[otro.corredora_id])),
            ("post", reverse("corredora_eliminar", args=[otro.corredora_id])),
        ]
        for rol in ("ANALISTA", "CORREDOR", "AUDITOR"):
            iniciar_sesion(self.client, crear_usuario(rol))
            for metodo, ruta in rutas:
                with self.subTest(rol=rol, ruta=ruta):
                    self.assertEqual(getattr(self.client, metodo)(ruta).status_code, 403)
        otro.refresh_from_db()
        self.assertFalse(otro.bloqueado)
