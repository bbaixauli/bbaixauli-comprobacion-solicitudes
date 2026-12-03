from django.urls import path

from . import views

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("subir/", views.subir, name="subir"),
    path("solicitudes/<str:numero>/", views.detalle, name="detalle"),
    path("ficheros/<int:pk>/texto/", views.texto, name="texto"),
    path("ficheros/<int:pk>/reintentar/", views.reintentar, name="reintentar"),
    path("ficheros/<int:pk>/pdf/", views.pdf, name="pdf"),
    path("ficheros/<int:pk>/paginas/<int:numero>/", views.pagina, name="pagina"),
    path("solicitudes/<str:numero>/analizar/", views.analizar_todo, name="analizar_todo"),
    path("documentos/<int:pk>/", views.documento, name="revisar"),
    path("documentos/<int:pk>/tipo/", views.corregir_tipo, name="corregir_tipo"),
    path("documentos/<int:pk>/campos/", views.corregir_campos, name="corregir_campos"),
    path("documentos/<int:pk>/analizar/", views.analizar, name="analizar"),
]
