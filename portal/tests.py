from django.test import SimpleTestCase
from django.urls import reverse


class AccesoDemostracionTests(SimpleTestCase):
    def test_acceso_muestra_credenciales_inhabilitadas(self):
        ruta = reverse("acceso")
        respuesta = self.client.get(ruta)
        self.assertTemplateUsed(respuesta, "portal/acceso.html")
        for texto in ("Ingresa a tu cuenta", "Pantalla de demostración", "RUT", "Contraseña", "Ingresar"):
            self.assertContains(respuesta, texto)
        self.assertContains(respuesta, " disabled ", count=3)
        self.assertNotContains(respuesta, "<form")
        self.assertFalse(respuesta.cookies)
        self.assertEqual(self.client.head(ruta).status_code, 200)
        self.assertEqual(self.client.post(ruta).status_code, 405)

    def test_acceso_enlaza_al_inicio_sin_crear_sesion(self):
        acceso = self.client.get(reverse("acceso"))
        self.assertContains(acceso, "Ver demostración")
        self.assertContains(acceso, f'href="{reverse("inicio")}"')
        inicio = self.client.get(reverse("inicio"))
        self.assertContains(inicio, "Resumen operativo")
        self.assertFalse(inicio.cookies)


class PortalDemostracionTests(SimpleTestCase):
    def test_navegacion_compartida_y_pagina_activa(self):
        rutas = (
            "inicio", "calificaciones", "carga", "declaraciones", "reportes", "usuarios", "corredoras",
            "calculo", "alertas", "bitacora", "respaldos",
        )
        for activa in rutas:
            with self.subTest(activa=activa):
                respuesta = self.client.get(reverse(activa))
                self.assertEqual(respuesta.status_code, 200)
                self.assertTemplateUsed(respuesta, "portal/base.html")
                self.assertContains(respuesta, 'aria-current="page"', count=1)
                self.assertContains(respuesta, f'aria-current="page" href="{reverse(activa)}"')
                for destino in rutas:
                    self.assertContains(respuesta, f'href="{reverse(destino)}"')
                self.assertContains(respuesta, f'href="{reverse("acceso")}"')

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

    def test_calculo_y_alertas_consultan_ejemplos_sin_calcular(self):
        alertas = self.client.get(reverse("alertas"), {"corredora": "Corredora Demo B", "instrumento": "ficticio"})
        self.assertContains(alertas, "AL-DEMO-02")
        self.assertNotContains(alertas, "AL-DEMO-01")
        self.assertContains(alertas, 'href="/calculo/?instrumento=FICTICIO-B"')
        calculo = self.client.get(reverse("calculo"), {"instrumento": "FICTICIO-B", "ejercicio": "2025"})
        self.assertContains(calculo, "Monto 29")
        self.assertContains(calculo, "aclarar 8–19 frente a 8–16")
        self.assertNotContains(calculo, "FICTICIO-A")
        self.assertContains(self.client.get(reverse("calculo"), {"instrumento": "sin coincidencia"}), "No hay ejemplos")

    def test_bitacora_filtra_fechas_inclusivas_accion_y_usuario(self):
        ruta = reverse("bitacora")
        resultado = self.client.get(ruta, {
            "desde": "2026-04-04", "hasta": "2026-04-04", "accion": "Carga masiva", "usuario": "usr-demo-02",
        })
        self.assertContains(resultado, "LOTE-DEMO-01")
        self.assertNotContains(resultado, "REG-DEMO-01")
        por_nombre = self.client.get(ruta, {"usuario": "angela", "accion": "Eliminar"})
        self.assertContains(por_nombre, "REG-DEMO-02")
        self.assertNotContains(por_nombre, "REG-DEMO-01")
        invertido = self.client.get(ruta, {"desde": "2026-04-05", "hasta": "2026-04-04"})
        self.assertContains(invertido, "La fecha final debe ser igual o posterior")
        self.assertNotContains(invertido, "LOTE-DEMO-01")

    def test_respaldos_filtra_estado_y_vistas_previas_son_solo_lectura(self):
        fallidos = self.client.get(reverse("respaldos"), {"estado": "Falló"})
        self.assertContains(fallidos, "04-04-2026")
        self.assertContains(fallidos, "<td>Reintentar</td>", html=True)
        self.assertNotContains(fallidos, "120 MB")
        for nombre in ("calculo", "alertas", "bitacora", "respaldos"):
            with self.subTest(nombre=nombre):
                ruta = reverse(nombre)
                self.assertContains(self.client.get(ruta), "Datos ficticios de demostración")
                self.assertEqual(self.client.post(ruta).status_code, 405)
