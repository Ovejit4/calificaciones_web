"""Pruebas de la carga masiva real (RF-29 a RF-33, RF-35)."""
from decimal import Decimal
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from calificaciones import auditoria
from calificaciones.models import (
    ArchivoImportacion, BitacoraAuditoria, CalificacionTributaria, Corredora, FactorCalificacion,
)
from calificaciones.sesion_pruebas import crear_usuario, iniciar_sesion

from . import almacenamiento, importacion

ENCABEZADO = "Ejercicio;Mercado;Instrumento;Secuencia;RUT inversionista;Tipo sociedad;Factor 8;Factor 9\n"
LOTE_VALIDO = (
    ENCABEZADO
    + "2025;ACN;INST-A;1;11.111.111-1;A;0,25;0.5\n"
    + "2025;ACN;INST-B;2;11111111-1;C;0.1;\n"
).encode()


class AlmacenamientoFalso:
    """Reemplaza el almacenamiento real en memoria."""

    def __init__(self):
        self.archivos = {}

    def guardar(self, contenido, ruta):
        self.archivos["falso/" + ruta] = contenido
        return "falso/" + ruta

    def leer(self, ruta):
        return self.archivos[ruta]


class CargaMasivaBase(TestCase):
    # Informe 6.2: cargan Administrador y Analista (el Corredor no importa CSV).
    rol = "ANALISTA"

    def setUp(self):
        self.usuario = crear_usuario(self.rol)
        self.corredora = self.usuario.corredora
        iniciar_sesion(self.client, self.usuario)
        self.almacen = AlmacenamientoFalso()
        for nombre, falso in (("guardar_archivo", self.almacen.guardar), ("leer_archivo", self.almacen.leer)):
            parche = mock.patch.object(almacenamiento, nombre, side_effect=falso)
            self.addCleanup(parche.stop)
            setattr(self, nombre, parche.start())

    def subir(self, contenido, client=None, **extra):
        return (client or self.client).post(reverse("carga"), {
            "archivo": SimpleUploadedFile("lote.csv", contenido, content_type="text/csv"), **extra,
        })

    def confirmar(self, archivo_id, client=None, **extra):
        return (client or self.client).post(reverse("carga_confirmar"), {"archivo_id": archivo_id, **extra})

    def subir_y_confirmar(self, contenido):
        respuesta = self.subir(contenido)
        archivo = respuesta.context["archivo_pendiente"]
        return self.confirmar(archivo.pk), archivo

    def crear_existente(self, **campos):
        datos = {
            "corredora": self.corredora, "ejercicio": 2025, "mercado": "ACN", "instrumento": "INST-A",
            "secuencia": 1, "origen": "CORREDOR", "estado": "DECLARADO", "rut_inversionista": "22222222-2",
        }
        datos.update(campos)
        calificacion = CalificacionTributaria(**datos)
        calificacion.guardar_con_factores({8: Decimal("0.9")}, usuario=self.usuario)
        return calificacion


class LoteValidoTests(CargaMasivaBase):
    def test_prevalidacion_informa_altas_y_actualizaciones_y_no_importa(self):
        self.crear_existente()
        eventos = BitacoraAuditoria.objects.count()
        respuesta = self.subir(LOTE_VALIDO)
        self.assertContains(respuesta, "altas 1, actualizaciones 1")
        self.assertContains(respuesta, "Confirmar carga")
        self.assertContains(respuesta, f'action="{reverse("carga_confirmar")}"')
        archivo = ArchivoImportacion.objects.get()
        self.assertEqual(archivo.estado, "PENDIENTE")
        self.assertEqual(archivo.corredora, self.corredora)
        self.assertEqual(archivo.sha256, importacion.calcular_sha256(LOTE_VALIDO))
        self.guardar_archivo.assert_called_once()
        ruta = self.guardar_archivo.call_args.args[1]
        self.assertRegex(ruta, rf"^{self.corredora.pk}/\d{{4}}-\d{{2}}-\d{{2}}/{archivo.sha256}\.csv$")
        # Nada se importó todavía.
        self.assertEqual(CalificacionTributaria.objects.count(), 1)
        self.assertEqual(BitacoraAuditoria.objects.count(), eventos)

    def test_confirmar_crea_y_actualiza_en_una_operacion(self):
        existente = self.crear_existente()
        respuesta, archivo = self.subir_y_confirmar(LOTE_VALIDO)
        self.assertContains(respuesta, "Carga completada. Altas: 1. Actualizaciones: 1.")

        archivo.refresh_from_db()
        self.assertEqual(archivo.estado, "COMPLETADO")
        self.assertEqual(CalificacionTributaria.objects.count(), 2)
        self.assertEqual(set(archivo.calificaciones.values_list("instrumento", flat=True)), {"INST-A", "INST-B"})

        existente.refresh_from_db()
        self.assertEqual(existente.rut_inversionista, "11111111-1")
        self.assertEqual(existente.estado, "DECLARADO")  # la actualización conserva el estado
        self.assertEqual(
            dict(existente.factores.values_list("numero_factor", "valor")),
            {8: Decimal("0.25"), 9: Decimal("0.5")},
        )
        nueva = CalificacionTributaria.objects.get(instrumento="INST-B")
        self.assertEqual(nueva.estado, "PENDIENTE")
        self.assertEqual(nueva.origen, "CORREDOR")
        self.assertEqual(nueva.creado_por, self.usuario)
        self.assertEqual(dict(nueva.factores.values_list("numero_factor", "valor")), {8: Decimal("0.1")})

        eventos = BitacoraAuditoria.objects.filter(origen=auditoria.ORIGEN_CARGA_MASIVA)
        self.assertEqual(
            sorted(eventos.values_list("accion", flat=True)),
            [auditoria.CARGA_MASIVA, auditoria.CREAR, auditoria.MODIFICAR],
        )
        resumen = eventos.get(accion=auditoria.CARGA_MASIVA)
        self.assertEqual(resumen.usuario, self.usuario)
        self.assertEqual(resumen.valor_nuevo, {
            "archivo_id": archivo.pk, "sha256": archivo.sha256, "altas": 1, "actualizaciones": 1,
        })
        self.assertEqual(eventos.get(accion=auditoria.CREAR).valor_nuevo["archivo_origen_id"], archivo.pk)

    def test_confirmar_exige_csrf(self):
        archivo = self.subir(LOTE_VALIDO).context["archivo_pendiente"]
        cliente = Client(enforce_csrf_checks=True)
        iniciar_sesion(cliente, self.usuario)
        self.assertEqual(self.confirmar(archivo.pk, client=cliente).status_code, 403)
        self.assertFalse(CalificacionTributaria.objects.exists())

    def test_confirmar_solo_por_post(self):
        self.assertEqual(self.client.get(reverse("carga_confirmar")).status_code, 405)


class MercadoLargoTests(CargaMasivaBase):
    """N1: la carga usa la misma regla de mercado que el formulario (hasta 50 caracteres)."""

    def test_carga_actualiza_calificacion_creada_a_mano_con_mercado_santiago(self):
        respuesta = self.client.post(reverse("calificacion_nueva"), {
            "ejercicio": "2025", "mercado": "Santiago", "instrumento": "FALABELLA", "secuencia": "1",
            "origen": "CORREDOR", "estado": "DECLARADO", "rut_inversionista": "22.222.222-2",
            "corredora": self.corredora.pk, "factor_8": "0.15", "factor_9": "0.08",
        })
        self.assertEqual(respuesta.status_code, 302)
        manual = CalificacionTributaria.objects.get()
        self.assertEqual(manual.mercado, "Santiago")

        lote = (ENCABEZADO + "2025;Santiago;FALABELLA;1;11.111.111-1;A;0,25;0,5\n").encode()
        previa = self.subir(lote)
        self.assertContains(previa, "altas 0, actualizaciones 1")
        respuesta, archivo = self.subir_y_confirmar(lote)
        self.assertContains(respuesta, "Carga completada. Altas: 0. Actualizaciones: 1.")

        self.assertEqual(CalificacionTributaria.objects.count(), 1)
        manual.refresh_from_db()
        self.assertEqual(manual.rut_inversionista, "11111111-1")
        self.assertEqual(manual.estado, "DECLARADO")
        self.assertEqual(manual.archivo_origen_id, archivo.pk)
        self.assertEqual(
            dict(manual.factores.values_list("numero_factor", "valor")),
            {8: Decimal("0.25"), 9: Decimal("0.5")},
        )

    def test_mercado_de_50_caracteres_se_acepta_y_de_51_se_rechaza(self):
        aceptado = (ENCABEZADO + f"2025;{'M' * 50};INST-A;1;11111111-1;A;0.1;0.1\n").encode()
        self.assertContains(self.subir(aceptado), "altas 1, actualizaciones 0")
        rechazado = (ENCABEZADO + f"2025;{'M' * 51};INST-A;1;11111111-1;A;0.1;0.1\n").encode()
        self.assertContains(
            self.subir(rechazado),
            "Formato de dato inválido en la fila 2, columna 2 (Mercado): se permiten hasta 50 caracteres",
        )

    def test_mercado_vacio_o_solo_espacios_se_rechaza(self):
        lote = (ENCABEZADO + "2025;   ;INST-A;1;11111111-1;A;0.1;0.1\n").encode()
        self.assertContains(
            self.subir(lote),
            "Formato de dato inválido en la fila 2, columna 2 (Mercado): dato obligatorio para importar",
        )


class LoteInvalidoTests(CargaMasivaBase):
    def test_fila_invalida_en_prevalidacion_no_habilita_la_carga(self):
        casos = (
            (ENCABEZADO + "2025;ACN;INST-A;1;11111111-1;A;texto;0.1\n", "Formato de dato inválido en la fila 2, columna 7 (Factor 8): se espera un número decimal"),
            (ENCABEZADO + "2025;ACN;INST-A;1;11111111-1;A;0.6;0.6\n", "La suma de los factores tributarios del 8 al 16 no puede exceder el 100% (1.00)"),
            (ENCABEZADO + "2025;ACN;INST-A;1;11111111-2;A;0.1;0.1\n", "Formato de dato inválido en la fila 2, columna 5 (RUT inversionista): RUT inválido"),
            (ENCABEZADO + "2025;;INST-A;1;11111111-1;A;0.1;0.1\n", "Formato de dato inválido en la fila 2, columna 2 (Mercado): dato obligatorio para importar"),
            (
                ENCABEZADO + "2025;ACN;INST-A;1;11111111-1;A;0.1;0.1\n2025;ACN;INST-A;1;11111111-1;A;0.1;0.1\n",
                "La clave de negocio se repite en el archivo (ya aparece en la línea 2).",
            ),
            ("Ejercicio;Factor 8\n2025;0.1\n", "Faltan columnas obligatorias para importar"),
        )
        for contenido, mensaje in casos:
            with self.subTest(mensaje=mensaje):
                respuesta = self.subir(contenido.encode())
                self.assertContains(respuesta, mensaje)
                self.assertNotContains(respuesta, "Confirmar carga")
                self.assertNotIn("archivo_pendiente", respuesta.context)
        self.assertFalse(ArchivoImportacion.objects.exists())
        self.assertFalse(CalificacionTributaria.objects.exists())
        self.guardar_archivo.assert_not_called()

    def preparar_pendiente(self, contenido):
        """Simula un archivo PENDIENTE cuyo contenido almacenado es inválido."""
        sha256 = importacion.calcular_sha256(contenido)
        ruta = self.almacen.guardar(contenido, f"{self.corredora.pk}/2026-12-05/{sha256}.csv")
        return ArchivoImportacion.objects.create(
            corredora=self.corredora, ruta_storage=ruta, sha256=sha256, estado="PENDIENTE",
        )

    def test_confirmacion_revalida_y_una_fila_invalida_no_guarda_ninguna(self):
        casos = (
            (ENCABEZADO + "2025;ACN;INST-A;1;11111111-1;A;0.1;0.1\n2025;ACN;INST-B;2;11111111-1;A;abc;0.1\n",
             "Formato de dato inválido en la fila 3, columna 7 (Factor 8): se espera un número decimal"),
            (ENCABEZADO + "2025;ACN;INST-A;1;11111111-1;A;0.1;0.1\n2025;ACN;INST-B;2;11111111-1;A;0.7;0.7\n",
             "Línea 3: La suma de los factores tributarios del 8 al 16 no puede exceder el 100% (1.00)"),
        )
        for contenido, linea_reporte in casos:
            with self.subTest(linea_reporte=linea_reporte):
                archivo = self.preparar_pendiente(contenido.encode())
                respuesta = self.confirmar(archivo.pk)
                self.assertContains(respuesta, "El lote tiene errores. No se importó ninguna fila.")
                self.assertIn(linea_reporte, "\n".join(respuesta.context["importacion"].analisis.lineas_reporte()))
                archivo.refresh_from_db()
                self.assertEqual(archivo.estado, "FALLIDO")
                self.assertEqual(archivo.reporte_errores["cantidad_errores"], 1)
                self.assertEqual(archivo.reporte_errores["errores"][0]["linea"], 3)
        self.assertFalse(CalificacionTributaria.objects.exists())
        self.assertFalse(BitacoraAuditoria.objects.exists())

    def test_error_de_guardar_con_factores_revierte_las_filas_ya_guardadas(self):
        # Se desactiva la revisión previa para comprobar que la regla de
        # guardar_con_factores, dentro de la transacción, revierte la fila 2.
        contenido = (
            ENCABEZADO + "2025;ACN;INST-A;1;11111111-1;A;0.1;0.1\n2025;ACN;INST-B;2;11111111-1;A;0.7;0.7\n"
        ).encode()
        archivo = self.preparar_pendiente(contenido)
        with mock.patch.object(importacion, "validar_factores"):
            respuesta = self.confirmar(archivo.pk)
        self.assertContains(respuesta, "No se importó ninguna fila.")
        self.assertContains(respuesta, "La suma de los factores tributarios del 8 al 16 no puede exceder el 100% (1.00)")
        self.assertFalse(CalificacionTributaria.objects.exists())
        self.assertFalse(FactorCalificacion.objects.exists())
        self.assertFalse(BitacoraAuditoria.objects.exists())
        archivo.refresh_from_db()
        self.assertEqual(archivo.estado, "FALLIDO")
        self.assertEqual(archivo.reporte_errores["errores"][0]["linea"], 3)

    def test_cambio_en_la_base_entre_prevalidar_y_confirmar_revierte_todo(self):
        # Al prevalidar, INST-A no existe; antes de confirmar se registra con
        # factor 9 = 0,6. El lote solo trae el factor 8 = 0,5 para INST-A, por
        # lo que la suma final (1,1) se detecta al confirmar.
        contenido = (
            "Ejercicio;Mercado;Instrumento;Secuencia;RUT inversionista;Factor 8\n"
            "2025;ACN;INST-B;2;11111111-1;0,1\n"
            "2025;ACN;INST-A;1;11111111-1;0,5\n"
        ).encode()
        archivo = self.subir(contenido).context["archivo_pendiente"]
        existente = CalificacionTributaria(
            corredora=self.corredora, ejercicio=2025, mercado="ACN", instrumento="INST-A", secuencia=1,
            origen="CORREDOR", estado="PENDIENTE", rut_inversionista="22222222-2",
        )
        existente.guardar_con_factores({9: Decimal("0.6")}, usuario=self.usuario)
        eventos = BitacoraAuditoria.objects.count()

        respuesta = self.confirmar(archivo.pk)
        self.assertContains(respuesta, "No se importó ninguna fila.")
        self.assertContains(respuesta, "La suma de los factores tributarios del 8 al 16 no puede exceder el 100% (1.00)")
        self.assertEqual(list(CalificacionTributaria.objects.values_list("instrumento", flat=True)), ["INST-A"])
        existente.refresh_from_db()
        self.assertEqual(existente.rut_inversionista, "22222222-2")
        self.assertIsNone(existente.archivo_origen)
        self.assertEqual(BitacoraAuditoria.objects.count(), eventos)
        archivo.refresh_from_db()
        self.assertEqual(archivo.estado, "FALLIDO")
        self.assertEqual(archivo.reporte_errores["errores"][0]["linea"], 3)

    def test_contenido_almacenado_alterado_falla_sin_importar(self):
        archivo = self.subir(LOTE_VALIDO).context["archivo_pendiente"]
        self.almacen.archivos[archivo.ruta_storage] = LOTE_VALIDO + b"2025;ACN;INST-C;3;11111111-1;A;0.1;0.1\n"
        respuesta = self.confirmar(archivo.pk)
        self.assertContains(respuesta, "no coincide con el archivo prevalidado")
        archivo.refresh_from_db()
        self.assertEqual(archivo.estado, "FALLIDO")
        self.assertFalse(CalificacionTributaria.objects.exists())


class CorredoraDelLoteTests(CargaMasivaBase):
    def setUp(self):
        super().setUp()
        self.otra = Corredora.objects.create(rut="77000000-0", razon_social="Corredora B", mercado="Lima")

    def test_corredora_es_la_del_usuario_aunque_se_envie_otra(self):
        respuesta = self.subir(LOTE_VALIDO, corredora=self.otra.pk, corredora_id=self.otra.pk)
        archivo = respuesta.context["archivo_pendiente"]
        self.assertEqual(archivo.corredora, self.corredora)
        self.confirmar(archivo.pk, corredora=self.otra.pk, corredora_id=self.otra.pk)
        self.assertEqual(
            set(CalificacionTributaria.objects.values_list("corredora_id", flat=True)), {self.corredora.pk},
        )

    def test_columna_corredora_en_el_archivo_se_rechaza(self):
        contenido = ("Corredora;" + ENCABEZADO + "77000000-0;2025;ACN;INST-A;1;11111111-1;A;0.1;0.1\n").encode()
        respuesta = self.subir(contenido)
        self.assertContains(respuesta, "Campo fuera del esquema de referencia")
        self.assertNotIn("archivo_pendiente", respuesta.context)
        self.assertFalse(ArchivoImportacion.objects.exists())

    def test_admin_carga_para_su_propia_corredora(self):
        admin = crear_usuario("ADMIN", corredora=self.otra)
        cliente = Client()
        iniciar_sesion(cliente, admin)
        archivo = self.subir(LOTE_VALIDO, client=cliente).context["archivo_pendiente"]
        self.assertEqual(archivo.corredora, self.otra)
        self.assertContains(self.confirmar(archivo.pk, client=cliente), "Carga completada.")
        self.assertEqual(
            set(CalificacionTributaria.objects.values_list("corredora_id", flat=True)), {self.otra.pk},
        )

    def test_usuario_de_otra_corredora_no_puede_confirmar(self):
        archivo = self.subir(LOTE_VALIDO).context["archivo_pendiente"]
        analista_b = crear_usuario("ANALISTA", corredora=self.otra)
        cliente_b = Client()
        iniciar_sesion(cliente_b, analista_b)
        with self.assertLogs("cargas.views", "WARNING"):
            respuesta = self.confirmar(archivo.pk, client=cliente_b)
        self.assertEqual(respuesta.status_code, 404)
        archivo.refresh_from_db()
        self.assertEqual(archivo.estado, "PENDIENTE")
        self.assertFalse(CalificacionTributaria.objects.exists())
        self.leer_archivo.assert_not_called()

    def test_id_invalido_responde_404(self):
        self.assertEqual(self.confirmar("abc").status_code, 404)


class ArchivoRepetidoTests(CargaMasivaBase):
    def test_archivo_ya_cargado_no_se_reimporta(self):
        respuesta, archivo = self.subir_y_confirmar(LOTE_VALIDO)
        self.assertContains(respuesta, "Carga completada.")
        eventos = BitacoraAuditoria.objects.count()

        respuesta = self.subir(LOTE_VALIDO)
        self.assertContains(respuesta, "Este archivo ya fue cargado.")
        self.assertNotContains(respuesta, "Confirmar carga")
        self.assertEqual(ArchivoImportacion.objects.count(), 1)

        # Reenviar la confirmación del mismo archivo tampoco reimporta.
        self.assertContains(self.confirmar(archivo.pk), "Este archivo ya fue cargado.")
        self.assertEqual(BitacoraAuditoria.objects.count(), eventos)
        self.assertEqual(CalificacionTributaria.objects.count(), 2)

    def test_prevalidar_dos_veces_reutiliza_el_pendiente(self):
        primero = self.subir(LOTE_VALIDO).context["archivo_pendiente"]
        segundo = self.subir(LOTE_VALIDO).context["archivo_pendiente"]
        self.assertEqual(primero.pk, segundo.pk)
        self.guardar_archivo.assert_called_once()


class FallosTests(CargaMasivaBase):
    def test_fallo_de_bitacora_revierte_el_lote(self):
        self.crear_existente()
        archivo = self.subir(LOTE_VALIDO).context["archivo_pendiente"]
        eventos = BitacoraAuditoria.objects.count()
        original = auditoria.registrar_evento

        def falla_en_resumen(usuario, accion, *args, **kwargs):
            if accion == auditoria.CARGA_MASIVA:
                raise DatabaseError("caída")
            return original(usuario, accion, *args, **kwargs)

        for efecto in (falla_en_resumen, DatabaseError("caída")):
            with self.subTest(efecto=efecto):
                with mock.patch.object(auditoria, "registrar_evento", side_effect=efecto), \
                        self.assertLogs("cargas.views", "ERROR"):
                    respuesta = self.confirmar(archivo.pk)
                self.assertContains(respuesta, "Error de Auditoría: No se puede completar la modificación sin registrar en la bitácora")
                self.assertEqual(CalificacionTributaria.objects.count(), 1)
                self.assertEqual(CalificacionTributaria.objects.get().rut_inversionista, "22222222-2")
                self.assertEqual(BitacoraAuditoria.objects.count(), eventos)
                archivo.refresh_from_db()
                self.assertEqual(archivo.estado, "PENDIENTE")

    def test_fallo_de_storage_no_guarda_nada(self):
        self.guardar_archivo.side_effect = almacenamiento.ErrorAlmacenamiento(almacenamiento.MENSAJE_FALLO)
        respuesta = self.subir(LOTE_VALIDO)
        self.assertContains(respuesta, "No se pudo guardar el archivo en el almacenamiento.")
        self.assertNotContains(respuesta, "Confirmar carga")
        self.assertFalse(ArchivoImportacion.objects.exists())
        self.assertFalse(CalificacionTributaria.objects.exists())

    def test_fallo_al_leer_el_storage_no_importa(self):
        archivo = self.subir(LOTE_VALIDO).context["archivo_pendiente"]
        self.leer_archivo.side_effect = almacenamiento.ErrorAlmacenamiento(almacenamiento.MENSAJE_FALLO_LECTURA)
        self.assertContains(self.confirmar(archivo.pk), "No se pudo leer el archivo desde el almacenamiento.")
        archivo.refresh_from_db()
        self.assertEqual(archivo.estado, "PENDIENTE")
        self.assertFalse(CalificacionTributaria.objects.exists())


@override_settings(DEBUG=False)
class AlmacenamientoSinConfigurarTests(TestCase):
    def test_sin_supabase_y_sin_debug_falla_con_mensaje_claro(self):
        with mock.patch.dict("os.environ", {"SUPABASE_URL": "", "SUPABASE_KEY": "", "SUPABASE_SERVICE_KEY": ""}):
            with self.assertRaisesMessage(almacenamiento.ErrorAlmacenamiento, "no está configurado"), \
                    self.assertLogs("cargas.almacenamiento", "ERROR"):
                almacenamiento.guardar_archivo(b"x", "1/2026-12-05/abc.csv")

    def test_vista_sin_supabase_no_guarda_nada(self):
        usuario = crear_usuario("ANALISTA")
        iniciar_sesion(self.client, usuario)
        with mock.patch.dict("os.environ", {"SUPABASE_URL": "", "SUPABASE_KEY": "", "SUPABASE_SERVICE_KEY": ""}), \
                self.assertLogs("cargas.almacenamiento", "ERROR"):
            respuesta = self.client.post(reverse("carga"), {"archivo": SimpleUploadedFile("lote.csv", LOTE_VALIDO)})
        self.assertContains(respuesta, almacenamiento.MENSAJE_SIN_CONFIGURAR)
        self.assertFalse(ArchivoImportacion.objects.exists())


class AlmacenamientoSupabaseTests(TestCase):
    @mock.patch.dict("os.environ", {
        "SUPABASE_URL": "https://ejemplo.supabase.co/", "SUPABASE_SERVICE_KEY": "servicio",
        "SUPABASE_BUCKET_CARGAS": "",
    })
    @mock.patch.object(almacenamiento, "urlopen")
    def test_sube_al_bucket_privado_con_la_clave_de_servicio(self, urlopen):
        ruta = almacenamiento.guardar_archivo(b"datos", "1/2026-12-05/abc.csv")
        self.assertEqual(ruta, "cargas-csv/1/2026-12-05/abc.csv")
        peticion = urlopen.call_args.args[0]
        self.assertEqual(
            peticion.full_url, "https://ejemplo.supabase.co/storage/v1/object/cargas-csv/1/2026-12-05/abc.csv",
        )
        self.assertEqual(peticion.get_method(), "POST")
        self.assertEqual(peticion.get_header("Authorization"), "Bearer servicio")
        self.assertEqual(peticion.data, b"datos")

        urlopen.return_value.__enter__.return_value.read.return_value = b"datos"
        self.assertEqual(almacenamiento.leer_archivo(ruta), b"datos")
        self.assertEqual(
            urlopen.call_args.args[0].full_url,
            "https://ejemplo.supabase.co/storage/v1/object/authenticated/cargas-csv/1/2026-12-05/abc.csv",
        )


class PermisosCargaTests(TestCase):
    def test_auditor_sin_acceso_a_carga_ni_confirmacion(self):
        auditor = crear_usuario("AUDITOR")
        iniciar_sesion(self.client, auditor)
        archivo = ArchivoImportacion.objects.create(
            corredora=auditor.corredora, ruta_storage="x", sha256="0" * 64, estado="PENDIENTE",
        )
        with self.assertLogs("calificaciones.permisos", "WARNING"):
            self.assertEqual(self.client.get(reverse("carga")).status_code, 403)
            self.assertEqual(self.client.post(reverse("carga_confirmar"), {"archivo_id": archivo.pk}).status_code, 403)
        archivo.refresh_from_db()
        self.assertEqual(archivo.estado, "PENDIENTE")
        self.assertTrue(
            BitacoraAuditoria.objects.filter(accion=auditoria.ACCESO_DENEGADO, valor_nuevo={"pagina": "carga_confirmar"})
            .exists()
        )

    def test_analista_ve_la_carga(self):
        iniciar_sesion(self.client, crear_usuario("ANALISTA"))
        self.assertContains(self.client.get(reverse("carga")), "Carga masiva de calificaciones")

    def test_corredor_sin_acceso_a_carga_ni_confirmacion(self):
        # Informe 6.2: el Corredor no importa CSV.
        corredor = crear_usuario("CORREDOR")
        iniciar_sesion(self.client, corredor)
        archivo = ArchivoImportacion.objects.create(
            corredora=corredor.corredora, ruta_storage="x", sha256="0" * 64, estado="PENDIENTE",
        )
        with self.assertLogs("calificaciones.permisos", "WARNING"):
            self.assertEqual(self.client.get(reverse("carga")).status_code, 403)
            self.assertEqual(
                self.client.post(reverse("carga"), {
                    "archivo": SimpleUploadedFile("lote.csv", LOTE_VALIDO, content_type="text/csv"),
                }).status_code,
                403,
            )
            self.assertEqual(self.client.post(reverse("carga_confirmar"), {"archivo_id": archivo.pk}).status_code, 403)
        archivo.refresh_from_db()
        self.assertEqual(archivo.estado, "PENDIENTE")
        self.assertFalse(ArchivoImportacion.objects.exclude(pk=archivo.pk).exists())
