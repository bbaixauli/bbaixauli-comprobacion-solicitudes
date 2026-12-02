import logging

from django.contrib.auth.backends import BaseBackend, ModelBackend
from django.db import transaction

from .directorio import Directorio, DirectorioNoDisponible
from .models import ConfigLDAP, Usuario

log = logging.getLogger(__name__)


class LocalBackend(ModelBackend):
    """Cuentas locales de emergencia; nunca usuarios procedentes de AD."""

    def user_can_authenticate(self, user):
        return user.es_local and user.es_gestor


class ADBackend(BaseBackend):
    def authenticate(self, request, username=None, password=None):
        config = ConfigLDAP.actual()
        if config is None or not config.activo or not username or not password:
            return None
        username = username.strip()
        if self._es_cuenta_local(username):
            return None
        try:
            persona = Directorio(config).autenticar(username, password)
        except DirectorioNoDisponible as e:
            log.error("Active Directory no disponible: %s", e)
            if request is not None:
                request.directorio_caido = True
            return None
        if persona is None or self._es_cuenta_local(persona.usuario):
            return None
        usuario = self._sincronizar(persona)
        # Sin grupo no hay acceso, pero se sincroniza igual para retirar el rol anterior.
        return usuario if usuario.es_gestor else None

    def get_user(self, user_id):
        return Usuario.objects.filter(pk=user_id, guid_ad__isnull=False, is_active=True).first()

    @staticmethod
    def _es_cuenta_local(nombre):
        return Usuario.objects.filter(username__iexact=nombre, guid_ad__isnull=True).exists()

    @staticmethod
    @transaction.atomic
    def _sincronizar(persona):
        # Si AD reasigna un nombre a otra persona, la nueva no hereda la cuenta anterior.
        for anterior in Usuario.objects.filter(username__iexact=persona.usuario).exclude(
            guid_ad=persona.guid
        ):
            anterior.username = f"{persona.usuario[:100]}#{anterior.guid_ad}"
            anterior.rol = Usuario.Rol.NINGUNO
            anterior.save(update_fields=["username", "rol"])
        usuario, creado = Usuario.objects.get_or_create(
            guid_ad=persona.guid, defaults={"username": persona.usuario}
        )
        if creado:
            usuario.set_unusable_password()
        usuario.username = persona.usuario
        usuario.first_name = persona.nombre[:150]
        usuario.last_name = persona.apellidos[:150]
        usuario.email = persona.correo[:254]
        usuario.rol = persona.rol
        usuario.save()
        return usuario
