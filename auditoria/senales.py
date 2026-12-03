from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

from .registro import registrar


@receiver(user_logged_in)
def entrada(sender, request, user, **kwargs):
    registrar("entrar", user, request)


@receiver(user_logged_out)
def salida(sender, request, user, **kwargs):
    if user is not None:
        registrar("salir", user, request)


@receiver(user_login_failed)
def fallo(sender, credentials, request=None, **kwargs):
    from cuentas.models import Usuario

    # Lo tecleado puede ser una contraseña: solo se guarda si es un usuario conocido.
    nombre = str(credentials.get("username") or "").split("@")[0]
    usuario = None
    if "\0" not in nombre:
        usuario = Usuario.objects.filter(username__iexact=nombre).first()
    registrar("acceso fallido", usuario, request)
