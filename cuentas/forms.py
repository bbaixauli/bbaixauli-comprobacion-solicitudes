from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import ValidationError

from .models import ConfigLDAP
from .secretos import FormularioConSecreto


class AccesoForm(AuthenticationForm):
    def get_invalid_login_error(self):
        if getattr(self.request, "directorio_caido", False):
            return ValidationError(
                "El servicio de directorio no está disponible. Inténtalo más tarde.",
                code="directorio_caido",
            )
        return super().get_invalid_login_error()


class ConfigLDAPForm(FormularioConSecreto):
    DESTINO = {"servidor", "puerto", "cifrado", "ca_pem", "usuario_enlace"}

    usuario_prueba = forms.CharField(
        label="Usuario de prueba", required=False, help_text="Solo para «Probar conexión»."
    )

    class Meta:
        model = ConfigLDAP
        fields = [
            "activo", "servidor", "puerto", "cifrado", "ca_pem", "base_dn", "usuario_enlace",
            "clave", "grupo_gestores", "grupo_admins", "tiempo_maximo",
        ]  # fmt: skip

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["clave"].label = "Contraseña de enlace"
