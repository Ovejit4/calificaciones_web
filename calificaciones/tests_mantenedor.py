"""Pruebas del mantenedor de calificaciones (RF-10 a RF-12, RF-15 a RF-18)."""
from decimal import Decimal
from unittest import mock

from django.db import DatabaseError
from django.test import TestCase
from django.urls import reverse

from . import auditoria
from .forms import MENSAJE_OBLIGATORIOS
from .models import (
    BitacoraAuditoria, CalificacionTributaria, Corredora, FactorCalificacion, ReporteCalificacion,
    ReporteTributario,
)
from .sesion_pruebas import crear_usuario, iniciar_sesion


def datos_formulario(**cambios):
    datos = {
        "ejercicio": "2025", "mercado": "Santiago", "instrumento": "FALABELLA", "secuencia": "1",
        "origen": "CORREDOR", "estado": "PENDIENTE", "rut_inversionista": "12.345.678-5",
        "factor_8": "0.15", "factor_9": "0.08",
    }
    datos.update(cambios)
    return datos


class BaseMantenedor(TestCase):
    def setUp(self):
        self.admin = crear_usuario("ADMIN")
        self.corredora_a = self.admin.corredora
        self.corredora_b = Corredora.objects.create(
            rut="77000000-0", razon_social="Corredora B", mercado="Lima",
        )
        self.corredor_a = crear_usuario("CORREDOR")
        self.corredor_b = crear_usuario("CORREDOR", corredora=self.corredora_b)

    def crear(self, corredora, factores=None, **campos):
        datos = {
            "corredora": corredora, "ejercicio": 2025, "mercado": "Santiago", "instrumento": "FALABELLA",
            "secuencia": 1, "origen": "CORREDOR", "estado": "PENDIENTE", "rut_inversionista": "11111111-1",
        }
        datos.update(campos)
        calificacion = CalificacionTributaria(**datos)
        return calificacion.guardar_con_factores(factores or {8: Decimal("0.1")}, usuario=self.admin)


class IngresoManualTests(BaseMantenedor):
    """RF-17, PU-03 y PF-04."""

    def test_admin_ingresa_calificacion_con_factores_y_rut_normalizado(self):
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.post(
            reverse("calificacion_nueva"), datos_formulario(corredora=self.corredora_b.pk),
        )
        self.assertRedirects(respuesta, f"{reverse('calificaciones')}?aviso=creada")
        calificacion = CalificacionTributaria.objects.get()
        self.assertEqual(calificacion.corredora, self.corredora_b)
        self.assertEqual(calificacion.rut_inversionista, "12345678-5")
        self.assertEqual(
            dict(calificacion.factores.values_list("numero_factor", "valor")),
            {8: Decimal("0.15"), 9: Decimal("0.08")},
        )
        evento = BitacoraAuditoria.objects.get(accion=auditoria.CREAR)
        self.assertEqual(evento.usuario, self.admin)
        self.assertEqual(evento.origen, auditoria.ORIGEN_MANUAL)
        self.assertContains(self.client.get(respuesta.url), "Calificación ingresada.")

    def test_pu03_suma_de_factores_mayor_a_100_no_guarda(self):
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.post(reverse("calificacion_nueva"), datos_formulario(
            corredora=self.corredora_a.pk, factor_8="0.6", factor_9="0.6",
        ))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "La suma de los factores tributarios del 8 al 16 no puede exceder el 100% (1.00)")
        self.assertFalse(CalificacionTributaria.objects.exists())
        self.assertFalse(BitacoraAuditoria.objects.exists())

    def test_factor_fuera_de_rango_o_con_demasiados_decimales(self):
        iniciar_sesion(self.client, self.admin)
        for valor in ("1.5", "0.123456789"):
            with self.subTest(valor=valor):
                respuesta = self.client.post(
                    reverse("calificacion_nueva"), datos_formulario(corredora=self.corredora_a.pk, factor_10=valor),
                )
                self.assertEqual(respuesta.status_code, 200)
                self.assertTrue(respuesta.context["formulario"].has_error("factor_10"))
        self.assertFalse(CalificacionTributaria.objects.exists())

    def test_pf04_obligatorios_vacios_muestran_error_y_no_guardan(self):
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.post(reverse("calificacion_nueva"), {})
        self.assertEqual(respuesta.status_code, 200)
        formulario = respuesta.context["formulario"]
        for campo in (
            "ejercicio", "mercado", "instrumento", "secuencia", "origen", "estado",
            "rut_inversionista", "corredora",
        ):
            self.assertTrue(formulario.has_error(campo, "required"), campo)
        self.assertNotIn("factor_8", formulario.errors)
        # Texto del proyecto 1, como error general del formulario.
        self.assertIn(MENSAJE_OBLIGATORIOS, formulario.non_field_errors())
        self.assertContains(respuesta, MENSAJE_OBLIGATORIOS)
        self.assertFalse(CalificacionTributaria.objects.exists())

    def test_ejercicio_de_4_digitos_y_rut_invalido(self):
        iniciar_sesion(self.client, self.corredor_a)
        respuesta = self.client.post(reverse("calificacion_nueva"), datos_formulario(
            ejercicio="202", rut_inversionista="12345678-9",
        ))
        self.assertContains(respuesta, "El ejercicio debe tener 4 dígitos.")
        self.assertContains(respuesta, "RUT inválido")
        self.assertFalse(CalificacionTributaria.objects.exists())

    def test_clave_de_negocio_duplicada_muestra_error_claro(self):
        # Un Corredor repite la clave de SU versión privada: se rechaza.
        self.crear(self.corredora_a, propietario=self.corredor_a)
        iniciar_sesion(self.client, self.corredor_a)
        respuesta = self.client.post(reverse("calificacion_nueva"), datos_formulario())
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Ya existe una calificación con la misma corredora")
        self.assertEqual(CalificacionTributaria.objects.count(), 1)
        # El Administrador repite la clave de un registro compartido: también se rechaza.
        self.crear(self.corredora_a, origen="BOLSA")
        iniciar_sesion(self.client, self.admin)
        duplicada = self.client.post(
            reverse("calificacion_nueva"), datos_formulario(origen="BOLSA", corredora=self.corredora_a.pk),
        )
        self.assertContains(duplicada, "Ya existe una calificación con la misma corredora")

    def test_corredor_no_elige_corredora(self):
        # El Corredor elige entre instrumentos y mercados ya conocidos.
        self.crear(self.corredora_a, origen="BOLSA")
        iniciar_sesion(self.client, self.corredor_a)
        formulario = self.client.get(reverse("calificacion_nueva"))
        self.assertNotIn("corredora", formulario.context["formulario"].fields)
        self.assertContains(formulario, "Corredora de Prueba")
        # Aunque envíe otra corredora, se usa la del usuario.
        self.client.post(reverse("calificacion_nueva"), datos_formulario(corredora=self.corredora_b.pk, secuencia="9"))
        self.assertEqual(CalificacionTributaria.objects.get(secuencia=9).corredora, self.corredora_a)

    def test_fallo_de_bitacora_muestra_mensaje_y_no_guarda(self):
        iniciar_sesion(self.client, self.admin)
        with mock.patch.object(auditoria, "registrar_evento", side_effect=DatabaseError("caída")), \
                self.assertLogs("calificaciones.vistas_mantenedor", "ERROR"):
            respuesta = self.client.post(
                reverse("calificacion_nueva"), datos_formulario(corredora=self.corredora_a.pk),
            )
        self.assertContains(respuesta, auditoria.MENSAJE_ERROR_AUDITORIA)
        self.assertFalse(CalificacionTributaria.objects.exists())
        self.assertFalse(FactorCalificacion.objects.exists())


class EdicionYEliminacionTests(BaseMantenedor):
    """RF-18."""

    def test_editar_actualiza_datos_y_factores(self):
        calificacion = self.crear(self.corredora_a, {8: Decimal("0.4")})
        iniciar_sesion(self.client, self.admin)
        ruta = reverse("calificacion_editar", args=[calificacion.pk])
        formulario = self.client.get(ruta)
        self.assertEqual(formulario.context["formulario"]["factor_8"].value(), Decimal("0.40000000"))
        respuesta = self.client.post(ruta, datos_formulario(
            corredora=self.corredora_a.pk, rut_inversionista="11111111-1", estado="DECLARADO",
            factor_8="0.5", factor_9="",
        ))
        self.assertRedirects(respuesta, f"{reverse('calificaciones')}?aviso=editada")
        calificacion.refresh_from_db()
        self.assertEqual(calificacion.estado, "DECLARADO")
        self.assertEqual(calificacion.factores.get(numero_factor=8).valor, Decimal("0.5"))
        self.assertTrue(BitacoraAuditoria.objects.filter(
            accion=auditoria.MODIFICAR, calificacion_id=calificacion.pk,
        ).exists())

    def test_corredor_no_escribe_factores_pero_si_montos_y_datos(self):
        # Decisión del líder: solo Administrador y Analista escriben factores.
        calificacion = self.crear(self.corredora_a, {8: Decimal("0.4"), 9: Decimal("0.2")}, propietario=self.corredor_a)
        iniciar_sesion(self.client, self.corredor_a)
        ruta = reverse("calificacion_editar", args=[calificacion.pk])
        formulario = self.client.get(ruta).context["formulario"]
        self.assertTrue(all(formulario.fields[f"factor_{n}"].disabled for n in range(8, 38)))
        self.assertFalse(formulario.fields["monto_1"].disabled)
        self.assertEqual(formulario["factor_8"].value(), Decimal("0.40000000"))
        # Envía factores distintos (incluso inválidos o vacíos): se ignoran.
        respuesta = self.client.post(ruta, datos_formulario(
            rut_inversionista="11111111-1", estado="DECLARADO", factor_8="0.9", factor_9="", factor_10="5",
            monto_1="150,50",
        ))
        self.assertRedirects(respuesta, f"{reverse('calificaciones')}?aviso=editada")
        calificacion.refresh_from_db()
        self.assertEqual(calificacion.estado, "DECLARADO")
        self.assertEqual(
            dict(calificacion.factores.values_list("numero_factor", "valor")),
            {8: Decimal("0.4"), 9: Decimal("0.2")},
        )
        self.assertEqual(calificacion.montos.get(numero_monto=1).valor, Decimal("150.50"))

    def test_corredor_crea_sin_factores(self):
        self.crear(self.corredora_a, origen="BOLSA")
        iniciar_sesion(self.client, self.corredor_a)
        respuesta = self.client.post(reverse("calificacion_nueva"), datos_formulario(factor_8="0.5", secuencia="9"))
        self.assertEqual(respuesta.status_code, 302)
        self.assertFalse(CalificacionTributaria.objects.get(secuencia=9).factores.exists())

    def test_mercado_muestra_las_tres_plazas_a_todos_los_roles(self):
        """Mercado e Instrumento son desplegables dependientes con una sola fuente: el catálogo."""
        for rol in ("CORREDOR", "ANALISTA", "ADMIN"):
            with self.subTest(rol=rol):
                usuario = self.corredor_a if rol == "CORREDOR" else crear_usuario(rol)
                iniciar_sesion(self.client, usuario)
                pagina = self.client.get(reverse("calificacion_nueva"))
                formulario = pagina.context["formulario"]
                self.assertEqual([v for v, _ in formulario.fields["mercado"].choices][1:], ["Santiago", "Lima", "Colombia"])
                self.assertContains(pagina, "Chile — Bolsa de Santiago")
                self.assertContains(pagina, "Perú — Bolsa de Valores de Lima")
                self.assertContains(pagina, "Colombia — Bolsa de Valores de Colombia")
                # En una calificación nueva, Instrumento queda deshabilitado hasta elegir mercado.
                self.assertIn("disabled", formulario.fields["instrumento"].widget.attrs)
                self.assertContains(pagina, "data-catalogo-instrumento")
                self.assertContains(pagina, "FERREYC1")  # el catálogo viaja al JavaScript (json_script)

    def test_cada_mercado_guarda_un_par_valido_solo_con_el_codigo(self):
        iniciar_sesion(self.client, self.corredor_a)
        pares = [("Santiago", "FALABELLA"), ("Santiago", "EMBONOR-B"), ("Lima", "FERREYC1"),
                 ("Lima", "ALICORC1"), ("Lima", "INRETC1"), ("Colombia", "ECOPETROL")]
        for numero, (mercado, codigo) in enumerate(pares, start=50):
            ok = self.client.post(reverse("calificacion_nueva"), datos_formulario(
                mercado=mercado, instrumento=codigo, secuencia=str(numero)))
            self.assertEqual(ok.status_code, 302, (mercado, codigo))
            guardada = CalificacionTributaria.objects.get(secuencia=numero, propietario=self.corredor_a)
            self.assertEqual((guardada.mercado, guardada.instrumento), (mercado, codigo))

    def test_django_rechaza_pares_fuera_del_catalogo(self):
        for usuario in (self.corredor_a, self.admin):
            iniciar_sesion(self.client, usuario)
            extra = {"corredora": self.corredora_a.pk} if usuario.rol != "CORREDOR" else {}
            casos = [("Lima", "FALABELLA"), ("Santiago", "FERREYC1"), ("Colombia", "COPEC"),
                     ("Santiago", "QA-DEMO"), ("Santiago", "TEST-1"), ("Santiago", "PRUEBA"),
                     ("Santiago", "falabella")]
            for mercado, codigo in casos:
                with self.subTest(rol=usuario.rol, par=(mercado, codigo)):
                    r = self.client.post(reverse("calificacion_nueva"), datos_formulario(
                        mercado=mercado, instrumento=codigo, secuencia="5", **extra))
                    self.assertEqual(r.status_code, 200)
                    self.assertContains(r, "no está en el catálogo de")
                    self.assertFalse(CalificacionTributaria.objects.filter(instrumento=codigo).exists())
            r = self.client.post(reverse("calificacion_nueva"), datos_formulario(
                mercado="ACN", instrumento="FALABELLA", secuencia="5", **extra))
            self.assertContains(r, "Selecciona un mercado de la lista.")

    def test_registro_historico_conserva_su_par_pero_el_cambio_se_valida(self):
        historica = self.crear(self.corredora_a, instrumento="QA-NUAM-HIST", mercado="ACN", secuencia=3)
        iniciar_sesion(self.client, self.admin)
        ruta = reverse("calificacion_editar", args=[historica.pk])
        pagina = self.client.get(ruta)
        self.assertContains(pagina, "ACN (valor guardado)")
        self.assertContains(pagina, "QA-NUAM-HIST (valor guardado)")
        # Conservar el par guardado mientras se cambia otro campo.
        r = self.client.post(ruta, datos_formulario(
            mercado="ACN", instrumento="QA-NUAM-HIST", secuencia="3", estado="DECLARADO", corredora=self.corredora_a.pk))
        self.assertEqual(r.status_code, 302)
        historica.refresh_from_db()
        self.assertEqual((historica.mercado, historica.instrumento, historica.estado), ("ACN", "QA-NUAM-HIST", "DECLARADO"))
        # Si cambia el instrumento o el mercado, la combinación nueva se valida.
        for mercado, codigo in (("ACN", "OTRO"), ("Santiago", "QA-NUAM-HIST"), ("Lima", "COPEC")):
            r = self.client.post(ruta, datos_formulario(
                mercado=mercado, instrumento=codigo, secuencia="3", corredora=self.corredora_a.pk))
            self.assertEqual(r.status_code, 200, (mercado, codigo))
        r = self.client.post(ruta, datos_formulario(
            mercado="Lima", instrumento="ALICORC1", secuencia="3", corredora=self.corredora_a.pk))
        self.assertEqual(r.status_code, 302)
        historica.refresh_from_db()
        self.assertEqual((historica.mercado, historica.instrumento), ("Lima", "ALICORC1"))

    def test_edicion_precarga_mercado_e_instrumento_guardados(self):
        valida = self.crear(self.corredora_a, instrumento="ALICORC1", mercado="Lima", secuencia=8)
        iniciar_sesion(self.client, self.admin)
        formulario = self.client.get(reverse("calificacion_editar", args=[valida.pk])).context["formulario"]
        self.assertEqual((formulario["mercado"].value(), formulario["instrumento"].value()), ("Lima", "ALICORC1"))
        self.assertEqual([v for v, _ in formulario.fields["instrumento"].widget.choices][1:], ["FERREYC1", "ALICORC1", "INRETC1"])
        self.assertNotIn("disabled", formulario.fields["instrumento"].widget.attrs)

    def test_version_privada_conserva_el_par_heredado_de_la_base(self):
        base = self.crear(self.corredora_a, origen="BOLSA", instrumento="QA-NUAM-HIST", mercado="ACN", secuencia=4)
        iniciar_sesion(self.client, self.corredor_a)
        ruta = reverse("calificacion_version", args=[base.pk])
        self.assertContains(self.client.get(ruta), "QA-NUAM-HIST (valor guardado)")
        r = self.client.post(ruta, datos_formulario(mercado="ACN", instrumento="QA-NUAM-HIST", secuencia="4", estado="EN_REVISION"))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(CalificacionTributaria.objects.filter(
            instrumento="QA-NUAM-HIST", mercado="ACN", origen="CORREDOR", propietario=self.corredor_a).exists())

    def test_editar_sin_cambiar_clave_no_se_considera_duplicada(self):
        calificacion = self.crear(self.corredora_a)
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.post(
            reverse("calificacion_editar", args=[calificacion.pk]),
            datos_formulario(corredora=self.corredora_a.pk, rut_inversionista="11111111-1"),
        )
        self.assertEqual(respuesta.status_code, 302)

    def test_eliminar_pide_confirmacion_y_luego_elimina(self):
        calificacion = self.crear(self.corredora_a)
        iniciar_sesion(self.client, self.admin)
        ruta = reverse("calificacion_eliminar", args=[calificacion.pk])
        confirmacion = self.client.get(ruta)
        self.assertContains(confirmacion, "¿Confirmas que deseas eliminar esta calificación?")
        self.assertTrue(CalificacionTributaria.objects.filter(pk=calificacion.pk).exists())
        respuesta = self.client.post(ruta)
        self.assertRedirects(respuesta, f"{reverse('calificaciones')}?aviso=eliminada")
        self.assertFalse(CalificacionTributaria.objects.filter(pk=calificacion.pk).exists())
        self.assertTrue(BitacoraAuditoria.objects.filter(
            accion=auditoria.ELIMINAR, calificacion_id=calificacion.pk,
        ).exists())

    def test_no_elimina_calificacion_incluida_en_reporte(self):
        calificacion = self.crear(self.corredora_a)
        reporte = ReporteTributario.objects.create(
            tipo="DJ1949", periodo=2025, formato="CSV", corredora=self.corredora_a, generado_por=self.admin,
        )
        ReporteCalificacion.objects.create(reporte=reporte, calificacion=calificacion)
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.post(reverse("calificacion_eliminar", args=[calificacion.pk]))
        self.assertContains(respuesta, "No se puede eliminar: la calificación está incluida en un reporte")
        self.assertTrue(CalificacionTributaria.objects.filter(pk=calificacion.pk).exists())

    def test_id_inexistente_da_404(self):
        iniciar_sesion(self.client, self.admin)
        self.assertEqual(self.client.get(reverse("calificacion_editar", args=[999])).status_code, 404)


class AmbitoPorCorredoraTests(BaseMantenedor):
    """PF-03 y RF-11: el Corredor solo opera sobre su corredora."""

    def test_corredor_solo_ve_su_corredora_y_sus_opciones(self):
        self.crear(self.corredora_a, instrumento="PROPIO")
        self.crear(self.corredora_b, instrumento="AJENO", mercado="Lima")
        iniciar_sesion(self.client, self.corredor_a)
        respuesta = self.client.get(reverse("calificaciones"))
        self.assertContains(respuesta, "PROPIO")
        self.assertNotContains(respuesta, "AJENO")
        self.assertNotContains(respuesta, "Corredora B")
        self.assertNotIn(("Lima", "Lima"), respuesta.context["formulario"].fields["mercado"].choices)
        # Pedir explícitamente la corredora ajena es un filtro inválido.
        filtrada = self.client.get(reverse("calificaciones"), {"corredora": str(self.corredora_b.pk)})
        self.assertNotContains(filtrada, "AJENO")
        self.assertEqual(self.client.get("/").context["total"], 1)

    def test_admin_analista_y_auditor_ven_todas(self):
        self.crear(self.corredora_a, instrumento="PROPIO")
        self.crear(self.corredora_b, instrumento="AJENO")
        for rol in ("ADMIN", "ANALISTA", "AUDITOR"):
            iniciar_sesion(self.client, crear_usuario(rol))
            with self.subTest(rol=rol):
                respuesta = self.client.get(reverse("calificaciones"))
                self.assertContains(respuesta, "PROPIO")
                self.assertContains(respuesta, "AJENO")

    def test_corredor_no_edita_ni_elimina_registros_de_otra_corredora(self):
        ajena = self.crear(self.corredora_b)
        iniciar_sesion(self.client, self.corredor_a)
        for nombre in ("calificacion_editar", "calificacion_eliminar"):
            ruta = reverse(nombre, args=[ajena.pk])
            with self.subTest(ruta=nombre), self.assertLogs("calificaciones.permisos", "WARNING"):
                self.assertEqual(self.client.get(ruta).status_code, 403)
                self.assertEqual(self.client.post(ruta, datos_formulario(estado="DECLARADO")).status_code, 403)
        ajena.refresh_from_db()
        self.assertEqual(ajena.estado, "PENDIENTE")
        eventos = BitacoraAuditoria.objects.filter(accion=auditoria.ACCESO_DENEGADO, usuario=self.corredor_a)
        self.assertEqual(eventos.count(), 4)
        self.assertEqual(
            {evento.valor_nuevo["pagina"] for evento in eventos},
            {"calificacion_editar", "calificacion_eliminar"},
        )
        self.assertTrue(all(evento.origen == auditoria.ORIGEN_SEGURIDAD for evento in eventos))


class AuditorSoloLecturaTests(BaseMantenedor):
    def test_auditor_no_tiene_rutas_ni_botones_de_escritura(self):
        calificacion = self.crear(self.corredora_a)
        auditor = iniciar_sesion(self.client, crear_usuario("AUDITOR"))
        grilla = self.client.get(reverse("calificaciones"))
        self.assertContains(grilla, "FALABELLA")
        self.assertNotContains(grilla, reverse("calificacion_nueva"))
        self.assertNotContains(grilla, reverse("calificacion_editar", args=[calificacion.pk]))
        self.assertNotContains(grilla, reverse("calificacion_eliminar", args=[calificacion.pk]))
        rutas = (
            reverse("calificacion_nueva"),
            reverse("calificacion_editar", args=[calificacion.pk]),
            reverse("calificacion_eliminar", args=[calificacion.pk]),
        )
        with self.assertLogs("calificaciones.permisos", "WARNING"):
            for ruta in rutas:
                self.assertEqual(self.client.get(ruta).status_code, 403)
                self.assertEqual(self.client.post(ruta, datos_formulario()).status_code, 403)
        self.assertTrue(CalificacionTributaria.objects.filter(pk=calificacion.pk).exists())
        self.assertEqual(
            BitacoraAuditoria.objects.filter(accion=auditoria.ACCESO_DENEGADO, usuario=auditor).count(), 6,
        )

    def test_roles_con_escritura_ven_botones(self):
        calificacion = self.crear(self.corredora_a)
        propia = self.crear(self.corredora_a, propietario=self.corredor_a, secuencia=2)
        for usuario in (self.admin, crear_usuario("ANALISTA"), self.corredor_a):
            iniciar_sesion(self.client, usuario)
            with self.subTest(rol=usuario.rol):
                grilla = self.client.get(reverse("calificaciones"))
                self.assertContains(grilla, reverse("calificacion_nueva"))
                if usuario.rol == "CORREDOR":
                    # Lo compartido se personaliza; lo propio se edita.
                    self.assertContains(grilla, reverse("calificacion_version", args=[calificacion.pk]))
                    self.assertContains(grilla, reverse("calificacion_editar", args=[propia.pk]))
                else:
                    self.assertContains(grilla, reverse("calificacion_editar", args=[calificacion.pk]))
                self.assertEqual(self.client.get(reverse("calificacion_nueva")).status_code, 200)


class PrioridadCorredorTests(BaseMantenedor):
    """RF-12: la versión CORREDOR reemplaza a la BOLSA con la misma clave."""

    def test_muestra_solo_la_version_corredor(self):
        self.crear(self.corredora_a, origen="BOLSA", factores={8: Decimal("0.3")})
        self.crear(self.corredora_a, origen="CORREDOR", factores={8: Decimal("0.2")})
        self.crear(self.corredora_a, origen="BOLSA", secuencia=2, factores={8: Decimal("0.7")})
        # Una versión CORREDOR de otra corredora no oculta la BOLSA de esta.
        self.crear(self.corredora_b, origen="CORREDOR", secuencia=2)
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.get(reverse("calificaciones"))
        a, b = self.corredora_a.pk, self.corredora_b.pk
        self.assertEqual(
            sorted((r.corredora_id, r.secuencia, r.origen) for r in respuesta.context["registros"]),
            sorted([(a, 1, "CORREDOR"), (a, 2, "BOLSA"), (b, 2, "CORREDOR")]),
        )
        # factor_cl: coma decimal y entre 4 y 8 decimales.
        self.assertContains(respuesta, "0,2000")
        self.assertNotContains(respuesta, "0,3000")
        self.assertEqual(self.client.get("/").context["total"], 3)
        # El filtro por origen BOLSA tampoco muestra la versión reemplazada.
        bolsa = self.client.get(reverse("calificaciones"), {"origen": "BOLSA"})
        self.assertEqual([r.secuencia for r in bolsa.context["registros"]], [2])

    def test_grilla_muestra_fuente(self):
        self.crear(self.corredora_a)
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.get(reverse("calificaciones"))
        self.assertEqual(respuesta.context["registros"][0].fuente, "Ingreso manual")


class AccesoDenegadoEnBitacoraTests(TestCase):
    """RF-10: los 403 quedan en la bitácora; si la bitácora falla, igual se responde 403."""

    def test_403_por_rol_queda_en_bitacora(self):
        corredor = iniciar_sesion(self.client, crear_usuario("CORREDOR"))
        with self.assertLogs("calificaciones.permisos", "WARNING"):
            self.assertEqual(self.client.get(reverse("usuarios")).status_code, 403)
        evento = BitacoraAuditoria.objects.get(accion=auditoria.ACCESO_DENEGADO)
        self.assertEqual(evento.usuario, corredor)
        self.assertEqual(evento.origen, auditoria.ORIGEN_SEGURIDAD)
        self.assertEqual(evento.valor_nuevo, {"pagina": "usuarios"})

    def test_fallo_de_bitacora_no_impide_el_403(self):
        iniciar_sesion(self.client, crear_usuario("AUDITOR"))
        with mock.patch.object(auditoria, "registrar_evento", side_effect=DatabaseError("caída")), \
                self.assertLogs("calificaciones.permisos", "WARNING") as registro:
            respuesta = self.client.get(reverse("carga"))
        self.assertEqual(respuesta.status_code, 403)
        self.assertTrue(any("No se pudo registrar en la bitácora" in linea for linea in registro.output))
        self.assertFalse(BitacoraAuditoria.objects.exists())


class DeclaracionesPorRolTests(TestCase):
    def test_revisar_reporte_solo_para_roles_con_reportes(self):
        # Las declaraciones salen de calificaciones reales: se crea una de la
        # corredora común a todos los usuarios de prueba.
        admin = crear_usuario("ADMIN")
        CalificacionTributaria(
            corredora=admin.corredora, ejercicio=2025, mercado="Santiago", instrumento="INST-1",
            secuencia=1, origen="CORREDOR", estado="EN_REVISION", rut_inversionista="11111111-1",
        ).guardar_con_factores({8: Decimal("0.1")}, usuario=admin)
        for rol, visible in (("CORREDOR", False), ("ANALISTA", True), ("AUDITOR", True)):
            iniciar_sesion(self.client, crear_usuario(rol))
            with self.subTest(rol=rol):
                respuesta = self.client.get(reverse("declaraciones"))
                self.assertEqual("Revisar reporte" in respuesta.content.decode(), visible)


class FactoresVaciosYComaDecimalTests(BaseMantenedor):
    """Borrar un factor al editar y aceptar coma decimal."""

    def test_vaciar_un_factor_al_editar_lo_elimina_y_queda_en_bitacora(self):
        calificacion = self.crear(self.corredora_a, {8: Decimal("0.4"), 9: Decimal("0.2")})
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.post(
            reverse("calificacion_editar", args=[calificacion.pk]),
            datos_formulario(corredora=self.corredora_a.pk, rut_inversionista="11111111-1", factor_8="0.4", factor_9=""),
        )
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(
            dict(calificacion.factores.values_list("numero_factor", "valor")), {8: Decimal("0.4")},
        )
        evento = BitacoraAuditoria.objects.get(accion=auditoria.MODIFICAR)
        self.assertIn("9", evento.valor_anterior["factores"])
        self.assertNotIn("9", evento.valor_nuevo["factores"])

    def test_coma_decimal_se_acepta(self):
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.post(reverse("calificacion_nueva"), datos_formulario(
            corredora=self.corredora_a.pk, factor_8="0,15", factor_9=" 0,08 ",
        ))
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(
            dict(CalificacionTributaria.objects.get().factores.values_list("numero_factor", "valor")),
            {8: Decimal("0.15"), 9: Decimal("0.08")},
        )

    def test_coma_decimal_sigue_validando_rango_y_suma(self):
        iniciar_sesion(self.client, self.admin)
        for cambios in ({"factor_8": "1,5"}, {"factor_8": "0,6", "factor_9": "0,6"}, {"factor_8": "0,1,2"}):
            respuesta = self.client.post(reverse("calificacion_nueva"), datos_formulario(
                corredora=self.corredora_a.pk, **cambios,
            ))
            self.assertEqual(respuesta.status_code, 200, cambios)
        self.assertFalse(CalificacionTributaria.objects.exists())


class GuardadoParcialTests(BaseMantenedor):
    """guardar_con_factores valida la suma sobre el conjunto final."""

    def test_actualizacion_parcial_no_puede_superar_la_suma(self):
        from django.core.exceptions import ValidationError
        calificacion = self.crear(self.corredora_a, {8: Decimal("0.6")})
        with self.assertRaisesMessage(ValidationError, "La suma de los factores tributarios del 8 al 16 no puede exceder el 100% (1.00)"):
            calificacion.guardar_con_factores({9: Decimal("0.5")}, usuario=self.admin)
        self.assertEqual(
            dict(calificacion.factores.values_list("numero_factor", "valor")), {8: Decimal("0.6")},
        )

    def test_none_elimina_monto(self):
        calificacion = self.crear(self.corredora_a)
        calificacion.guardar_con_factores({}, {1: Decimal("100"), 2: Decimal("5")}, usuario=self.admin)
        calificacion.guardar_con_factores({}, {2: None}, usuario=self.admin)
        self.assertEqual(list(calificacion.montos.values_list("numero_monto", flat=True)), [1])
