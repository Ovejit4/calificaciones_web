from django.urls import path
from django.views.generic import RedirectView

from cargas.views import prevalidar_carga


urlpatterns = [
    path("", RedirectView.as_view(pattern_name="carga")),
    path("carga/", prevalidar_carga, name="carga"),
]
