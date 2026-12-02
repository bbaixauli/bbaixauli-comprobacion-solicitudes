from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import ValidationError

from .models import ConfigLDAP


class AccesoForm(AuthenticationForm):
    def get_invalid_login_error(self):
        if getattr(self.request, "directorio_caido", False):
            return ValidationError(
                "El servicio de directorio no está disponible. Inténtalo más tarde.",
                code="directorio_caido",
            )
        return super().get_invalid_login_error()


class ConfigLDAPForm(forms.ModelForm):
    clave = forms.CharField(
        label="Contraseña de enlace",
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="Vacía: se conserva la actual.",
    )
    usuario_prueba = forms.CharField(
        label="Usuario de prueba", required=False, help_text="Solo para «Probar conexión»."
    )

    class Meta:
        model = ConfigLDAP
        fields = [
            "activo", "servidor", "puerto", "cifrado", "ca_pem", "base_dn", "usuario_enlace",
            "clave", "grupo_gestores", "grupo_admins", "tiempo_maximo",
        ]  # fmt: skip

    # Al cambiar el destino hay que volver a escribir la contraseña: así no se puede enviar
    # la guardada a un servidor distinto.
    DESTINO = {"servidor", "puerto", "cifrado", "ca_pem", "usuario_enlace"}

    def clean(self):
        datos = super().clean()
        if not datos.get("clave"):
            if not self.instance.clave_cifrada:
                self.add_error("clave", "La contraseña es obligatoria.")
            elif self.DESTINO & set(self.changed_data):
                self.add_error("clave", "Vuelve a escribirla: has cambiado datos de la conexión.")
        return datos

    def _post_clean(self):
        super()._post_clean()
        if self.cleaned_data.get("clave"):
            self.instance.clave = self.cleaned_data["clave"]
        self.instance.pk = 1
