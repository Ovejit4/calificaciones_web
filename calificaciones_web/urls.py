from django.urls import path

from calificaciones.acceso import ingresar
from calificaciones.clave import definir_clave
from calificaciones.permisos import salir
from calificaciones.salud import salud
from calificaciones import vistas_admin, vistas_bitacora, vistas_reportes, vistas_respaldos
from calificaciones.vistas_mantenedor import (
    calificacion_editar, calificacion_eliminar, calificacion_nueva, calificacion_version, calificaciones,
)
from cargas.views import confirmar_carga, prevalidar_carga
from portal import operacion
from portal.views import acceso, declaraciones, inicio


urlpatterns = [
    path("", inicio, name="inicio"),
    path("acceso/", acceso, name="acceso"),
    path("calificaciones/", calificaciones, name="calificaciones"),
    path("calificaciones/nueva/", calificacion_nueva, name="calificacion_nueva"),
    path("calificaciones/<int:pk>/editar/", calificacion_editar, name="calificacion_editar"),
    path("calificaciones/<int:pk>/version/", calificacion_version, name="calificacion_version"),
    path("calificaciones/<int:pk>/eliminar/", calificacion_eliminar, name="calificacion_eliminar"),
    path("carga/", prevalidar_carga, name="carga"),
    path("carga/confirmar/", confirmar_carga, name="carga_confirmar"),
    path("declaraciones/", declaraciones, name="declaraciones"),
    path("reportes/", vistas_reportes.reportes_pantalla, name="reportes"),
    path("reportes/generar/", vistas_reportes.reporte_generar, name="reporte_generar"),
    path("reportes/<int:pk>/descargar/", vistas_reportes.reporte_descargar, name="reporte_descargar"),
    path("usuarios/", vistas_admin.usuarios, name="usuarios"),
    path("usuarios/nuevo/", vistas_admin.usuario_nuevo, name="usuario_nuevo"),
    path("usuarios/<int:pk>/editar/", vistas_admin.usuario_editar, name="usuario_editar"),
    path("usuarios/<int:pk>/accion/<slug:accion>/", vistas_admin.usuario_accion, name="usuario_accion"),
    path("corredoras/", vistas_admin.corredoras, name="corredoras"),
    path("corredoras/nueva/", vistas_admin.corredora_nueva, name="corredora_nueva"),
    path("corredoras/<int:pk>/editar/", vistas_admin.corredora_editar, name="corredora_editar"),
    path("corredoras/<int:pk>/eliminar/", vistas_admin.corredora_eliminar, name="corredora_eliminar"),
    path("calculo/", operacion.calculo, name="calculo"),
    path("alertas/", operacion.alertas, name="alertas"),
    path("alertas/<int:pk>/resolver/", operacion.alerta_resolver, name="alerta_resolver"),
    path("bitacora/", vistas_bitacora.bitacora, name="bitacora"),
    path("bitacora/exportar/", vistas_bitacora.bitacora_exportar, name="bitacora_exportar"),
    path("respaldos/", vistas_respaldos.respaldos_pantalla, name="respaldos"),
    path("respaldos/crear/", vistas_respaldos.respaldo_crear, name="respaldo_crear"),
    path("respaldos/<int:pk>/reintentar/", vistas_respaldos.respaldo_reintentar, name="respaldo_reintentar"),
    path("respaldos/restaurar/", vistas_respaldos.respaldo_restaurar, name="respaldo_restaurar"),
    path("respaldos/programado/", vistas_respaldos.respaldo_programado, name="respaldo_programado"),
    path("ingresar/", ingresar, name="ingresar"),
    path("salir/", salir, name="salir"),
    path("clave/", definir_clave, name="definir_clave"),
    path("salud/", salud, name="salud"),
]
