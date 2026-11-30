from django.test import SimpleTestCase
from django.urls import reverse


class PortalDemostracionTests(SimpleTestCase):
    def test_navegacion_compartida_y_pagina_activa(self):
        rutas = ("inicio", "calificaciones", "carga", "declaraciones", "reportes", "usuarios", "corredoras")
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

    def test_declaraciones_combina_periodo_y_estado_y_permite_limpiarlos(self):
        ruta = reverse("declaraciones")
        respuesta = self.client.get(ruta, {"periodo": "2025", "estado": "en-revision"})
        self.assertContains(respuesta, "1 declaración")
        self.assertContains(respuesta, "Corredora Demo B")
        self.assertNotContains(respuesta, "Corredora Demo C")
        self.assertContains(respuesta, f'href="{ruta}">Limpiar filtros</a>')
        self.assertContains(self.client.get(ruta), "5 declaraciones")

    def test_declaraciones_distingue_periodo_vacio_y_filtro_invalido(self):
        ruta = reverse("declaraciones")
        vacio = self.client.get(ruta, {"periodo": "2021"})
        self.assertContains(vacio, "No existen declaraciones de demostración")
        invalido = self.client.get(ruta, {"estado": "inventado"})
        self.assertContains(invalido, "Corrige los filtros indicados")
        self.assertNotContains(invalido, "Corredora Demo C")

    def test_navegacion_entre_declaracion_y_seleccion_de_reporte(self):
        declaracion = self.client.get(reverse("declaraciones"), {"periodo": "2025", "estado": "en-revision"})
        ruta = reverse("reportes")
        self.assertContains(declaracion, f'href="{ruta}?reporte=dj-1922&amp;periodo=2025&amp;formato=excel"')
        reporte = self.client.get(ruta, {"reporte": "dj-1922", "periodo": "2025", "formato": "excel"})
        self.assertContains(reporte, "DJ 1922 · 2025 · Excel")
        self.assertContains(reporte, "La muestra tiene 5 calificaciones")
        self.assertContains(reporte, 'href="/declaraciones/?periodo=2025"')
        self.assertContains(reporte, "pendientes de integración")

    def test_reportes_revisa_tipo_periodo_y_formato(self):
        ruta = reverse("reportes")
        periodo_vacio = self.client.get(ruta, {"reporte": "dj-1949", "periodo": "2021", "formato": "pdf"})
        self.assertContains(periodo_vacio, "DJ 1949 · 2021 · PDF")
        self.assertContains(periodo_vacio, "No existen registros tributarios consolidados de demostración")
        tipo_sin_datos = self.client.get(ruta, {"reporte": "certificado-70", "periodo": "2024", "formato": "pdf"})
        self.assertContains(tipo_sin_datos, "No existen registros tributarios consolidados de demostración")
        invalido = self.client.get(ruta, {"reporte": "dj-1949", "periodo": "2025", "formato": "zip"})
        self.assertContains(invalido, "Corrige la selección de reporte, período o formato")
        self.assertIsNone(invalido.context["seleccion"])

    def test_usuarios_busca_por_nombre_o_rut_y_combina_rol_y_estado(self):
        ruta = reverse("usuarios")
        self.assertContains(self.client.get(ruta, {"buscar": "angela"}), "Ángela Demo")
        bloqueado = self.client.get(ruta, {"buscar": "00000104x", "rol": "Corredor", "estado": "Bloqueado"})
        self.assertContains(bloqueado, "Diego Demo")
        self.assertContains(bloqueado, "Desbloquear (pendiente)")
        self.assertNotContains(bloqueado, "Ángela Demo")
        self.assertContains(self.client.get(ruta, {"buscar": "Diego", "estado": "Activo"}), "No hay usuarios")
        self.assertEqual(self.client.post(ruta).status_code, 405)

    def test_corredoras_busca_y_filtra_mercado(self):
        ruta = reverse("corredoras")
        resultado = self.client.get(ruta, {"buscar": "00.000.202-X", "mercado": "Lima"})
        self.assertContains(resultado, "Corredora Demo B")
        self.assertNotContains(resultado, "Corredora Demo C")
        self.assertContains(self.client.get(ruta, {"buscar": "demo c"}), "COR-DEMO-C")
        self.assertContains(self.client.get(ruta, {"buscar": "Demo B", "mercado": "Santiago"}), "No hay corredoras")
        self.assertEqual(self.client.post(ruta).status_code, 405)
