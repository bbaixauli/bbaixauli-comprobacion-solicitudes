from django.urls import path

from . import views

urlpatterns = [
    path("estado/", views.estado, name="estado"),
    path("estado/recuperar/", views.recuperar_ahora, name="recuperar"),
    path("conservacion/", views.config_conservacion, name="conservacion"),
    path("retener/<str:numero>/", views.retener, name="retener"),
]
