import logging

from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from .directorio import Directorio, DirectorioNoDisponible
from .forms import ConfigLDAPForm
from .models import ConfigLDAP
from .permisos import solo_admin

log = logging.getLogger(__name__)


@solo_admin
@require_http_methods(["GET", "POST"])
def config_ldap(request):
    form = ConfigLDAPForm(request.POST or None, instance=ConfigLDAP.actual())
    if request.method == "POST" and form.is_valid():
        if "probar" in request.POST:
            try:
                texto = Directorio(form.instance).probar(form.cleaned_data["usuario_prueba"])
                messages.success(request, texto)
            except DirectorioNoDisponible as e:
                messages.error(request, str(e))
        else:
            form.save()
            log.info("Configuración LDAP modificada por el usuario %s", request.user.pk)
            messages.success(request, "Configuración guardada")
            return redirect("config_ldap")
    return render(request, "cuentas/config_ldap.html", {"form": form})
