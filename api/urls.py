from django.urls import path

from . import views

urlpatterns = [
    path("api/v1/envios/", views.envios, name="api_envios"),
    path("api/v1/envios/<int:pk>/", views.envio, name="api_envio"),
    path("admin/tokens/", views.tokens, name="tokens"),
    path("admin/tokens/nuevo/", views.token_nuevo, name="token_nuevo"),
    path("admin/tokens/<int:pk>/revocar/", views.token_revocar, name="token_revocar"),
]
