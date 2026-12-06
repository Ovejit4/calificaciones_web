"""Pruebas de respaldos (RF-54 a RF-57). El almacenamiento está simulado."""
import base64
import gzip
import hashlib
import importlib.util
import json
import os
import sys
from datetime import datetime
from decimal import Decimal
from io import StringIO
from unittest import mock, skipUnless
from zoneinfo import ZoneInfo

from django.core import mail
from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import reverse

from cargas.almacenamiento import ErrorAlmacenamiento

from . import auditoria, respaldos
from .models import (
    Alerta, BitacoraAuditoria, CalificacionTributaria, Corredora, FactorCalificacion,
    MontoCalificacion, ReporteCalificacion, ReporteTributario, Respaldo, Usuario,
)
from .sesion_pruebas import crear_usuario, iniciar_sesion

# Clave de prueba (32 bytes en base64 urlsafe); nunca se usa fuera de las pruebas.
CLAVE_PRUEBA = base64.urlsafe_b64encode(bytes(range(32))).decode()
OTRA_CLAVE = base64.urlsafe_b64encode(bytes(range(1, 33))).decode()
HAY_CRYPTOGRAPHY = importlib.util.find_spec("cryptography") is not None
REQUIERE_CRYPTOGRAPHY = skipUnless(HAY_CRYPTOGRAPHY, "falta el paquete cryptography (requirements.txt)")
SANTIAGO = ZoneInfo("America/Santiago")


def a_las(texto):
    """datetime aware en hora de America/Santiago, p. ej. a_las("2026-12-05 00:30")."""
    return datetime.fromisoformat(texto).replace(tzinfo=SANTIAGO)


class AlmacenamientoFalso:
    """Reemplaza guardar_archivo y leer_archivo con un diccionario en memoria."""

    def __init__(self):
        self.archivos = {}
        self.llamadas = []

    def guardar(self, contenido, ruta, bucket=None, tipo_contenido="text/csv"):
        self.llamadas.append({"ruta": ruta, "bucket": bucket, "tipo_contenido": tipo_contenido})
        referencia = f"{bucket}/{ruta}"
        self.archivos[referencia] = contenido
        return referencia

    def leer(self, ruta_storage):
        if ruta_storage not in self.archivos:
            raise ErrorAlmacenamiento("no existe")
        return self.archivos[ruta_storage]


class BaseRespaldos(TestCase):
    def setUp(self):
        self.almacenamiento = AlmacenamientoFalso()
        for nombre, reemplazo in (("guardar_archivo", self.almacenamiento.guardar), ("leer_archivo", self.almacenamiento.leer)):
            parche = mock.patch(f"cargas.almacenamiento.{nombre}", side_effect=reemplazo)
            setattr(self, nombre, parche.start())
            self.addCleanup(parche.stop)
        entorno = mock.patch.dict(
            os.environ, {"SOPORTE_EMAIL": "", "CRON_SECRET": "secreto-cron", "RESPALDO_CLAVE": CLAVE_PRUEBA},
        )
        entorno.start()
        self.addCleanup(entorno.stop)
        self.admin = crear_usuario("ADMIN")
        self.corredora = self.admin.corredora
        self.calificacion = self.crear_calificacion("INST-A", 1)
        self.otra = self.crear_calificacion("INST-B", 2)
        self.reporte = ReporteTributario.objects.create(
            tipo="DJ1949", periodo=2025, formato="CSV", corredora=self.corredora, generado_por=self.admin,
        )
        ReporteCalificacion.objects.create(reporte=self.reporte, calificacion=self.calificacion)
        Alerta.objects.create(
            calificacion=self.calificacion, numero_factor=8, valor_anterior=Decimal("0.1"),
            valor_actual=Decimal("0.2"), desviacion=Decimal("1"),
        )

    def crear_calificacion(self, instrumento, secuencia):
        calificacion = CalificacionTributaria(
            corredora=self.corredora, ejercicio=2025, instrumento=instrumento, secuencia=secuencia,
            mercado="Santiago", origen="CORREDOR", estado="DECLARADO", rut_inversionista="11111111-1",
        )
        return calificacion.guardar_con_factores({8: Decimal("0.1")}, {1: Decimal("100")}, usuario=self.admin)

    def documento(self, respaldo):
        cifrado = self.almacenamiento.archivos[respaldo.ruta_storage]
        contenido = respaldos.descifrar(cifrado, respaldos.clave_respaldo())
        return json.loads(gzip.decompress(contenido).decode("utf-8"))


@REQUIERE_CRYPTOGRAPHY
class RespaldoManualTests(BaseRespaldos):
    def test_respaldo_manual_completado_con_sha256_tamano_y_tablas(self):
        iniciar_sesion(self.client, self.admin)
        respuesta = self.client.post(reverse("respaldo_crear"))
        self.assertRedirects(respuesta, f"{reverse('respaldos')}?aviso=creado")
        respaldo = Respaldo.objects.get()
        self.assertEqual(respaldo.tipo, "MANUAL")
        self.assertEqual(respaldo.estado, "COMPLETADO")
        self.assertEqual(respaldo.solicitado_por, self.admin)
        self.assertEqual(respaldo.cifrado, respaldos.CIFRADO)
        contenido = self.almacenamiento.archivos[respaldo.ruta_storage]
        self.assertEqual(respaldo.sha256, hashlib.sha256(contenido).hexdigest())
        self.assertEqual(respaldo.tamano_bytes, len(contenido))
        self.assertEqual(self.almacenamiento.llamadas[0]["bucket"], "respaldos")
        self.assertEqual(self.almacenamiento.llamadas[0]["tipo_contenido"], "application/octet-stream")
        # Cifrado AES-256-GCM: nonce de 12 bytes antepuesto, sin el gzip en claro.
        self.assertTrue(respaldo.ruta_storage.endswith(".json.gz.enc"))
        self.assertFalse(contenido.startswith(b"\x1f\x8b"))
        self.assertNotIn(self.admin.email.encode(), contenido)
        tablas = self.documento(respaldo)["tablas"]
        for modelo in respaldos.MODELOS_RESPALDO:
            self.assertIn(modelo._meta.label_lower, tablas)
        self.assertEqual(len(tablas["calificaciones.calificaciontributaria"]), 2)
        self.assertEqual(len(tablas["calificaciones.reportecalificacion"]), 1)
        self.assertTrue(tablas["calificaciones.bitacoraauditoria"])
        self.assertTrue(BitacoraAuditoria.objects.filter(accion=auditoria.RESPALDO, usuario=self.admin).exists())

        pantalla = self.client.get(reverse("respaldos"), {"aviso": "creado"})
        self.assertContains(pantalla, "Respaldo completado.")
        self.assertContains(pantalla, "Manual")
        self.assertContains(pantalla, respaldos.CIFRADO)
        self.assertContains(pantalla, respaldos.tamano_legible(respaldo.tamano_bytes))

    def test_bucket_configurable(self):
        with mock.patch.dict(os.environ, {"SUPABASE_BUCKET_RESPALDOS": "otro-bucket"}):
            respaldo = respaldos.ejecutar_respaldo("MANUAL", usuario=self.admin)
        self.assertTrue(respaldo.ruta_storage.startswith("otro-bucket/"))

    def test_pantalla_filtra_por_estado_y_pagina_de_a_20(self):
        for _ in range(21):
            Respaldo.objects.create(tipo="PROGRAMADO", estado="COMPLETADO")
        Respaldo.objects.create(tipo="MANUAL", estado="FALLIDO", detalle_error="Error de prueba")
        iniciar_sesion(self.client, self.admin)
        fallidos = self.client.get(reverse("respaldos"), {"estado": "FALLIDO"})
        self.assertContains(fallidos, "Error de prueba")
        self.assertContains(fallidos, "Reintentar")
        self.assertContains(fallidos, "1 respaldo")
        todos = self.client.get(reverse("respaldos"))
        self.assertEqual(len(todos.context["pagina"].object_list), 20)
        self.assertContains(todos, "Página 1 de 2")
        self.assertEqual(self.client.get(reverse("respaldos"), {"estado": "OTRO"}).status_code, 200)

    def test_cada_respaldo_usa_un_nonce_distinto(self):
        uno = respaldos.ejecutar_respaldo("MANUAL", usuario=self.admin)
        dos = respaldos.ejecutar_respaldo("MANUAL", usuario=self.admin)
        archivos = self.almacenamiento.archivos
        self.assertNotEqual(archivos[uno.ruta_storage][:12], archivos[dos.ruta_storage][:12])

    def test_tamano_legible(self):
        self.assertEqual(respaldos.tamano_legible(0), "—")
        self.assertEqual(respaldos.tamano_legible(512), "512 B")
        self.assertEqual(respaldos.tamano_legible(2048), "2,0 KB")
        self.assertEqual(respaldos.tamano_legible(5 * 1024 * 1024), "5,0 MB")


class CifradoSinClaveTests(BaseRespaldos):
    """Sin clave, con clave inválida o sin cryptography no se sube nada en claro."""

    def comprobar_fallido(self, motivo):
        respaldo = respaldos.ejecutar_respaldo("MANUAL", usuario=self.admin)
        self.assertEqual(respaldo.estado, "FALLIDO")
        self.assertEqual(respaldo.detalle_error, motivo + respaldos.SUFIJO_NO_RESPALDADO)
        self.guardar_archivo.assert_not_called()
        self.assertEqual(respaldo.ruta_storage, "")
        self.assertTrue(BitacoraAuditoria.objects.filter(accion=auditoria.RESPALDO_FALLIDO).exists())

    def test_sin_clave(self):
        with mock.patch.dict(os.environ, {"RESPALDO_CLAVE": ""}):
            self.comprobar_fallido(respaldos.MENSAJE_SIN_CLAVE)

    def test_clave_invalida(self):
        for clave in ("no-es-base64!!", base64.urlsafe_b64encode(b"corta").decode()):
            with self.subTest(clave=clave), mock.patch.dict(os.environ, {"RESPALDO_CLAVE": clave}):
                Respaldo.objects.all().delete()
                self.guardar_archivo.reset_mock()
                self.comprobar_fallido(respaldos.MENSAJE_CLAVE_INVALIDA)

    def test_sin_paquete_cryptography(self):
        with mock.patch.dict(sys.modules, {"cryptography.hazmat.primitives.ciphers.aead": None}):
            self.comprobar_fallido(respaldos.MENSAJE_SIN_CRYPTOGRAPHY)

    def test_restaurar_sin_clave_no_cambia_nada(self):
        Respaldo.objects.create(
            tipo="MANUAL", estado="COMPLETADO", ruta_storage="respaldos/x.enc", sha256="0" * 64,
            cifrado=respaldos.CIFRADO,
        )
        with mock.patch.dict(os.environ, {"RESPALDO_CLAVE": ""}):
            with self.assertRaisesMessage(
                respaldos.ErrorRestauracion, respaldos.MENSAJE_SIN_CLAVE + respaldos.SUFIJO_NO_RESTAURADO,
            ):
                respaldos.restaurar_ultimo(self.admin)
        self.leer_archivo.assert_not_called()

    def test_respaldo_anterior_sin_cifrar_se_puede_restaurar(self):
        # Respaldos guardados antes del cifrado propio (gzip en claro, con sha256).
        contenido = respaldos.generar_contenido()
        self.almacenamiento.archivos["respaldos/antiguo.json.gz"] = contenido
        Respaldo.objects.create(
            tipo="MANUAL", estado="COMPLETADO", ruta_storage="respaldos/antiguo.json.gz",
            sha256=hashlib.sha256(contenido).hexdigest(), cifrado=respaldos.CIFRADO_ANTERIOR,
        )
        CalificacionTributaria.objects.filter(pk=self.calificacion.pk).update(instrumento="CAMBIADO")
        respaldos.restaurar_ultimo(self.admin)
        self.assertEqual(CalificacionTributaria.objects.get(pk=self.calificacion.pk).instrumento, "INST-A")


@REQUIERE_CRYPTOGRAPHY
class RespaldoFallidoTests(BaseRespaldos):
    def fallar_subida(self):
        self.guardar_archivo.side_effect = ErrorAlmacenamiento("No se pudo guardar el archivo en el almacenamiento.")

    def test_fallo_de_subida_queda_fallido_registra_y_avisa_a_soporte(self):
        self.fallar_subida()
        iniciar_sesion(self.client, self.admin)
        with mock.patch.dict(os.environ, {"SOPORTE_EMAIL": "soporte@nuam.cl"}):
            respuesta = self.client.post(reverse("respaldo_crear"))
        self.assertRedirects(respuesta, f"{reverse('respaldos')}?error=fallido")
        respaldo = Respaldo.objects.get()
        self.assertEqual(respaldo.estado, "FALLIDO")
        self.assertIn("No se pudo guardar", respaldo.detalle_error)
        evento = BitacoraAuditoria.objects.get(accion=auditoria.RESPALDO_FALLIDO)
        self.assertEqual(evento.valor_nuevo["respaldo_id"], respaldo.pk)
        self.assertEqual(evento.origen, auditoria.ORIGEN_RESPALDOS)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["soporte@nuam.cl"])
        self.assertIn("CRÍTICO", mail.outbox[0].subject)
        self.assertIn("No se pudo guardar", mail.outbox[0].body)

        pantalla = self.client.get(reverse("respaldos"))
        self.assertContains(pantalla, reverse("respaldo_reintentar", args=[respaldo.pk]))

        self.guardar_archivo.side_effect = self.almacenamiento.guardar
        reintento = self.client.post(reverse("respaldo_reintentar", args=[respaldo.pk]))
        self.assertRedirects(reintento, f"{reverse('respaldos')}?aviso=reintentado")
        respaldo.refresh_from_db()
        self.assertEqual(respaldo.estado, "COMPLETADO")
        self.assertEqual(respaldo.detalle_error, "")
        self.assertEqual(Respaldo.objects.count(), 1)
        # Un respaldo completado ya no se reintenta.
        otra_vez = self.client.post(reverse("respaldo_reintentar", args=[respaldo.pk]))
        self.assertRedirects(otra_vez, f"{reverse('respaldos')}?error=no_fallido")

    def test_fallo_al_serializar_y_correo_a_administradores_sin_soporte(self):
        crear_usuario("ADMIN", email="otro.admin@prueba.cl")
        crear_usuario("ANALISTA", email="analista@prueba.cl")
        with mock.patch("calificaciones.respaldos.generar_contenido", side_effect=RuntimeError("falla serializar")):
            respaldo = respaldos.ejecutar_respaldo("PROGRAMADO")
        self.assertEqual(respaldo.estado, "FALLIDO")
        self.assertIn("RuntimeError: falla serializar", respaldo.detalle_error)
        self.assertEqual(sorted(mail.outbox[0].to), sorted([self.admin.email, "otro.admin@prueba.cl"]))
        # Informe 5.1: el programado no tiene autor (se muestra como "Sistema").
        self.assertIsNone(BitacoraAuditoria.objects.get(accion=auditoria.RESPALDO_FALLIDO).usuario)

    def test_si_falla_el_correo_solo_se_registra_en_el_log(self):
        self.fallar_subida()
        with mock.patch("calificaciones.respaldos.send_mail", side_effect=OSError("smtp caído")):
            with self.assertLogs("calificaciones.respaldos", level="ERROR"):
                respaldo = respaldos.ejecutar_respaldo("MANUAL", usuario=self.admin)
        self.assertEqual(respaldo.estado, "FALLIDO")


class HoraProgramadaTests(BaseRespaldos):
    """HU-09: el cron corre a las 03 y 04 UTC y solo a la 00 de Santiago genera el respaldo."""

    def test_solo_a_la_hora_00_local(self):
        self.assertIsNone(respaldos.motivo_omitir_programado(a_las("2026-12-05 00:00")))
        self.assertIsNone(respaldos.motivo_omitir_programado(a_las("2026-12-05 00:59")))
        for hora in ("2026-12-05 01:00", "2026-12-05 03:00", "2026-12-04 23:59"):
            with self.subTest(hora=hora):
                self.assertIn("fuera de la hora", respaldos.motivo_omitir_programado(a_las(hora)))

    def test_hora_00_en_utc_no_basta(self):
        # 00:00 UTC son las 21:00 (o 20:00) del día anterior en Santiago.
        ahora = datetime.fromisoformat("2026-12-05T00:00:00+00:00")
        self.assertIsNotNone(respaldos.motivo_omitir_programado(ahora))

    def test_cambio_de_horario_sin_hora_00(self):
        # El 06-09-2026 el reloj de Santiago salta de 23:59 a 01:00.
        self.assertIsNone(respaldos.motivo_omitir_programado(a_las("2026-09-06 01:30")))
        self.assertIsNotNone(respaldos.motivo_omitir_programado(a_las("2026-09-05 01:30")))

    def test_omite_si_ya_hay_programado_completado_ese_dia(self):
        Respaldo.objects.create(tipo="PROGRAMADO", estado="FALLIDO", fecha=a_las("2026-12-05 00:01"))
        Respaldo.objects.create(tipo="MANUAL", estado="COMPLETADO", fecha=a_las("2026-12-05 00:02"))
        Respaldo.objects.create(tipo="PROGRAMADO", estado="COMPLETADO", fecha=a_las("2026-12-04 00:01"))
        self.assertIsNone(respaldos.motivo_omitir_programado(a_las("2026-12-05 00:30")))
        Respaldo.objects.create(tipo="PROGRAMADO", estado="COMPLETADO", fecha=a_las("2026-12-05 00:03"))
        self.assertIn("ya existe", respaldos.motivo_omitir_programado(a_las("2026-12-05 00:30")))

    def test_bordes_del_dia_local_al_buscar_el_programado(self):
        # 23:59:59 del día anterior y 00:00 del día siguiente no cuentan para el 05-12.
        Respaldo.objects.create(tipo="PROGRAMADO", estado="COMPLETADO", fecha=a_las("2026-12-04 23:59:59"))
        Respaldo.objects.create(tipo="PROGRAMADO", estado="COMPLETADO", fecha=a_las("2026-12-06 00:00"))
        self.assertIsNone(respaldos.motivo_omitir_programado(a_las("2026-12-05 00:30")))
        # 00:00:00 en punto ya es del 05-12.
        Respaldo.objects.create(tipo="PROGRAMADO", estado="COMPLETADO", fecha=a_las("2026-12-05 00:00"))
        self.assertIn("ya existe", respaldos.motivo_omitir_programado(a_las("2026-12-05 00:30")))

    def test_dia_sin_hora_00_cuenta_desde_la_01(self):
        # 06-09-2026: no existe la 00:00 local; el día empieza a la 01:00 (-03).
        Respaldo.objects.create(tipo="PROGRAMADO", estado="COMPLETADO", fecha=a_las("2026-09-05 23:59:59"))
        self.assertIsNone(respaldos.motivo_omitir_programado(a_las("2026-09-06 01:30")))
        Respaldo.objects.create(tipo="PROGRAMADO", estado="COMPLETADO", fecha=a_las("2026-09-06 01:00"))
        self.assertIn("ya existe", respaldos.motivo_omitir_programado(a_las("2026-09-06 01:30")))

    def test_endpoint_fuera_de_hora_responde_omitido(self):
        with mock.patch("django.utils.timezone.now", return_value=a_las("2026-12-05 03:00")):
            respuesta = self.client.get(reverse("respaldo_programado"), HTTP_AUTHORIZATION="Bearer secreto-cron")
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json()["estado"], "omitido")
        self.assertFalse(Respaldo.objects.exists())
        self.guardar_archivo.assert_not_called()

    def test_comando_fuera_de_hora_no_hace_nada(self):
        salida = StringIO()
        with mock.patch("django.utils.timezone.now", return_value=a_las("2026-12-05 03:00")):
            call_command("respaldar", stdout=salida)
        self.assertIn("omitido", salida.getvalue())
        self.assertFalse(Respaldo.objects.exists())


@REQUIERE_CRYPTOGRAPHY
class RespaldoProgramadoTests(BaseRespaldos):
    def setUp(self):
        super().setUp()
        # A la medianoche de Santiago, cuando corresponde generar el programado.
        parche = mock.patch("calificaciones.respaldos.motivo_omitir_programado", return_value=None)
        parche.start()
        self.addCleanup(parche.stop)

    def test_sin_cabecera_o_con_secreto_incorrecto_no_hace_nada(self):
        ruta = reverse("respaldo_programado")
        self.assertEqual(self.client.get(ruta).status_code, 401)
        self.assertEqual(self.client.get(ruta, HTTP_AUTHORIZATION="Bearer otro").status_code, 403)
        self.assertEqual(self.client.get(ruta, HTTP_AUTHORIZATION="secreto-cron").status_code, 403)
        with mock.patch.dict(os.environ, {"CRON_SECRET": ""}):
            self.assertEqual(self.client.get(ruta, HTTP_AUTHORIZATION="Bearer ").status_code, 403)
        self.assertEqual(self.client.post(ruta, HTTP_AUTHORIZATION="Bearer secreto-cron").status_code, 405)
        self.assertFalse(Respaldo.objects.exists())
        self.guardar_archivo.assert_not_called()

    def test_con_secreto_correcto_crea_respaldo_programado_sin_sesion(self):
        respuesta = self.client.get(reverse("respaldo_programado"), HTTP_AUTHORIZATION="Bearer secreto-cron")
        self.assertEqual(respuesta.status_code, 200)
        respaldo = Respaldo.objects.get()
        self.assertEqual(respuesta.json(), {"respaldo_id": respaldo.pk, "estado": "COMPLETADO"})
        self.assertEqual(respaldo.tipo, "PROGRAMADO")
        self.assertIsNone(respaldo.solicitado_por)
        self.assertEqual(respaldo.cifrado, respaldos.CIFRADO)
        # Informe 5.1: evento sin autor; en la bitácora y su CSV aparece "Sistema".
        evento = BitacoraAuditoria.objects.get(accion=auditoria.RESPALDO)
        self.assertIsNone(evento.usuario)
        iniciar_sesion(self.client, self.admin)
        csv_bitacora = self.client.get(reverse("bitacora_exportar"), {"usuario": "sistema"}).content.decode("utf-8")
        self.assertIn(f"{evento.pk},", csv_bitacora)
        self.assertIn(",,Sistema,RESPALDO,", csv_bitacora)
        self.assertContains(self.client.get(reverse("bitacora"), {"usuario": "sistema"}), "Sistema")

    def test_comando_con_forzar_genera_fuera_de_hora(self):
        with mock.patch("calificaciones.respaldos.motivo_omitir_programado", return_value="fuera de hora"):
            call_command("respaldar", "--forzar", stdout=StringIO())
        self.assertEqual(Respaldo.objects.get().estado, "COMPLETADO")

    def test_comando_respaldar(self):
        salida = StringIO()
        call_command("respaldar", stdout=salida)
        respaldo = Respaldo.objects.get()
        self.assertEqual((respaldo.tipo, respaldo.estado), ("PROGRAMADO", "COMPLETADO"))
        self.assertIn("completado", salida.getvalue())
        self.guardar_archivo.side_effect = ErrorAlmacenamiento("sin almacenamiento")
        with self.assertRaises(CommandError):
            call_command("respaldar", stdout=StringIO())
        self.assertEqual(Respaldo.objects.filter(estado="FALLIDO").count(), 1)


@REQUIERE_CRYPTOGRAPHY
class RestaurarTests(BaseRespaldos):
    def setUp(self):
        super().setUp()
        self.respaldo = respaldos.ejecutar_respaldo("MANUAL", usuario=self.admin)
        iniciar_sesion(self.client, self.admin)

    def test_pide_confirmacion_y_muestra_fecha(self):
        respuesta = self.client.get(reverse("respaldo_restaurar"))
        self.assertContains(respuesta, "RESTAURAR")
        self.assertContains(respuesta, self.respaldo.sha256)
        self.assertContains(respuesta, "Fecha del respaldo")

    def test_exige_escribir_restaurar(self):
        self.calificacion.instrumento = "CAMBIADO"
        self.calificacion.save()
        for valor in ("", "restaurar", "SI"):
            respuesta = self.client.post(reverse("respaldo_restaurar"), {"confirmacion": valor})
            self.assertEqual(respuesta.status_code, 400)
        self.assertFalse(BitacoraAuditoria.objects.filter(accion=auditoria.RESTAURAR_RESPALDO).exists())
        self.assertEqual(CalificacionTributaria.objects.get(pk=self.calificacion.pk).instrumento, "CAMBIADO")

    def test_restaura_calificaciones_borradas_y_modificadas_sin_tocar_bitacora(self):
        posterior = Usuario.objects.create(
            auth_user_id="00000000-0000-0000-0000-000000000099", rut="22222222-2", nombre="Posterior",
            email="posterior@prueba.cl", rol="ANALISTA", corredora=self.corredora,
        )
        self.calificacion.guardar_con_factores({8: Decimal("0.5")}, {1: Decimal("999")}, usuario=self.admin)
        CalificacionTributaria.objects.filter(pk=self.calificacion.pk).update(instrumento="CAMBIADO")
        otra_pk = self.otra.pk
        self.otra.eliminar_auditado(usuario=self.admin)
        nueva = self.crear_calificacion("INST-NUEVA", 3)
        Corredora.objects.filter(pk=self.corredora.pk).update(razon_social="Cambiada")
        eventos_antes = list(BitacoraAuditoria.objects.order_by("pk").values_list("pk", "accion"))

        respuesta = self.client.post(reverse("respaldo_restaurar"), {"confirmacion": "RESTAURAR"})
        self.assertRedirects(respuesta, f"{reverse('respaldos')}?aviso=restaurado")

        self.assertEqual(
            sorted(CalificacionTributaria.objects.values_list("instrumento", flat=True)), ["INST-A", "INST-B"],
        )
        self.assertFalse(CalificacionTributaria.objects.filter(pk=nueva.pk).exists())
        self.assertEqual(FactorCalificacion.objects.get(calificacion=self.calificacion).valor, Decimal("0.1"))
        self.assertEqual(MontoCalificacion.objects.get(calificacion=self.calificacion).valor, Decimal("100"))
        self.assertTrue(MontoCalificacion.objects.filter(calificacion_id=otra_pk).exists())
        self.assertEqual(ReporteCalificacion.objects.get().calificacion_id, self.calificacion.pk)
        self.assertEqual(Alerta.objects.count(), 1)
        self.assertEqual(Corredora.objects.get(pk=self.corredora.pk).razon_social, "Corredora de Prueba")
        # Los usuarios creados después del respaldo se conservan.
        self.assertTrue(Usuario.objects.filter(pk=posterior.pk).exists())
        # La bitácora previa queda intacta y se agrega el evento de restauración.
        eventos_despues = list(BitacoraAuditoria.objects.order_by("pk").values_list("pk", "accion"))
        self.assertEqual(eventos_despues[:-1], eventos_antes)
        ultimo = BitacoraAuditoria.objects.order_by("-pk").first()
        self.assertEqual(ultimo.accion, auditoria.RESTAURAR_RESPALDO)
        self.assertEqual(ultimo.usuario, self.admin)
        self.assertEqual(ultimo.valor_nuevo["respaldo_id"], self.respaldo.pk)
        self.assertEqual(ultimo.valor_nuevo["fecha"], self.respaldo.fecha.isoformat())

    def test_no_modifica_al_administrador_que_restaura(self):
        Usuario.objects.filter(pk=self.admin.pk).update(nombre="Nombre nuevo")
        self.client.post(reverse("respaldo_restaurar"), {"confirmacion": "RESTAURAR"})
        self.assertEqual(Usuario.objects.get(pk=self.admin.pk).nombre, "Nombre nuevo")

    def test_sha256_alterado_no_cambia_nada(self):
        CalificacionTributaria.objects.filter(pk=self.calificacion.pk).update(instrumento="CAMBIADO")
        contenido = self.almacenamiento.archivos[self.respaldo.ruta_storage]
        self.almacenamiento.archivos[self.respaldo.ruta_storage] = contenido + b"x"
        respuesta = self.client.post(reverse("respaldo_restaurar"), {"confirmacion": "RESTAURAR"})
        self.assertEqual(respuesta.status_code, 400)
        self.assertContains(respuesta, respaldos.MENSAJE_INTEGRIDAD, status_code=400)
        self.assertEqual(CalificacionTributaria.objects.get(pk=self.calificacion.pk).instrumento, "CAMBIADO")
        self.assertFalse(BitacoraAuditoria.objects.filter(accion=auditoria.RESTAURAR_RESPALDO).exists())

    def test_clave_distinta_no_descifra_ni_cambia_nada(self):
        CalificacionTributaria.objects.filter(pk=self.calificacion.pk).update(instrumento="CAMBIADO")
        with mock.patch.dict(os.environ, {"RESPALDO_CLAVE": OTRA_CLAVE}):
            respuesta = self.client.post(reverse("respaldo_restaurar"), {"confirmacion": "RESTAURAR"})
        self.assertContains(respuesta, respaldos.MENSAJE_DESCIFRADO, status_code=400)
        self.assertEqual(CalificacionTributaria.objects.get(pk=self.calificacion.pk).instrumento, "CAMBIADO")

    def test_rollback_si_falla_a_mitad_de_la_restauracion(self):
        CalificacionTributaria.objects.filter(pk=self.calificacion.pk).update(instrumento="CAMBIADO")
        with mock.patch("calificaciones.respaldos._reiniciar_secuencias", side_effect=RuntimeError("falla")):
            respuesta = self.client.post(reverse("respaldo_restaurar"), {"confirmacion": "RESTAURAR"})
        self.assertContains(respuesta, respaldos.MENSAJE_FALLO_RESTAURAR, status_code=400)
        self.assertEqual(CalificacionTributaria.objects.get(pk=self.calificacion.pk).instrumento, "CAMBIADO")
        self.assertEqual(ReporteCalificacion.objects.count(), 1)
        self.assertEqual(Alerta.objects.count(), 1)

    def test_restaura_solo_el_ultimo_completado(self):
        self.guardar_archivo.side_effect = ErrorAlmacenamiento("falla")
        respaldos.ejecutar_respaldo("MANUAL", usuario=self.admin)
        self.assertEqual(respaldos.ultimo_completado(), self.respaldo)

    def test_sin_respaldo_completado(self):
        Respaldo.objects.all().delete()
        self.assertContains(self.client.get(reverse("respaldo_restaurar")), "No hay un respaldo completado")
        respuesta = self.client.post(reverse("respaldo_restaurar"), {"confirmacion": "RESTAURAR"})
        self.assertContains(respuesta, respaldos.MENSAJE_SIN_RESPALDO, status_code=400)


class AccesoRespaldosTests(BaseRespaldos):
    def test_solo_admin(self):
        respaldo = Respaldo.objects.create(tipo="MANUAL", estado="FALLIDO")
        for rol in ("ANALISTA", "AUDITOR", "CORREDOR"):
            iniciar_sesion(self.client, crear_usuario(rol))
            with self.subTest(rol=rol):
                self.assertEqual(self.client.get(reverse("respaldos")).status_code, 403)
                self.assertEqual(self.client.post(reverse("respaldo_crear")).status_code, 403)
                self.assertEqual(self.client.post(reverse("respaldo_reintentar", args=[respaldo.pk])).status_code, 403)
                self.assertEqual(self.client.get(reverse("respaldo_restaurar")).status_code, 403)
                self.assertEqual(
                    self.client.post(reverse("respaldo_restaurar"), {"confirmacion": "RESTAURAR"}).status_code, 403,
                )
        self.assertEqual(Respaldo.objects.count(), 1)
        self.guardar_archivo.assert_not_called()

    def test_sin_sesion_redirige_y_get_no_crea(self):
        self.assertRedirects(self.client.post(reverse("respaldo_crear")), reverse("acceso"))
        iniciar_sesion(self.client, self.admin)
        self.assertEqual(self.client.get(reverse("respaldo_crear")).status_code, 405)
        self.assertFalse(Respaldo.objects.exists())
