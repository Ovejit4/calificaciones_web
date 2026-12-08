from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from calificaciones.models import CalificacionTributaria, Corredora
from calificaciones.sesion_pruebas import crear_usuario, iniciar_sesion


class AccesoTests(TestCase):
    def test_acceso_muestra_formulario_de_ingreso(self):
        ruta = reverse("acceso")
        respuesta = self.client.get(ruta)
        self.assertTemplateUsed(respuesta, "portal/acceso.html")
        for texto in ("Ingresa a tu cuenta", "RUT", "Contraseña", "Ingresar"):
            self.assertContains(respuesta, texto)
        self.assertContains(respuesta, f'<form method="post" action="{reverse("ingresar")}">')
        self.assertContains(respuesta, 'name="csrfmiddlewaretoken"')
        for campo in ('name="rut"', 'name="contrasena"'):
            self.assertContains(respuesta, campo)
        # image1e: el rol sale del perfil; no hay selector de rol.
        self.assertNotContains(respuesta, 'name="rol"')
        self.assertNotContains(respuesta, "<option")
        self.assertNotContains(respuesta, "Ver demostración")
        self.assertNotIn(settings.SESSION_COOKIE_NAME, respuesta.cookies)
        self.assertEqual(self.client.head(ruta).status_code, 200)
        self.assertEqual(self.client.post(ruta).status_code, 405)

    def test_inicio_exige_sesion_y_acceso_redirige_si_ya_ingreso(self):
        self.assertRedirects(self.client.get(reverse("inicio")), reverse("acceso"))
        iniciar_sesion(self.client, crear_usuario("ADMIN"))
        self.assertRedirects(self.client.get(reverse("acceso")), reverse("inicio"))


class PortalDemostracionTests(TestCase):
    def setUp(self):
        iniciar_sesion(self.client, crear_usuario("ADMIN"))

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
                self.assertNotContains(respuesta, f'href="{reverse("acceso")}"')

    def crear_calificaciones(self):
        corredora_a = Corredora.objects.get(rut="76000000-0")
        corredora_b = Corredora.objects.create(rut="77000000-0", razon_social="Corredora B", mercado="Lima")
        base = {"rut_inversionista": "11111111-1", "origen": "CORREDOR"}
        CalificacionTributaria.objects.create(
            corredora=corredora_a, ejercicio=2025, mercado="Santiago", instrumento="INST-A",
            secuencia=101, estado="DECLARADO", **base,
        )
        CalificacionTributaria.objects.create(
            corredora=corredora_b, ejercicio=2025, mercado="Lima", instrumento="INST-B",
            secuencia=102, estado="EN_REVISION", **base,
        )
        CalificacionTributaria.objects.create(
            corredora=corredora_b, ejercicio=2024, mercado="Lima", instrumento="INST-D",
            secuencia=104, estado="EN_REVISION", **base,
        )
        return corredora_a, corredora_b

    def test_inicio_muestra_conteos_reales_y_enlace_filtrado(self):
        self.crear_calificaciones()
        respuesta = self.client.get("/")
        self.assertContains(respuesta, "Resumen operativo")
        self.assertNotContains(respuesta, "Datos ficticios de demostración")
        self.assertContains(respuesta, 'href="/calificaciones/?estado=EN_REVISION"')
        self.assertEqual(respuesta.context["total"], 3)
        self.assertEqual(respuesta.context["en_revision"], 2)

    def test_consulta_muestra_tabla_y_combina_todos_los_filtros(self):
        _, corredora_b = self.crear_calificaciones()
        ruta = reverse("calificaciones")
        respuesta = self.client.get(ruta)
        self.assertNotContains(respuesta, "Datos ficticios de demostración")
        self.assertContains(respuesta, "3 resultados")
        self.assertContains(respuesta, "<td>102</td>", html=True)
        filtrada = self.client.get(ruta, {
            "ejercicio": "2025", "mercado": "Lima", "origen": "CORREDOR",
            "corredora": str(corredora_b.pk), "estado": "EN_REVISION",
        })
        self.assertContains(filtrada, "1 resultado")
        self.assertContains(filtrada, "INST-B")
        self.assertNotContains(filtrada, "INST-A")
        self.assertNotContains(filtrada, "INST-D")

    def test_consulta_distingue_filtros_sin_resultados_e_invalidos(self):
        self.crear_calificaciones()
        ruta = reverse("calificaciones")
        sin_resultados = self.client.get(ruta, {"mercado": "Lima", "estado": "DECLARADO"})
        self.assertContains(sin_resultados, "No hay calificaciones para estos filtros.")
        invalida = self.client.get(ruta, {"estado": "inventado"})
        self.assertContains(invalida, "Corrige los filtros indicados")
        self.assertNotContains(invalida, "INST-")

    def test_inicio_y_consulta_solo_admiten_lectura(self):
        for destino in ("inicio", "calificaciones", "declaraciones", "reportes"):
            with self.subTest(destino=destino):
                self.assertEqual(self.client.post(reverse(destino)).status_code, 405)

    def test_declaraciones_y_reportes_muestran_datos_reales(self):
        self.crear_calificaciones()
        declaraciones = self.client.get(reverse("declaraciones"))
        self.assertNotContains(declaraciones, "Datos ficticios de demostración")
        # 3 grupos (ejercicio, corredora) x 3 tipos de declaración.
        self.assertContains(declaraciones, "9 declaraciones")
        self.assertContains(declaraciones, "Corredora B")
        self.assertContains(declaraciones, "Declarada")
        reportes = self.client.get(reverse("reportes"))
        self.assertNotContains(reportes, "Datos ficticios de demostración")
        self.assertContains(reportes, "Descargas recientes")
        self.assertContains(reportes, "No hay reportes generados")

    def test_declaraciones_combina_periodo_y_estado_y_permite_limpiarlos(self):
        self.crear_calificaciones()
        ruta = reverse("declaraciones")
        respuesta = self.client.get(ruta, {"periodo": "2025", "estado": "en-revision"})
        self.assertContains(respuesta, "3 declaraciones")
        self.assertContains(respuesta, "Corredora B")
        self.assertNotContains(respuesta, "Corredora de Prueba")
        self.assertContains(respuesta, f'href="{ruta}">Limpiar filtros</a>')

    def test_declaraciones_sin_datos_y_filtro_invalido(self):
        ruta = reverse("declaraciones")
        self.assertContains(self.client.get(ruta), "No existen declaraciones registradas")
        self.crear_calificaciones()
        invalido = self.client.get(ruta, {"estado": "inventado"})
        self.assertContains(invalido, "Corrige los filtros indicados")
        self.assertNotContains(invalido, "Corredora B</td>")
        periodo_inexistente = self.client.get(ruta, {"periodo": "2021"})
        self.assertContains(periodo_inexistente, "Corrige los filtros indicados")

    def test_navegacion_entre_declaracion_y_seleccion_de_reporte(self):
        self.crear_calificaciones()
        declaracion = self.client.get(reverse("declaraciones"), {"periodo": "2025", "estado": "en-revision"})
        ruta = reverse("reportes")
        self.assertContains(declaracion, f'href="{ruta}?tipo=DJ1922&amp;periodo=2025&amp;formato=CSV"')
        reporte = self.client.get(ruta, {"tipo": "DJ1922", "periodo": "2025", "formato": "CSV"})
        formulario = reporte.context["formulario"]
        self.assertEqual(
            (formulario["tipo"].value(), formulario["periodo"].value(), formulario["formato"].value()),
            ("DJ1922", "2025", "CSV"),
        )
        self.assertContains(reporte, '<option value="DJ1922" selected>')
        self.assertContains(reporte, ">Exportar</button>")

    def test_reportes_revisa_tipo_periodo_y_formato(self):
        self.crear_calificaciones()
        ruta = reverse("reportes")
        generar = reverse("reporte_generar")
        invalido = self.client.post(generar, {"tipo": "DJ1949", "periodo": "2025", "formato": "zip"})
        self.assertContains(invalido, "Corrige la selección de reporte, período, RUT o formato", status_code=400)
        sin_periodo = self.client.post(generar, {"tipo": "DJ1949", "periodo": "1999", "formato": "CSV"})
        self.assertContains(sin_periodo, "Corrige la selección de reporte, período, RUT o formato", status_code=400)
        # En la pantalla, una selección inválida del enlace solo no se preselecciona.
        self.assertEqual(self.client.get(ruta, {"formato": "zip"}).status_code, 200)

    def test_calculo_lista_calificaciones_reales(self):
        # Alertas usa datos reales (se prueba en calificaciones/tests_alertas.py).
        alertas = self.client.get(reverse("alertas"))
        self.assertNotContains(alertas, "Datos ficticios de demostración")
        self.assertContains(alertas, "No hay alertas para estos filtros.")
        self.assertEqual(self.client.post(reverse("alertas")).status_code, 405)
        self.crear_calificaciones()
        b = CalificacionTributaria.objects.get(instrumento="INST-B")
        calculo = self.client.get(reverse("calculo"), {"instrumento": "inst-b", "ejercicio": "2025"})
        self.assertNotContains(calculo, "Datos ficticios de demostración")
        self.assertContains(calculo, f'href="{reverse("calificacion_editar", args=[b.pk])}#montos"')
        self.assertContains(calculo, "pendiente de confirmación de NUAM (D-04)")
        self.assertNotContains(calculo, "INST-A")
        sin_coincidencia = self.client.get(reverse("calculo"), {"instrumento": "sin coincidencia"})
        self.assertContains(sin_coincidencia, "No hay calificaciones para estos filtros.")
        self.assertEqual(self.client.post(reverse("calculo")).status_code, 405)

    def test_respaldos_usa_datos_reales(self):
        # Las pruebas de respaldos están en calificaciones/tests_respaldos.py.
        ruta = reverse("respaldos")
        respuesta = self.client.get(ruta)
        self.assertNotContains(respuesta, "Datos ficticios de demostración")
        self.assertContains(respuesta, "No hay respaldos para estos filtros.")
        self.assertEqual(self.client.post(ruta).status_code, 405)


class TemaVisualTests(TestCase):
    """Modo oscuro y planilla de montos y factores (solo interfaz)."""

    def assert_tiene_tema(self, respuesta):
        contenido = respuesta.content.decode()
        self.assertContains(respuesta, 'class="boton-tema"')
        self.assertContains(respuesta, "data-boton-tema")
        self.assertContains(respuesta, 'aria-pressed="false"')
        self.assertContains(respuesta, "Activar modo oscuro")
        self.assertContains(respuesta, '<script id="tema-inicial">')
        self.assertContains(respuesta, "nuam-tema")
        self.assertContains(respuesta, "prefers-color-scheme: dark")
        self.assertContains(respuesta, "portal/tema.js")
        # El script en línea fija el tema antes de cargar las hojas de estilo.
        self.assertLess(contenido.index('id="tema-inicial"'), contenido.index('rel="stylesheet"'))
        # Bootstrap vendorizado primero; el tema lo sobrescribe y base.css va al final.
        self.assertLess(contenido.index("vendor/bootstrap/bootstrap.min.css"), contenido.index("portal/tema.css"))
        self.assertLess(contenido.index("portal/tema.css"), contenido.index("portal/base.css"))

    def test_base_incluye_boton_y_script_de_tema(self):
        iniciar_sesion(self.client, crear_usuario("ADMIN"))
        respuesta = self.client.get(reverse("inicio"))
        self.assertTemplateUsed(respuesta, "portal/base.html")
        self.assert_tiene_tema(respuesta)
        self.assertContains(respuesta, "Vista global: todos los corredores")
        self.assertContains(respuesta, "Sesión activa · caduca a los 15 min sin uso")
        self.assertContains(respuesta, "DJ 1949 / DJ 1922 · Certificado 70")

    def test_corredor_ve_su_corredora_en_la_barra_superior(self):
        usuario = crear_usuario("CORREDOR")
        iniciar_sesion(self.client, usuario)
        respuesta = self.client.get(reverse("inicio"))
        self.assertContains(respuesta, f"Corredora: {usuario.corredora}")
        self.assertNotContains(respuesta, "Vista global")

    def test_acceso_incluye_boton_y_script_de_tema(self):
        respuesta = self.client.get(reverse("acceso"))
        self.assert_tiene_tema(respuesta)
        self.assertContains(respuesta, "Tu sesión se cierra tras 15 minutos sin actividad")

    def test_paginas_de_error_incluyen_tema(self):
        iniciar_sesion(self.client, crear_usuario("ADMIN"))
        respuesta = self.client.get("/no-existe/")
        self.assertEqual(respuesta.status_code, 404)
        self.assertContains(respuesta, "data-boton-tema", status_code=404)

    def test_filtro_de_estado_se_muestra_como_botones_segmentados(self):
        iniciar_sesion(self.client, crear_usuario("ADMIN"))
        respuesta = self.client.get(reverse("calificaciones"), {"estado": "EN_REVISION"})
        self.assertContains(respuesta, 'class="filtro-segmentado"')
        self.assertContains(respuesta, 'type="radio" name="estado" value="EN_REVISION" id="id_estado_2" checked class="btn-check"')
        self.assertContains(respuesta, 'type="radio" name="estado" value=""')
        self.assertContains(respuesta, '<label class="btn btn-segmento" for="id_estado_2">')

    def test_formulario_muestra_planilla_de_montos_y_factores(self):
        import re

        iniciar_sesion(self.client, crear_usuario("ADMIN"))
        respuesta = self.client.get(reverse("calificacion_nueva"))
        self.assertContains(respuesta, 'id="montos"')
        self.assertContains(respuesta, "portal/planilla.js")
        self.assertContains(respuesta, "Calcular factores")
        self.assertContains(respuesta, "data-limpiar-montos")
        contenido = respuesta.content.decode()
        tabla = re.search(r'<table class="planilla">(.*?)</table>', contenido, re.S)
        self.assertIsNotNone(tabla)
        tabla = tabla.group(1)
        montos = re.findall(r'<input[^>]*name="monto_(\d+)"', tabla)
        factores = re.findall(r'<input[^>]*name="factor_(\d+)"', tabla)
        self.assertEqual(montos, [str(n) for n in range(1, 30)])
        self.assertEqual(factores, [str(n) for n in range(8, 38)])
        self.assertEqual(len(re.findall(r"<tr[ >]", tabla.split("<tbody>")[1].split("</tbody>")[0])), 30)
        # Los factores 8 al 16 (los que entran en la suma) quedan marcados.
        self.assertEqual(tabla.count('<tr class="fila-suma">'), 9)
        # Monto n y factor n+7 en la misma fila; la fila del factor 37 no tiene monto.
        fila_monto_1 = re.search(r'<tr class="fila-suma">(.*?)</tr>', tabla, re.S).group(1)
        self.assertIn('name="monto_1"', fila_monto_1)
        self.assertIn('name="factor_8"', fila_monto_1)
        ultima = tabla.split("<tbody>")[1].split("</tbody>")[0].rsplit("<tr", 1)[1]
        self.assertIn('name="factor_37"', ultima)
        self.assertNotIn('name="monto_', ultima)
        self.assertIn("disabled", ultima)
        # Los campos generales siguen fuera de la planilla.
        self.assertNotIn('name="ejercicio"', tabla)
        self.assertContains(respuesta, 'name="ejercicio"')

    def test_planilla_marca_celdas_con_error_y_las_lista(self):
        iniciar_sesion(self.client, crear_usuario("ADMIN"))
        respuesta = self.client.post(reverse("calificacion_nueva"), {
            "accion": "guardar", "monto_12": "abc", "factor_9": "2",
        })
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "celda-error", count=2)
        self.assertContains(respuesta, 'id="error-monto_12">Monto 12:')
        self.assertContains(respuesta, 'id="error-factor_9">Factor 9:')
        self.assertContains(respuesta, 'aria-describedby="error-monto_12"')
        self.assertContains(respuesta, 'aria-invalid="true"')

    def test_corredor_no_ve_calcular_pero_si_la_planilla(self):
        iniciar_sesion(self.client, crear_usuario("CORREDOR"))
        respuesta = self.client.get(reverse("calificacion_nueva"))
        self.assertContains(respuesta, '<table class="planilla">')
        self.assertNotContains(respuesta, 'value="calcular"')
        self.assertContains(respuesta, "Limpiar montos")


class BootstrapTests(TestCase):
    """Bootstrap 5.3 vendorizado, modo oscuro nativo, menú offcanvas y contadores."""

    def test_base_carga_bootstrap_vendorizado_y_tema_despues(self):
        iniciar_sesion(self.client, crear_usuario("ADMIN"))
        respuesta = self.client.get(reverse("inicio"))
        contenido = respuesta.content.decode()
        css = contenido.index('href="/static/vendor/bootstrap/bootstrap.min.css?v=')
        js = contenido.index('src="/static/vendor/bootstrap/bootstrap.bundle.min.js?v=')
        self.assertLess(css, contenido.index('href="/static/portal/tema.css?v='))
        self.assertLess(contenido.index("portal/tema.css"), contenido.index("portal/base.css"))
        self.assertGreater(js, contenido.index('id="contenido"'))
        # Sin CDN en tiempo de ejecución (solo la fuente viene de Google Fonts).
        self.assertNotIn("cdn.jsdelivr", contenido)
        self.assertNotIn("bootstrapcdn", contenido)

    def test_archivos_de_bootstrap_vendorizados_son_los_oficiales(self):
        from pathlib import Path

        carpeta = Path(__file__).resolve().parent / "static" / "vendor" / "bootstrap"
        css = (carpeta / "bootstrap.min.css").read_text(encoding="utf-8")
        js = (carpeta / "bootstrap.bundle.min.js").read_text(encoding="utf-8")
        self.assertIn("Bootstrap  v5.3.9", css[:200])
        self.assertIn("Bootstrap v5.3.9", js[:200])
        self.assertIn("5.3.9", (carpeta / "README.md").read_text(encoding="utf-8"))

    def test_tema_usa_data_bs_theme(self):
        for ruta, rol in ((reverse("acceso"), None), (reverse("inicio"), "ADMIN")):
            with self.subTest(ruta=ruta):
                if rol:
                    iniciar_sesion(self.client, crear_usuario(rol))
                contenido = self.client.get(ruta).content.decode()
                script = contenido.split('<script id="tema-inicial">', 1)[1].split("</script>", 1)[0]
                self.assertIn('setAttribute("data-bs-theme"', script)
                self.assertIn('"dark"', script)
                self.assertIn('"light"', script)
                self.assertIn("nuam-tema", script)
                self.assertNotIn("data-tema", contenido)
        from pathlib import Path

        tema_js = (Path(__file__).resolve().parent / "static" / "portal" / "tema.js").read_text(encoding="utf-8")
        self.assertIn("data-bs-theme", tema_js)
        self.assertIn('"nuam-tema"', tema_js)
        tema_css = (Path(__file__).resolve().parent / "static" / "portal" / "tema.css").read_text(encoding="utf-8")
        self.assertIn("[data-bs-theme=dark]", tema_css)
        self.assertNotIn("data-tema", tema_css)

    def test_menu_lateral_es_offcanvas_con_boton_hamburguesa(self):
        iniciar_sesion(self.client, crear_usuario("ADMIN"))
        respuesta = self.client.get(reverse("calificaciones"))
        self.assertContains(respuesta, 'class="sidebar offcanvas-lg offcanvas-start"', count=1)
        self.assertContains(respuesta, 'id="menu-lateral"', count=1)
        self.assertContains(
            respuesta,
            'data-bs-toggle="offcanvas" data-bs-target="#menu-lateral" aria-controls="menu-lateral" aria-label="Abrir menú"',
        )
        self.assertContains(respuesta, 'data-bs-dismiss="offcanvas"')
        # Un solo menú: la opción activa aparece una vez.
        self.assertContains(respuesta, 'aria-current="page"', count=1)

    def crear_datos(self):
        from calificaciones.models import Alerta

        propia = Corredora.objects.get(rut="76000000-0")
        otra = Corredora.objects.create(rut="77000000-0", razon_social="Corredora B", mercado="Lima")
        base = {
            "rut_inversionista": "11111111-1", "origen": "CORREDOR", "ejercicio": 2025, "mercado": "Santiago",
            "estado": "PENDIENTE",
        }
        a1 = CalificacionTributaria.objects.create(corredora=propia, instrumento="A1", secuencia=1, **base)
        CalificacionTributaria.objects.create(corredora=propia, instrumento="A2", secuencia=2, **base)
        b1 = CalificacionTributaria.objects.create(corredora=otra, instrumento="B1", secuencia=3, **base)
        alerta = {"numero_factor": 8, "valor_anterior": "0.1", "valor_actual": "0.2", "desviacion": "1"}
        Alerta.objects.create(calificacion=a1, **alerta)
        Alerta.objects.create(calificacion=b1, **alerta)
        Alerta.objects.create(calificacion=b1, estado="VALIDADA", **dict(alerta, numero_factor=9))

    def contador(self, contenido, texto):
        import re

        enlace = re.search(r'<a class="nav-item[^"]*"[^>]*>\s*<span>' + texto + r"</span>(.*?)</a>", contenido, re.S)
        self.assertIsNotNone(enlace, texto)
        numero = re.search(r'class="badge rounded-pill contador">(?:<span class="visually-hidden">[^<]*</span>)?(\d[\d.]*)', enlace.group(1))
        return numero.group(1) if numero else None

    def test_contadores_del_menu_respetan_el_ambito_del_corredor(self):
        corredor = crear_usuario("CORREDOR")
        self.crear_datos()
        iniciar_sesion(self.client, corredor)
        contenido = self.client.get(reverse("inicio")).content.decode()
        # Solo las 2 calificaciones de su corredora, no la de Corredora B.
        self.assertEqual(self.contador(contenido, "Calificaciones"), "2")
        # El Corredor no ve Alertas: no hay enlace ni contador.
        self.assertNotIn(f'href="{reverse("alertas")}"', contenido)

    def test_contadores_del_menu_globales_y_solo_alertas_abiertas(self):
        analista = crear_usuario("ANALISTA")
        self.crear_datos()
        iniciar_sesion(self.client, analista)
        contenido = self.client.get(reverse("calificaciones")).content.decode()
        self.assertEqual(self.contador(contenido, "Calificaciones"), "3")
        # Dos ABIERTAS; la VALIDADA no cuenta.
        self.assertEqual(self.contador(contenido, "Alertas"), "2")

    def test_sin_alertas_abiertas_no_hay_contador(self):
        iniciar_sesion(self.client, crear_usuario("ADMIN"))
        contenido = self.client.get(reverse("inicio")).content.decode()
        self.assertIsNone(self.contador(contenido, "Alertas"))
        self.assertEqual(self.contador(contenido, "Calificaciones"), "0")

    def test_pie_del_menu_muestra_rol_rut_y_cerrar_sesion(self):
        admin = crear_usuario("ADMIN")
        iniciar_sesion(self.client, admin)
        respuesta = self.client.get(reverse("inicio"))
        self.assertContains(respuesta, "Acceso total")
        self.assertContains(respuesta, "RUT 10.000.001-K")
        self.assertContains(respuesta, '<button class="side-logout" type="submit">Cerrar sesión</button>')


class AdaptacionesBackendTests(TestCase):
    """Acceso con RUT, 403 con mensaje, factores de solo lectura y mensaje de suma."""

    def test_acceso_muestra_rut_cuando_el_backend_lo_declara(self):
        from unittest import mock

        from calificaciones import acceso

        with mock.patch.object(acceso, "CAMPO_ACCESO", "rut", create=True):
            respuesta = self.client.get(reverse("acceso"))
        self.assertContains(respuesta, '<label class="form-label" for="rut">RUT</label>')
        self.assertContains(
            respuesta,
            'name="rut" type="text" inputmode="text" autocomplete="username" placeholder="12.345.678-5"',
        )
        self.assertContains(respuesta, 'name="correo" type="email"')
        # Botón "ojo" para mostrar la contraseña (oculto sin JavaScript).
        self.assertContains(respuesta, 'aria-controls="contrasena" aria-pressed="false" aria-label="Mostrar contraseña"')
        self.assertContains(respuesta, "portal/acceso.js")
        self.assertContains(respuesta, "Ingresa tu RUT o tu correo (basta uno; si escribes ambos, se usa el RUT).")

    def test_acceso_usa_correo_mientras_el_backend_no_lee_rut(self):
        from calificaciones import acceso

        respuesta = self.client.get(reverse("acceso"))
        campo = "rut" if getattr(acceso, "CAMPO_ACCESO", "correo") == "rut" else "correo"
        self.assertContains(respuesta, f'name="{campo}"')
        self.assertContains(respuesta, 'autocomplete="username"')

    def test_403_muestra_el_mensaje_de_la_excepcion(self):
        from django.core.exceptions import PermissionDenied
        from django.test import RequestFactory
        from django.views.defaults import permission_denied

        peticion = RequestFactory().get("/calificaciones/1/editar/")
        for mensaje in (
            "403 Prohibido: No tiene permisos para visualizar este registro",
            "403 Prohibido: Acción no autorizada para su rol",
        ):
            with self.subTest(mensaje=mensaje):
                respuesta = permission_denied(peticion, PermissionDenied(mensaje))
                self.assertEqual(respuesta.status_code, 403)
                contenido = respuesta.content.decode()
                self.assertIn(mensaje, contenido)
                self.assertIn('<h1 id="error-titulo" class="acceso-titulo">403 Prohibido</h1>', contenido)

    def test_403_sin_mensaje_usa_el_titulo_por_defecto(self):
        from django.core.exceptions import PermissionDenied
        from django.test import RequestFactory
        from django.views.defaults import permission_denied

        respuesta = permission_denied(RequestFactory().get("/"), PermissionDenied())
        self.assertIn("403 Prohibido", respuesta.content.decode())

    def test_factores_deshabilitados_se_muestran_de_solo_lectura(self):
        from django.template import Context, Template

        from calificaciones.forms import FormularioCalificacion

        formulario = FormularioCalificacion(usuario=crear_usuario("CORREDOR"))
        for numero in range(8, 38):
            formulario.fields[f"factor_{numero}"].disabled = True
        html = Template(
            "{% load planilla %}{% planilla formulario as hoja %}"
            "{% for fila in hoja.filas %}{% if fila.factor.deshabilitado %}<i>{{ fila.factor.widget }}</i>{% endif %}{% endfor %}"
        ).render(Context({"formulario": formulario}))
        self.assertEqual(html.count("<i>"), 30)
        self.assertEqual(html.count("disabled"), 30)

    def test_plantilla_marca_celdas_de_solo_lectura(self):
        from pathlib import Path

        carpeta = Path(__file__).resolve().parent
        plantilla = (carpeta / "templates" / "portal" / "calificacion_formulario.html").read_text(encoding="utf-8")
        self.assertIn("{% if fila.factor.deshabilitado %} celda-solo-lectura{% endif %}", plantilla)
        js = (carpeta / "static" / "portal" / "planilla.js").read_text(encoding="utf-8")
        self.assertIn("La suma de los factores tributarios del 8 al 16 no puede exceder el 100% (1.00)", js)
        # Pegado y navegación no escriben en celdas deshabilitadas ni de solo lectura.
        self.assertIn("!destino || destino.disabled || destino.readOnly", js)
        self.assertIn("destino && !destino.disabled && !destino.readOnly", js)

    def test_corredor_no_ve_carga_masiva_en_el_menu(self):
        from calificaciones.permisos import puede_ver

        iniciar_sesion(self.client, crear_usuario("CORREDOR"))
        respuesta = self.client.get(reverse("inicio"))
        if not puede_ver("CORREDOR", "carga"):
            self.assertNotContains(respuesta, "Carga masiva CSV")
            self.assertNotContains(respuesta, f'href="{reverse("carga")}"')


class ResumenTests(TestCase):
    """D1 (image1f): indicadores, aviso de respaldo y accesos rápidos por rol."""

    def setUp(self):
        from decimal import Decimal

        from calificaciones.models import Alerta

        self.admin = crear_usuario("ADMIN")
        propia = self.admin.corredora
        otra = Corredora.objects.create(rut="77000000-0", razon_social="Corredora B", mercado="Lima")
        base = {"rut_inversionista": "11111111-1", "origen": "CORREDOR", "ejercicio": 2025, "mercado": "Santiago"}
        a1 = CalificacionTributaria.objects.create(corredora=propia, instrumento="A1", secuencia=1, estado="EN_REVISION", **base)
        CalificacionTributaria.objects.create(corredora=propia, instrumento="A2", secuencia=2, estado="EN_REVISION", **base)
        b1 = CalificacionTributaria.objects.create(corredora=otra, instrumento="B1", secuencia=3, estado="EN_REVISION", **base)
        alerta = {"numero_factor": 8, "valor_anterior": Decimal("0.1"), "valor_actual": Decimal("0.2"), "desviacion": Decimal("1")}
        Alerta.objects.create(calificacion=a1, **alerta)
        Alerta.objects.create(calificacion=a1, **dict(alerta, numero_factor=9))
        Alerta.objects.create(calificacion=b1, **alerta)
        Alerta.objects.create(calificacion=b1, estado="VALIDADA", **dict(alerta, numero_factor=9))

    def contexto(self, usuario):
        iniciar_sesion(self.client, usuario)
        return self.client.get(reverse("inicio")).context

    def test_admin_ve_cuatro_indicadores_y_acciones(self):
        from django.utils import timezone

        from calificaciones.models import Respaldo

        crear_usuario("ANALISTA", is_active=False)
        crear_usuario("ANALISTA", bloqueado=True)
        crear_usuario("ANALISTA", bloqueado_hasta=timezone.now() + timezone.timedelta(minutes=5))
        Respaldo.objects.create(tipo="PROGRAMADO", estado="COMPLETADO", fecha=timezone.now() - timezone.timedelta(days=1))
        contexto = self.contexto(self.admin)
        metricas = {m["titulo"].split(" · ")[0]: m for m in contexto["metricas_resumen"]}
        self.assertEqual(metricas["Calificaciones registradas"]["valor"], 3)
        self.assertEqual(metricas["En revisión por anomalía"]["valor"], 2)
        self.assertEqual(metricas["En revisión por anomalía"]["url"], reverse("alertas"))
        self.assertEqual(metricas["Usuarios activos"]["valor"], 1)
        self.assertEqual(metricas["Último respaldo cifrado"]["titulo"], "Último respaldo cifrado · correcto")
        for metrica in contexto["metricas_resumen"]:
            self.assertTrue({"titulo", "valor", "detalle", "url"} <= set(metrica))
        self.assertIsNone(contexto["aviso_respaldo"])
        titulos = [accion["titulo"] for accion in contexto["acciones_resumen"]]
        self.assertEqual(titulos, [
            "Buscar y editar calificaciones", "Ingresar montos y calcular", "Importar archivo CSV",
            "Exportar reportes", "Asignar roles y permisos", "Revisar aislamiento por corredor",
            "Consultar la bitácora", "Restaurar un respaldo",
        ])
        self.assertTrue(all({"titulo", "descripcion", "url"} == set(a) for a in contexto["acciones_resumen"]))

    def test_aviso_si_el_ultimo_respaldo_fallo(self):
        from django.utils import timezone

        from calificaciones.models import Respaldo

        Respaldo.objects.create(tipo="PROGRAMADO", estado="COMPLETADO", fecha=timezone.now() - timezone.timedelta(days=1))
        Respaldo.objects.create(tipo="PROGRAMADO", estado="FALLIDO", soporte_notificado=True, fecha=timezone.now())
        contexto = self.contexto(self.admin)
        aviso = contexto["aviso_respaldo"]
        self.assertTrue(aviso["titulo"].startswith("Respaldo del ") and aviso["titulo"].endswith(" falló."))
        self.assertEqual(aviso["nivel"], "danger")
        self.assertIn("se avisó a soporte", aviso["mensaje"])
        pantalla = self.client.get(reverse("inicio"))
        self.assertContains(pantalla, "alert-danger")
        self.assertContains(pantalla, aviso["titulo"])
        self.assertEqual(aviso["url"], reverse("respaldos"))
        ultimo = [m for m in contexto["metricas_resumen"] if m["titulo"].startswith("Último respaldo")][0]
        self.assertEqual(ultimo["titulo"], "Último respaldo cifrado · falló · soporte notificado")

    def test_corredor_solo_ve_su_ambito_sin_usuarios_ni_respaldo(self):
        contexto = self.contexto(crear_usuario("CORREDOR"))
        titulos = [m["titulo"] for m in contexto["metricas_resumen"]]
        self.assertEqual(titulos, ["Calificaciones registradas", "En revisión por anomalía"])
        self.assertEqual([m["valor"] for m in contexto["metricas_resumen"]], [2, 1])
        self.assertEqual(
            contexto["metricas_resumen"][1]["url"], f"{reverse('calificaciones')}?estado=EN_REVISION",
        )
        self.assertIsNone(contexto["aviso_respaldo"])
        self.assertEqual(
            [a["titulo"] for a in contexto["acciones_resumen"]],
            ["Buscar y editar calificaciones", "Estado de declaraciones"],
        )

    def test_auditor_consulta_y_bitacora(self):
        contexto = self.contexto(crear_usuario("AUDITOR"))
        self.assertEqual(
            [a["titulo"] for a in contexto["acciones_resumen"]],
            ["Consultar calificaciones", "Exportar reportes", "Consultar la bitácora"],
        )
        self.assertEqual(len(contexto["metricas_resumen"]), 2)
