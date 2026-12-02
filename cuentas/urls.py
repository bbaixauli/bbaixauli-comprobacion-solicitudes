from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from . import views
from .forms import AccesoForm

urlpatterns = [
    path(
        "entrar/",
        LoginView.as_view(
            template_name="cuentas/entrar.html",
            authentication_form=AccesoForm,
            redirect_authenticated_user=True,
        ),
        name="entrar",
    ),
    path("salir/", login_not_required(LogoutView.as_view()), name="salir"),
    path("admin/ldap/", views.config_ldap, name="config_ldap"),
]
