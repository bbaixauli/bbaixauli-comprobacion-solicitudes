from django.urls import path

from . import views

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("subir/", views.subir, name="subir"),
    path("solicitudes/<str:numero>/", views.detalle, name="detalle"),
    path("ficheros/<int:pk>/texto/", views.texto, name="texto"),
    path("ficheros/<int:pk>/reintentar/", views.reintentar, name="reintentar"),
    path("documentos/<int:pk>/analizar/", views.analizar, name="analizar"),
]
