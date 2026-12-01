from django.urls import path

from cargas.views import prevalidar_carga
from portal.views import calificaciones, inicio


urlpatterns = [
    path("", inicio, name="inicio"),
    path("calificaciones/", calificaciones, name="calificaciones"),
    path("carga/", prevalidar_carga, name="carga"),
]
