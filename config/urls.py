from django.urls import include, path

from config.salud import salud
from solicitudes.views import inicio

urlpatterns = [
    path("", inicio, name="inicio"),
    path("", include("cuentas.urls")),
    path("admin/", include("configuracion.urls")),
    path("salud/", salud, name="salud"),
]
