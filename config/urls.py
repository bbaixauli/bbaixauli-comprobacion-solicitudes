from django.urls import include, path

from config.salud import salud

urlpatterns = [
    path("", include("solicitudes.urls")),
    path("", include("cuentas.urls")),
    path("admin/", include("configuracion.urls")),
    path("admin/", include("auditoria.urls")),
    path("salud/", salud, name="salud"),
]
