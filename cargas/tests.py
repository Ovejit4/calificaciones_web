from urllib.parse import unquote

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse

from calificaciones.sesion_pruebas import crear_usuario, iniciar_sesion

from .csv_carga import LIMITE_BYTES


class PrevalidacionCSVTests(TestCase):
    def setUp(self):
        self.usuario = crear_usuario("ANALISTA")
        iniciar_sesion(self.client, self.usuario)

    def subir(self, contenido, nombre="prueba.csv"):
        return self.client.post(reverse("carga"), {
            "archivo": SimpleUploadedFile(nombre, contenido, content_type="text/csv"),
        })

    def test_formulario_de_carga(self):
        respuesta = self.client.get(reverse("carga"))
        self.assertContains(respuesta, 'enctype="multipart/form-data"')
        self.assertContains(respuesta, 'name="csrfmiddlewaretoken"')
        self.assertContains(respuesta, "esquema provisional")

    def test_post_exige_csrf(self):
        cliente = Client(enforce_csrf_checks=True)
        iniciar_sesion(cliente, self.usuario)
        self.assertEqual(cliente.post(reverse("carga")).status_code, 403)

    def test_formulario_permite_carga_con_token_csrf(self):
        cliente = Client(enforce_csrf_checks=True)
        iniciar_sesion(cliente, self.usuario)
        cliente.get(reverse("carga"))
        respuesta = cliente.post(reverse("carga"), {
            "csrfmiddlewaretoken": cliente.cookies["csrftoken"].value,
            "archivo": SimpleUploadedFile("prueba.csv", b"Ejercicio,Factor 8\n2025,0.25\n"),
        })
        self.assertContains(respuesta, "La revisión de datos no detectó errores.")

    def test_reconoce_encabezados_con_bom_tildes_espacios_y_reordenados(self):
        contenido = " factor  37 ; NÚMERO DE DIVIDENDO ;Ejercicio\r\n0,25;12;2025\r\n"
        respuesta = self.subir(contenido.encode("utf-8-sig"))
        self.assertContains(respuesta, "coinciden con los campos de referencia")
        self.assertContains(respuesta, "Reconocido", count=3)

    def test_informa_encabezados_repetidos_vacios_y_fuera_del_esquema(self):
        respuesta = self.subir(b"Ejercicio, ejercicio ,,<script>alert(1)</script>\n")
        self.assertContains(respuesta, "Encabezado repetido")
        self.assertContains(respuesta, "Encabezado vacío")
        self.assertContains(respuesta, "Campo fuera del esquema de referencia")
        self.assertNotContains(respuesta, "<script>")

    def test_rechaza_encabezado_ausente_o_malformado(self):
        for contenido in (b"", b'"Ejercicio'):
            with self.subTest(contenido=contenido):
                respuesta = self.subir(contenido)
                self.assertTrue(respuesta.context["resultado"].tiene_errores)

    def test_limites_de_archivo(self):
        casos = (
            ("prueba.xlsx", b"Ejercicio", "extensión .csv"),
            ("prueba.csv", b"\xff", "codificado en UTF-8"),
            ("prueba.csv", b"x" * (LIMITE_BYTES + 1), "límite de 1 MiB"),
            ("prueba.csv", b"Ejercicio;Factor 8,Fecha", "mezcla coma y punto y coma"),
        )
        for nombre, contenido, mensaje in casos:
            with self.subTest(mensaje=mensaje):
                self.assertContains(self.subir(contenido, nombre), mensaje)

    def test_exige_un_solo_archivo(self):
        archivos_multiples = [
            SimpleUploadedFile(nombre, b"Ejercicio") for nombre in ("a.csv", "b.csv")
        ]
        for archivos in ([], archivos_multiples):
            respuesta = self.client.post(reverse("carga"), {"archivo": archivos})
            self.assertContains(respuesta, "Selecciona un solo archivo CSV.")

    def test_valida_precision_y_rango_individual_sin_aplicar_suma_de_factores(self):
        respuesta = self.subir(
            b"Ejercicio;Factor 8;Factor 16;Factor 19\n"
            b"2025;0,80000000;0.80000000;1\n"
            b"2026;-0.1;1.01;0.123456789\n"
        )
        resultado = respuesta.context["resultado"]
        self.assertEqual(resultado.filas_revisadas, 2)
        self.assertEqual(resultado.filas_con_errores, 1)
        self.assertEqual(
            [(error.linea, error.campo) for error in resultado.errores_filas],
            [(3, "Factor 8"), (3, "Factor 16"), (3, "Factor 19")],
        )
        self.assertContains(respuesta, "Formato de dato inválido en la fila 3, columna 2 (Factor 8): el factor debe estar entre 0 y 1")
        self.assertContains(respuesta, "Formato de dato inválido en la fila 3, columna 3 (Factor 16): el factor debe estar entre 0 y 1")
        self.assertContains(respuesta, "Formato de dato inválido en la fila 3, columna 4 (Factor 19): se permiten hasta ocho decimales")

    def test_tipos_y_anchura_de_filas_con_reporte_sin_valores(self):
        respuesta = self.subir(
            b"Ejercicio,Secuencia,Tipo sociedad,Factor 10\n"
            b"ABC,99999999999,Z,FICTICIO\n"
            b"2025,123\n"
            b",,,\n"
        )
        self.assertContains(respuesta, "Filas revisadas: 3. Filas con errores: 3.")
        self.assertContains(respuesta, 'download="reporte-prevalidacion.txt"')
        resultado = respuesta.context["resultado"]
        reporte = unquote(resultado.enlace_reporte)
        self.assertIn("Formato de dato inválido en la fila 2, columna 4 (Factor 10): se espera un número decimal", reporte)
        self.assertIn("Línea 3: Se esperaban 4 columnas y se encontraron 2.", reporte)
        self.assertIn("Línea 4: La fila no contiene datos.", reporte)
        self.assertNotIn("FICTICIO", reporte)
        self.assertIn("no-store", respuesta["Cache-Control"])

    def test_detecta_errores_despues_de_la_muestra_y_acota_el_reporte(self):
        respuesta = self.subir(b"Ejercicio\n" + 10 * b"2025\n" + 103 * b"invalido\n")
        resultado = respuesta.context["resultado"]
        self.assertEqual(len(resultado.filas), 10)
        self.assertEqual(resultado.filas_revisadas, 113)
        self.assertEqual(resultado.filas_con_errores, 103)
        self.assertEqual(len(resultado.errores_filas), 100)
        self.assertEqual(resultado.errores_filas[0].linea, 12)
        self.assertIn("Errores adicionales sin detalle: 3.", unquote(resultado.enlace_reporte))

    def test_indica_lineas_fisicas_y_detiene_lectura_de_un_registro_malformado(self):
        respuesta = self.subir(
            b'Instrumento,Factor 8\r\n"FICTICIO\r\nA",0.25\r\n\r\n"FICTICIO B\r\n'
        )
        self.assertEqual(respuesta.context["resultado"].filas[0].linea, 2)
        self.assertContains(respuesta, "comienza en la línea 5")

    def test_csv_con_encabezado_y_sin_filas(self):
        self.assertContains(self.subir(b"Ejercicio\n\n"), "no tiene filas de datos")

    def test_muestra_datos_escapados_de_filas_aprobadas(self):
        respuesta = self.subir(b"Instrumento\n<script>alert(1)</script>\n")
        self.assertContains(respuesta, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(respuesta, "<script>")
