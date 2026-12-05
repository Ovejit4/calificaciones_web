from django.urls import path

from calificaciones.acceso import ingresar
from calificaciones.permisos import salir
from calificaciones.vistas_mantenedor import (
    calificacion_editar, calificacion_eliminar, calificacion_nueva, calificaciones,
)
from cargas.views import confirmar_carga, prevalidar_carga
from portal import modulos, operacion
from portal.views import acceso, declaraciones, inicio, reportes


urlpatterns = [
    path("", inicio, name="inicio"),
    path("acceso/", acceso, name="acceso"),
    path("calificaciones/", calificaciones, name="calificaciones"),
    path("calificaciones/nueva/", calificacion_nueva, name="calificacion_nueva"),
    path("calificaciones/<int:pk>/editar/", calificacion_editar, name="calificacion_editar"),
    path("calificaciones/<int:pk>/eliminar/", calificacion_eliminar, name="calificacion_eliminar"),
    path("carga/", prevalidar_carga, name="carga"),
    path("carga/confirmar/", confirmar_carga, name="carga_confirmar"),
    path("declaraciones/", declaraciones, name="declaraciones"),
    path("reportes/", reportes, name="reportes"),
    path("usuarios/", modulos.usuarios, name="usuarios"),
    path("corredoras/", modulos.corredoras, name="corredoras"),
    path("calculo/", operacion.calculo, name="calculo"),
    path("alertas/", operacion.alertas, name="alertas"),
    path("bitacora/", operacion.bitacora, name="bitacora"),
    path("respaldos/", operacion.respaldos, name="respaldos"),
    path("ingresar/", ingresar, name="ingresar"),
    path("salir/", salir, name="salir"),
]
