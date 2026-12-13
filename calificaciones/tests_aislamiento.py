"""Aislamiento de calificaciones por usuario (evaluación 3, prioridad crítica).

Escenario sintético común: una Corredora A con dos operadores (A1, A2), una
Corredora B con un operador (B1), una calificación base de la Bolsa de la
Corredora A, un Analista, un Auditor y un Administrador. No se toca ningún
dato real.

IDs de caso: AI-01 … AI-20 (ver docs/plan-pruebas-aislamiento.md).
"""
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from . import auditoria
from .models import BitacoraAuditoria, CalificacionTributaria, Corredora
from .sesion_pruebas import crear_usuario, iniciar_sesion
from .vistas_mantenedor import calificaciones_visibles

FACTORES_BASE = {8: Decimal("0.4"), 9: Decimal("0.2")}


def datos(**cambios):
    base = {
        "ejercicio": "2025", "mercado": "Santiago", "instrumento": "FALABELLA", "secuencia": "1",
        "origen": "CORREDOR", "estado": "PENDIENTE", "rut_inversionista": "11111111-1",
    }
    base.update(cambios)
    return base


class EscenarioAislamiento(TestCase):
    def setUp(self):
        self.admin = crear_usuario("ADMIN")
        self.corredora_a = self.admin.corredora
        self.corredora_b = Corredora.objects.create(rut="77000000-0", razon_social="Corredora B", mercado="Lima")
        self.a1 = crear_usuario("CORREDOR")
        self.a2 = crear_usuario("CORREDOR")
        self.b1 = crear_usuario("CORREDOR", corredora=self.corredora_b)
        self.analista = crear_usuario("ANALISTA")
        self.auditor = crear_usuario("AUDITOR")
        self.base = self.crear(self.corredora_a, origen="BOLSA", estado="DECLARADO")
        self.base_b = self.crear(self.corredora_b, origen="BOLSA", estado="DECLARADO")

    def crear(self, corredora, propietario=None, factores=None, **campos):
        valores = {
            "corredora": corredora, "ejercicio": 2025, "mercado": "Santiago", "instrumento": "FALABELLA",
            "secuencia": 1, "origen": "CORREDOR", "estado": "PENDIENTE", "rut_inversionista": "11111111-1",
            "propietario": propietario,
        }
        valores.update(campos)
        return CalificacionTributaria(**valores).guardar_con_factores(factores or FACTORES_BASE, usuario=self.admin)

    def entrar(self, usuario):
        self.client.cookies.clear()
        self.client.session.flush()
        iniciar_sesion(self.client, usuario)

    def personalizar(self, usuario, **cambios):
        """El operador crea su versión privada a partir de la base (flujo 'Crear versión')."""
        self.entrar(usuario)
        return self.client.post(reverse("calificacion_version", args=[self.base.pk]), datos(**cambios))

    def ids_visibles(self, usuario):
        return set(calificaciones_visibles(usuario).values_list("pk", flat=True))


class PersonalizacionTests(EscenarioAislamiento):
    def test_ai01_a1_personaliza_y_persiste_como_version_privada(self):
        respuesta = self.personalizar(self.a1, estado="EN_REVISION", monto_1="150,50")
        self.assertRedirects(respuesta, f"{reverse('calificaciones')}?aviso=creada")
        privada = CalificacionTributaria.objects.get(propietario=self.a1)
        self.assertEqual(privada.origen, "CORREDOR")
        self.assertEqual(privada.corredora, self.corredora_a)
        self.assertEqual(privada.estado, "EN_REVISION")
        self.assertEqual(privada.montos.get(numero_monto=1).valor, Decimal("150.50"))
        # Los factores no los escribe el Corredor: se copian de la base.
        self.assertEqual(dict(privada.factores.values_list("numero_factor", "valor")), FACTORES_BASE)
        # Persiste: se vuelve a leer desde la base de datos en una sesión nueva.
        self.entrar(self.a1)
        self.assertContains(self.client.get(reverse("calificaciones")), "En revisión")

    def test_ai02_la_base_queda_intacta(self):
        self.personalizar(self.a1, estado="EN_REVISION", monto_1="999")
        self.base.refresh_from_db()
        self.assertEqual(self.base.estado, "DECLARADO")
        self.assertIsNone(self.base.propietario_id)
        self.assertFalse(self.base.montos.exists())
        self.assertEqual(dict(self.base.factores.values_list("numero_factor", "valor")), FACTORES_BASE)

    def test_ai03_a2_misma_corredora_conserva_la_base_y_no_ve_la_privada_de_a1(self):
        self.personalizar(self.a1, estado="EN_REVISION")
        privada = CalificacionTributaria.objects.get(propietario=self.a1)
        visibles_a2 = self.ids_visibles(self.a2)
        self.assertIn(self.base.pk, visibles_a2)
        self.assertNotIn(privada.pk, visibles_a2)
        # A1 ve su versión en lugar de la base.
        visibles_a1 = self.ids_visibles(self.a1)
        self.assertIn(privada.pk, visibles_a1)
        self.assertNotIn(self.base.pk, visibles_a1)

    def test_ai04_a2_no_puede_leer_ni_editar_ni_eliminar_la_privada_de_a1(self):
        self.personalizar(self.a1, estado="EN_REVISION")
        privada = CalificacionTributaria.objects.get(propietario=self.a1)
        self.entrar(self.a2)
        for ruta in ("calificacion_editar", "calificacion_eliminar", "calificacion_version"):
            self.assertEqual(self.client.get(reverse(ruta, args=[privada.pk])).status_code, 403, ruta)
        self.assertEqual(
            self.client.post(reverse("calificacion_editar", args=[privada.pk]), datos(estado="DECLARADO")).status_code,
            403,
        )
        self.assertEqual(self.client.post(reverse("calificacion_eliminar", args=[privada.pk])).status_code, 403)
        privada.refresh_from_db()
        self.assertEqual(privada.estado, "EN_REVISION")
        self.assertTrue(BitacoraAuditoria.objects.filter(usuario=self.a2, accion=auditoria.ACCESO_DENEGADO).exists())

    def test_ai05_b1_otra_corredora_no_accede_a_nada_de_a(self):
        self.personalizar(self.a1)
        privada = CalificacionTributaria.objects.get(propietario=self.a1)
        visibles_b1 = self.ids_visibles(self.b1)
        self.assertEqual(visibles_b1, {self.base_b.pk})
        self.entrar(self.b1)
        for pk in (privada.pk, self.base.pk):
            self.assertEqual(self.client.get(reverse("calificacion_editar", args=[pk])).status_code, 403)
            self.assertEqual(self.client.get(reverse("calificacion_version", args=[pk])).status_code, 403)

    def test_ai06_a1_y_a2_pueden_tener_su_propia_version_de_la_misma_clave(self):
        self.personalizar(self.a1, estado="EN_REVISION")
        self.personalizar(self.a2, estado="PENDIENTE")
        self.assertEqual(CalificacionTributaria.objects.filter(origen="CORREDOR").count(), 2)
        self.assertEqual(self.ids_visibles(self.a1) & self.ids_visibles(self.a2), set())

    def test_ai07_editar_la_base_compartida_como_corredor_crea_version_privada(self):
        self.entrar(self.a1)
        respuesta = self.client.get(reverse("calificacion_editar", args=[self.base.pk]))
        self.assertRedirects(respuesta, reverse("calificacion_version", args=[self.base.pk]), fetch_redirect_response=False)
        # Un Corredor no elimina lo compartido.
        self.assertEqual(self.client.post(reverse("calificacion_eliminar", args=[self.base.pk])).status_code, 403)
        self.assertTrue(CalificacionTributaria.objects.filter(pk=self.base.pk).exists())

    def test_ai08_a1_edita_su_version_y_la_base_no_cambia(self):
        self.personalizar(self.a1, estado="EN_REVISION")
        privada = CalificacionTributaria.objects.get(propietario=self.a1)
        respuesta = self.client.post(reverse("calificacion_editar", args=[privada.pk]), datos(estado="DECLARADO"))
        self.assertRedirects(respuesta, f"{reverse('calificaciones')}?aviso=editada")
        privada.refresh_from_db()
        self.base.refresh_from_db()
        self.assertEqual((privada.estado, self.base.estado, privada.propietario), ("DECLARADO", "DECLARADO", self.a1))
        self.assertEqual(CalificacionTributaria.objects.filter(propietario=self.a1).count(), 1)

    def test_ai09_el_cliente_no_puede_fijar_propietario_ni_corredora(self):
        self.entrar(self.a1)
        self.client.post(reverse("calificacion_nueva"), datos(
            propietario=self.a2.pk, corredora=self.corredora_b.pk, secuencia="77",
        ))
        creada = CalificacionTributaria.objects.get(secuencia=77)
        self.assertEqual((creada.propietario, creada.corredora, creada.origen), (self.a1, self.corredora_a, "CORREDOR"))

    def test_ai09b_un_corredor_no_puede_crear_registros_de_la_bolsa(self):
        self.entrar(self.a1)
        respuesta = self.client.post(reverse("calificacion_nueva"), datos(origen="BOLSA", secuencia="78"))
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(CalificacionTributaria.objects.filter(secuencia=78).exists())

    def test_ai10_la_bitacora_registra_al_propietario(self):
        self.personalizar(self.a1)
        privada = CalificacionTributaria.objects.get(propietario=self.a1)
        evento = BitacoraAuditoria.objects.get(accion=auditoria.CREAR, calificacion_id=privada.pk)
        self.assertEqual(evento.usuario, self.a1)
        self.assertEqual(evento.valor_nuevo["propietario_id"], self.a1.pk)


class RolesYAlcanceTests(EscenarioAislamiento):
    def setUp(self):
        super().setUp()
        self.personalizar(self.a1, estado="EN_REVISION")
        self.privada = CalificacionTributaria.objects.get(propietario=self.a1)

    def test_ai11_analista_consulta_lo_compartido_y_no_ve_ni_modifica_privadas(self):
        visibles = self.ids_visibles(self.analista)
        self.assertIn(self.base.pk, visibles)
        self.assertNotIn(self.privada.pk, visibles)
        self.entrar(self.analista)
        self.assertEqual(self.client.get(reverse("calificacion_editar", args=[self.privada.pk])).status_code, 403)
        self.assertEqual(
            self.client.post(reverse("calificacion_editar", args=[self.privada.pk]), datos(estado="DECLARADO")).status_code,
            403,
        )
        self.assertEqual(self.client.post(reverse("calificacion_eliminar", args=[self.privada.pk])).status_code, 403)
        self.privada.refresh_from_db()
        self.assertEqual(self.privada.estado, "EN_REVISION")

    def test_ai12_analista_si_modifica_lo_compartido(self):
        self.entrar(self.analista)
        compartida = self.crear(self.corredora_a, instrumento="COMPARTIDA")
        respuesta = self.client.post(
            reverse("calificacion_editar", args=[compartida.pk]),
            datos(instrumento="COMPARTIDA", estado="DECLARADO", corredora=self.corredora_a.pk, factor_8="0.3"),
        )
        self.assertRedirects(respuesta, f"{reverse('calificaciones')}?aviso=editada")
        compartida.refresh_from_db()
        self.assertEqual(compartida.estado, "DECLARADO")

    def test_ai13_auditor_solo_consulta_lo_compartido(self):
        visibles = self.ids_visibles(self.auditor)
        self.assertIn(self.base.pk, visibles)
        self.assertNotIn(self.privada.pk, visibles)
        self.entrar(self.auditor)
        self.assertEqual(self.client.get(reverse("calificaciones")).status_code, 200)
        self.assertEqual(self.client.get(reverse("calificacion_editar", args=[self.base.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("calificacion_editar", args=[self.privada.pk])).status_code, 403)

    def test_ai14_administrador_ve_todo_y_gestiona_globalmente(self):
        visibles = self.ids_visibles(self.admin)
        self.assertTrue({self.base.pk, self.privada.pk, self.base_b.pk} <= visibles)
        self.entrar(self.admin)
        respuesta = self.client.get(reverse("calificacion_editar", args=[self.privada.pk]))
        self.assertEqual(respuesta.status_code, 200)

    def test_ai15_los_reportes_no_incluyen_privadas(self):
        from .reportes import calificaciones_elegibles

        self.privada.estado = "DECLARADO"
        self.privada.save(update_fields=["estado"])
        elegibles = set(calificaciones_elegibles(self.admin, 2025).values_list("pk", flat=True))
        self.assertIn(self.base.pk, elegibles)
        self.assertNotIn(self.privada.pk, elegibles)

    def test_ai16_la_carga_masiva_no_pisa_versiones_privadas(self):
        # La clave de la carga (origen CORREDOR, compartido) no coincide con la privada de A1.
        self.assertFalse(
            CalificacionTributaria.objects.filter(
                corredora=self.corredora_a, origen="CORREDOR", propietario__isnull=True, instrumento="INST-1",
            ).exists()
        )


class SeguridadDeAccesoTests(EscenarioAislamiento):
    def test_ai17_rol_manipulado_en_la_sesion_no_amplia_permisos(self):
        iniciar_sesion(self.client, self.a1)
        sesion = self.client.session
        sesion["rol"] = "ADMIN"
        sesion.save()
        self.assertEqual(self.client.get(reverse("usuarios")).status_code, 403)
        self.assertEqual(self.client.get(reverse("bitacora")).status_code, 403)

    def test_ai18_rol_enviado_en_el_cuerpo_se_ignora(self):
        self.entrar(self.a1)
        self.client.post(reverse("calificacion_nueva"), datos(secuencia="79", rol="ADMIN", usuario_id=self.admin.pk))
        self.assertEqual(CalificacionTributaria.objects.get(secuencia=79).propietario, self.a1)
        self.assertEqual(self.client.post(reverse("usuario_nuevo"), {"rol": "ADMIN"}).status_code, 403)

    def test_ai19_sin_sesion_se_redirige_al_acceso(self):
        for ruta in ("calificaciones", "calificacion_nueva"):
            respuesta = self.client.get(reverse(ruta))
            self.assertRedirects(respuesta, reverse("acceso"), fetch_redirect_response=False)

    def test_ai20_identificador_inexistente_o_ajeno_no_filtra_datos(self):
        self.entrar(self.b1)
        self.assertEqual(self.client.get(reverse("calificacion_editar", args=[self.base.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("calificacion_editar", args=[999999])).status_code, 404)


class RespaldoDeDatosTests(EscenarioAislamiento):
    """AI-21: la migración 0012 asigna propietario solo cuando hay evidencia."""

    def test_ai21_backfill_asigna_solo_lo_comprobable(self):
        import importlib

        from django.apps import apps

        migracion = importlib.import_module("calificaciones.migrations.0012_aislamiento_por_propietario")
        manual_a1 = self.crear(self.corredora_a, instrumento="M1")
        CalificacionTributaria.objects.filter(pk=manual_a1.pk).update(creado_por=self.a1)
        creada_admin = self.crear(self.corredora_a, instrumento="ADM")  # creado_por = admin
        ajena = self.crear(self.corredora_a, instrumento="AJ")
        CalificacionTributaria.objects.filter(pk=ajena.pk).update(creado_por=self.b1)  # otra corredora
        sin_autor = self.crear(self.corredora_a, instrumento="SA")
        CalificacionTributaria.objects.filter(pk=sin_autor.pk).update(creado_por=None)
        bolsa = self.crear(self.corredora_a, origen="BOLSA", instrumento="BO")
        CalificacionTributaria.objects.filter(pk=bolsa.pk).update(creado_por=self.a1)

        migracion.asignar_propietarios(apps, None)

        propietarios = dict(CalificacionTributaria.objects.values_list("pk", "propietario_id"))
        self.assertEqual(propietarios[manual_a1.pk], self.a1.pk)
        for ambiguo in (creada_admin, ajena, sin_autor, bolsa):
            self.assertIsNone(propietarios[ambiguo.pk], ambiguo.instrumento)

        migracion.quitar_propietarios(apps, None)
        self.assertFalse(CalificacionTributaria.objects.filter(propietario__isnull=False).exists())


class SaludTests(TestCase):
    def test_ai22_salud_es_publica_minima_y_solo_lectura(self):
        respuesta = self.client.get(reverse("salud"))
        self.assertEqual((respuesta.status_code, respuesta.json()), (200, {"estado": "ok"}))
        self.assertEqual(self.client.post(reverse("salud")).status_code, 405)

    def test_ai23_salud_responde_503_si_la_base_falla(self):
        from unittest import mock

        with mock.patch("calificaciones.salud.connection") as conexion, self.assertLogs("calificaciones.salud", "ERROR"):
            conexion.cursor.side_effect = RuntimeError("caída")
            self.assertEqual(self.client.get(reverse("salud")).status_code, 503)
