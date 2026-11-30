from django.test import SimpleTestCase
from django.urls import reverse


class PortalDemostracionTests(SimpleTestCase):
    def test_navegacion_compartida_y_pagina_activa(self):
        rutas = ("inicio", "calificaciones", "carga", "declaraciones", "reportes")
        for activa in rutas:
            with self.subTest(activa=activa):
                respuesta = self.client.get(reverse(activa))
                self.assertEqual(respuesta.status_code, 200)
                self.assertTemplateUsed(respuesta, "portal/base.html")
                self.assertContains(respuesta, 'aria-current="page"', count=1)
                self.assertContains(respuesta, f'aria-current="page" href="{reverse(activa)}"')
                for destino in rutas:
                    self.assertContains(respuesta, f'href="{reverse(destino)}"')
                for pendiente in ("Ingreso y cálculo", "Alertas", "Bitácora"):
                    self.assertContains(respuesta, f"<span>{pendiente}</span><small>Pendiente</small>")

    def test_inicio_muestra_conteos_de_la_muestra_y_enlace_filtrado(self):
        respuesta = self.client.get("/")
        self.assertContains(respuesta, "Resumen operativo")
        self.assertContains(respuesta, "Datos ficticios de demostración")
        self.assertContains(respuesta, 'href="/calificaciones/?estado=en-revision"')
        self.assertEqual(respuesta.context["total"], 4)
        self.assertEqual(respuesta.context["en_revision"], 2)

    def test_consulta_muestra_tabla_y_combina_todos_los_filtros(self):
        ruta = reverse("calificaciones")
        respuesta = self.client.get(ruta)
        self.assertContains(respuesta, "Datos ficticios de demostración")
        self.assertContains(respuesta, "4 resultados")
        self.assertContains(respuesta, "<td>000102</td>", html=True)
        filtrada = self.client.get(ruta, {
            "ejercicio": "2025", "mercado": "Lima", "origen": "Corredor",
            "corredora": "Corredora Demo B", "estado": "en-revision",
        })
        self.assertContains(filtrada, "1 resultado")
        self.assertContains(filtrada, "FICTICIO-B")
        self.assertNotContains(filtrada, "FICTICIO-A")
        self.assertNotContains(filtrada, "FICTICIO-D")

    def test_consulta_distingue_filtros_sin_resultados_e_invalidos(self):
        ruta = reverse("calificaciones")
        sin_resultados = self.client.get(ruta, {"mercado": "Lima", "estado": "declarado"})
        self.assertContains(sin_resultados, "No hay calificaciones de demostración para estos filtros.")
        invalida = self.client.get(ruta, {"estado": "inventado"})
        self.assertContains(invalida, "Corrige los filtros indicados")
        self.assertNotContains(invalida, "FICTICIO")

    def test_inicio_y_consulta_solo_admiten_lectura(self):
        for destino in ("inicio", "calificaciones", "declaraciones", "reportes"):
            with self.subTest(destino=destino):
                self.assertEqual(self.client.post(reverse(destino)).status_code, 405)

    def test_declaraciones_y_reportes_muestran_su_muestra(self):
        declaraciones = self.client.get(reverse("declaraciones"))
        self.assertContains(declaraciones, "Datos ficticios de demostración")
        self.assertContains(declaraciones, "Corredora Demo C")
        self.assertContains(declaraciones, "Declarada")
        reportes = self.client.get(reverse("reportes"))
        self.assertContains(reportes, "Datos ficticios de demostración")
        self.assertContains(reportes, "Descargas recientes")
        self.assertContains(reportes, "Analista Demo")
