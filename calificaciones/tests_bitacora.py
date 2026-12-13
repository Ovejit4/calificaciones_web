"""Pruebas de la bitácora de auditoría (RF-34 a RF-37, PU-04, PI-01)."""

import json
from decimal import Decimal
from unittest import mock

from django.db import DatabaseError, connection, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from . import auditoria
from .models import (
    BitacoraAuditoria,
    CalificacionTributaria,
    FactorCalificacion,
    MontoCalificacion,
    ReporteCalificacion,
    ReporteTributario,
)
from .sesion_pruebas import crear_usuario
from .tests_reglas import crear_corredora, datos_calificacion


class BaseBitacora(TestCase):
    def setUp(self):
        self.corredora = crear_corredora()
        self.usuario = crear_usuario("ANALISTA")

    def crear_calificacion(self, factores=None, montos=None, **extra):
        calificacion = CalificacionTributaria(**datos_calificacion(self.corredora, **extra))
        calificacion.guardar_con_factores(
            factores or {8: Decimal("0.4")},
            montos if montos is not None else {1: Decimal("100")},
            usuario=self.usuario,
        )
        return calificacion


class InstantaneaTests(BaseBitacora):
    def test_instantanea_serializable_con_factores_y_montos(self):
        calificacion = self.crear_calificacion(
            {8: Decimal("0.4"), 20: Decimal("0.12345678")}, {1: Decimal("1500.50")}
        )
        foto = auditoria.instantanea(calificacion)
        json.dumps(foto)  # no debe fallar
        self.assertEqual(foto["id"], calificacion.pk)
        self.assertEqual(foto["instrumento"], "CHILE")
        self.assertEqual(foto["corredora_id"], self.corredora.pk)
        self.assertEqual(foto["factores"], {"8": "0.40000000", "20": "0.12345678"})
        self.assertEqual(foto["montos"], {"1": "1500.50"})


class CrearModificarEliminarTests(BaseBitacora):
    def test_crear_registra_evento(self):
        calificacion = self.crear_calificacion()
        evento = BitacoraAuditoria.objects.get()
        self.assertEqual(evento.accion, auditoria.CREAR)
        self.assertEqual(evento.origen, auditoria.ORIGEN_MANUAL)
        self.assertEqual(evento.usuario, self.usuario)
        self.assertEqual(evento.calificacion_id, calificacion.pk)
        self.assertIsNone(evento.valor_anterior)
        self.assertEqual(evento.valor_nuevo["factores"], {"8": "0.40000000"})
        self.assertEqual(calificacion.creado_por, self.usuario)
        self.assertEqual(calificacion.actualizado_por, self.usuario)

    def test_origen_carga_masiva(self):
        calificacion = CalificacionTributaria(**datos_calificacion(self.corredora))
        calificacion.guardar_con_factores(
            {8: Decimal("0.1")}, usuario=self.usuario, origen=auditoria.ORIGEN_CARGA_MASIVA
        )
        self.assertEqual(BitacoraAuditoria.objects.get().origen, "Archivo de carga masiva CSV")

    def test_modificar_registra_anterior_y_nuevo(self):
        """PU-04: queda usuario, acción, fecha y valores anterior/nuevo."""
        calificacion = self.crear_calificacion()
        otro = crear_usuario("ADMIN")
        calificacion.estado = "DECLARADO"
        calificacion.guardar_con_factores(
            {8: Decimal("0.7")}, {1: Decimal("200")}, usuario=otro
        )

        evento = BitacoraAuditoria.objects.get(accion=auditoria.MODIFICAR)
        self.assertEqual(evento.usuario, otro)
        self.assertIsNotNone(evento.fecha_hora)
        self.assertEqual(evento.calificacion_id, calificacion.pk)
        self.assertEqual(evento.valor_anterior["estado"], "PENDIENTE")
        self.assertEqual(evento.valor_anterior["factores"], {"8": "0.40000000"})
        self.assertEqual(evento.valor_anterior["montos"], {"1": "100.00"})
        self.assertEqual(evento.valor_nuevo["estado"], "DECLARADO")
        self.assertEqual(evento.valor_nuevo["factores"], {"8": "0.70000000"})
        self.assertEqual(evento.valor_nuevo["montos"], {"1": "200.00"})

        calificacion.refresh_from_db()
        self.assertEqual(calificacion.creado_por, self.usuario)
        self.assertEqual(calificacion.actualizado_por, otro)

    def test_eliminar_registra_evento_y_borra(self):
        calificacion = self.crear_calificacion()
        calificacion_id = calificacion.pk
        calificacion.eliminar_auditado(usuario=self.usuario)

        self.assertFalse(CalificacionTributaria.objects.exists())
        self.assertFalse(FactorCalificacion.objects.exists())
        evento = BitacoraAuditoria.objects.get(accion=auditoria.ELIMINAR)
        self.assertEqual(evento.calificacion_id, calificacion_id)
        self.assertEqual(evento.usuario, self.usuario)
        self.assertEqual(evento.valor_anterior["id"], calificacion_id)
        self.assertEqual(evento.valor_anterior["factores"], {"8": "0.40000000"})
        self.assertIsNone(evento.valor_nuevo)

    def test_eliminar_con_reporte_asociado_lanza_protected_error(self):
        calificacion = self.crear_calificacion()
        reporte = ReporteTributario.objects.create(
            tipo="DJ1949", periodo=2025, formato="CSV",
            corredora=self.corredora, generado_por=self.usuario,
        )
        ReporteCalificacion.objects.create(reporte=reporte, calificacion=calificacion)

        with self.assertRaises(ProtectedError):
            calificacion.eliminar_auditado(usuario=self.usuario)

        self.assertTrue(CalificacionTributaria.objects.filter(pk=calificacion.pk).exists())
        self.assertFalse(BitacoraAuditoria.objects.filter(accion=auditoria.ELIMINAR).exists())

    def test_validacion_fallida_no_registra_evento(self):
        calificacion = CalificacionTributaria(**datos_calificacion(self.corredora))
        with self.assertRaises(Exception):
            calificacion.guardar_con_factores(
                {8: Decimal("0.6"), 9: Decimal("0.6")}, usuario=self.usuario
            )
        self.assertFalse(BitacoraAuditoria.objects.exists())

    def test_usuario_es_obligatorio(self):
        calificacion = CalificacionTributaria(**datos_calificacion(self.corredora))
        with self.assertRaises(TypeError):
            calificacion.guardar_con_factores({8: Decimal("0.1")})


class FalloAuditoriaTests(BaseBitacora):
    """PI-01 / RF-36: si no se puede auditar, no se guarda nada."""

    def test_fallo_al_crear_no_deja_calificacion(self):
        calificacion = CalificacionTributaria(**datos_calificacion(self.corredora))
        with mock.patch.object(
            auditoria, "registrar_evento", side_effect=DatabaseError("bitácora caída")
        ):
            with self.assertRaisesMessage(
                auditoria.ErrorAuditoria, "Error de Auditoría: No se puede completar la modificación sin registrar en la bitácora"
            ):
                calificacion.guardar_con_factores(
                    {8: Decimal("0.4")}, {1: Decimal("100")}, usuario=self.usuario
                )
        self.assertFalse(CalificacionTributaria.objects.exists())
        self.assertFalse(FactorCalificacion.objects.exists())
        self.assertFalse(MontoCalificacion.objects.exists())
        self.assertFalse(BitacoraAuditoria.objects.exists())

    def test_fallo_al_modificar_conserva_lo_anterior(self):
        calificacion = self.crear_calificacion()
        calificacion.estado = "DECLARADO"
        with mock.patch.object(auditoria, "registrar_evento", side_effect=RuntimeError("x")):
            with self.assertRaises(auditoria.ErrorAuditoria):
                calificacion.guardar_con_factores(
                    {8: Decimal("0.9")}, {1: Decimal("999")}, usuario=self.usuario
                )
        guardada = CalificacionTributaria.objects.get(pk=calificacion.pk)
        self.assertEqual(guardada.estado, "PENDIENTE")
        self.assertEqual(guardada.factores.get().valor, Decimal("0.4"))
        self.assertEqual(guardada.montos.get().valor, Decimal("100"))
        self.assertEqual(BitacoraAuditoria.objects.count(), 1)  # solo el CREAR

    def test_fallo_al_eliminar_no_borra(self):
        calificacion = self.crear_calificacion()
        with mock.patch.object(auditoria, "registrar_evento", side_effect=RuntimeError("x")):
            with self.assertRaises(auditoria.ErrorAuditoria):
                calificacion.eliminar_auditado(usuario=self.usuario)
        self.assertTrue(CalificacionTributaria.objects.filter(pk=calificacion.pk).exists())

    def test_registrar_evento_propaga_errores(self):
        from .models import Usuario

        # Un usuario sin guardar no se puede referenciar: la excepción se propaga.
        with self.assertRaises(Exception):
            with transaction.atomic():
                auditoria.registrar_evento(Usuario(), auditoria.CREAR, auditoria.ORIGEN_MANUAL)

    def test_evento_automatico_sin_usuario(self):
        # Informe 5.1: las operaciones automáticas quedan sin autor ("Sistema").
        evento = auditoria.registrar_evento(None, auditoria.RESPALDO, auditoria.ORIGEN_RESPALDOS)
        self.assertIsNone(BitacoraAuditoria.objects.get(pk=evento.pk).usuario)


class InmutabilidadTests(BaseBitacora):
    """PU-04 / RF-37: la bitácora no admite UPDATE ni DELETE directos."""

    def setUp(self):
        super().setUp()
        self.evento = auditoria.registrar_evento(
            self.usuario, auditoria.ACCESO_DENEGADO, auditoria.ORIGEN_SEGURIDAD
        )

    def test_update_directo_falla(self):
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE bitacora_auditoria SET accion = %s WHERE id = %s",
                    ["MANIPULADO", self.evento.pk],
                )
        self.evento.refresh_from_db()
        self.assertEqual(self.evento.accion, auditoria.ACCESO_DENEGADO)

    def test_delete_directo_falla(self):
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM bitacora_auditoria WHERE id = %s", [self.evento.pk])
        self.assertTrue(BitacoraAuditoria.objects.filter(pk=self.evento.pk).exists())

    def test_orm_tampoco_puede_modificar_ni_borrar(self):
        with self.assertRaises(DatabaseError), transaction.atomic():
            BitacoraAuditoria.objects.filter(pk=self.evento.pk).update(origen="otro")
        with self.assertRaises(DatabaseError), transaction.atomic():
            BitacoraAuditoria.objects.filter(pk=self.evento.pk).delete()
        self.assertEqual(BitacoraAuditoria.objects.get(pk=self.evento.pk).origen, "Seguridad")
