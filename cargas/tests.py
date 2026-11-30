from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, SimpleTestCase
from django.urls import reverse

from .csv_carga import LIMITE_BYTES


class PrevalidacionCSVTests(SimpleTestCase):
    def subir(self, contenido, nombre="prueba.csv"):
        return self.client.post(reverse("carga"), {
            "archivo": SimpleUploadedFile(nombre, contenido, content_type="text/csv"),
        })

    def test_formulario_y_redireccion(self):
        self.assertRedirects(self.client.get("/"), reverse("carga"))
        respuesta = self.client.get(reverse("carga"))
        self.assertContains(respuesta, 'enctype="multipart/form-data"')
        self.assertContains(respuesta, 'name="csrfmiddlewaretoken"')
        self.assertContains(respuesta, "esquema provisional")

    def test_post_exige_csrf(self):
        cliente = Client(enforce_csrf_checks=True)
        self.assertEqual(cliente.post(reverse("carga")).status_code, 403)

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
        archivo = lambda nombre: SimpleUploadedFile(nombre, b"Ejercicio")
        for archivos in ([], [archivo("a.csv"), archivo("b.csv")]):
            respuesta = self.client.post(reverse("carga"), {"archivo": archivos})
            self.assertContains(respuesta, "Selecciona un solo archivo CSV.")
